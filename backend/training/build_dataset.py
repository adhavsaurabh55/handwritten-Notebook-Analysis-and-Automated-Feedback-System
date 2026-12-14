"""Build a supervised grading dataset for fine-tuning the LLM grader.

Examples are (prompt, JSON grade) pairs where the prompt is EXACTLY what the app sends at inference
(`src.grader_prompt.build_messages`). Two sources:

1. Synthetic examples generated from the textbook chapters with a deterministic rubric:
   full / partial / one-idea / unrelated / blank answers, light OCR-style typos, and arithmetic questions.
   These teach the model the output format, the 0-5 half-mark rubric and evidence-grounded feedback.
   They are *weak* labels - they do NOT capture a particular teacher's judgement.
2. Optional real teacher labels (CSV with columns: subject, chapter, question, answer, marks[, feedback]).
   This is what actually calibrates the model; even 100-300 rows help noticeably.

CLI:  python -m training.build_dataset --out data/grader --max-examples 900 [--teacher-csv labels.csv]
"""
import argparse
import csv
import json
import random
import re
from pathlib import Path
from typing import Optional

from src.embeddings import HashingEncoder
from src.grader_prompt import build_messages
from src.paths import DEFAULT_PDF_DIR
from src.syllabus import SUBJECTS, SyllabusPassage, derive_chapter_title, extract_pdf_pages, split_semantic_chunks
from src.textutils import round_half, split_sentences

QUESTION_TEMPLATES = {
    "english": [
        "What happens in the lesson '{chapter}'? Write in your own words.",
        "Write a few sentences about what you read in '{chapter}'.",
        "Explain what the text '{chapter}' tells us.",
    ],
    "evs": [
        "Explain what you learnt in '{chapter}'.",
        "Write what you know about '{chapter}'.",
        "Describe the main ideas in the chapter '{chapter}'.",
    ],
    "maths": [
        "Explain the main idea of '{chapter}' in your own words.",
        "What did you learn in the chapter '{chapter}'? Explain with an example.",
    ],
}
LABELS = [(4, "Strong"), (3, "Good"), (2, "Developing"), (1, "Limited"), (0, "Not demonstrated")]


def short(text: str, limit: int = 150) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def label_for(marks: float) -> str:
    return next(name for floor, name in LABELS if marks >= floor)


def add_typo(text: str, rng: random.Random) -> str:
    """OCR-/child-style noise: swap two adjacent letters in a few long words."""
    words = text.split()
    for index in rng.sample(range(len(words)), k=min(2, len(words))):
        word = words[index]
        if len(word) > 5 and word.isalpha():
            cut = rng.randrange(1, len(word) - 2)
            words[index] = word[:cut] + word[cut + 1] + word[cut] + word[cut + 2 :]
    return " ".join(words)


def load_passages(pdf_dir: Path, max_per_subject: int = 400) -> dict[str, list[SyllabusPassage]]:
    passages: dict[str, list[SyllabusPassage]] = {subject: [] for subject in SUBJECTS}
    counter = 0
    for subject in sorted(SUBJECTS):
        for pdf in sorted((Path(pdf_dir) / subject).glob("*.pdf")):
            try:
                pages = extract_pdf_pages(pdf)
            except Exception:
                continue
            chapter = derive_chapter_title(pages[0][1], pdf.stem)
            for page_number, text in pages:
                for chunk, topic in split_semantic_chunks(text):
                    counter += 1
                    passages[subject].append(
                        SyllabusPassage(counter, subject, chapter, chapter if topic == "General" else topic,
                                        page_number, pdf.name, chunk, 1.0)
                    )
        if not passages[subject]:
            raise FileNotFoundError(f"No readable PDFs for subject '{subject}' under {pdf_dir}/{subject}")
    return passages


_RUNNING_HEAD = re.compile(r"^(?:[A-Z][\w’'-]*\s+){1,5}\d{1,3}\s+(?=[A-Z])")


def usable_sentences(passage: SyllabusPassage) -> list[str]:
    out = []
    for sentence in split_sentences(passage.text, min_words=6):
        sentence = _RUNNING_HEAD.sub("", sentence)  # drop page headers such as "Super Senses 13 "
        if sentence.endswith("?") or re.match(r"^\s*\d+[.)]\s", sentence) or len(sentence.split()) > 40:
            continue
        out.append(sentence)
    return out


def grade_target(marks, covered, missing, unrelated, reference_ids, *, blank=False, arithmetic=None) -> dict:
    if blank:
        return {
            "marks_obtained": 0, "conceptual_understanding": "Not demonstrated", "correct_points": [],
            "missing_points": ["No readable answer was recognized."], "incorrect_points": [],
            "teacher_feedback": "No answer was provided.", "suggestions": ["Write a response that addresses the question."],
            "reference_ids": reference_ids,
        }
    if arithmetic is not None:
        ok, expected, shown = arithmetic
        return {
            "marks_obtained": marks, "conceptual_understanding": label_for(marks),
            "correct_points": [f"Final answer {expected:g} is correct."] if ok else [],
            "missing_points": [], "incorrect_points": [] if ok else [f"Expected {expected:g} but the answer ends with {shown:g}."],
            "teacher_feedback": "Correct final answer." if ok else "The final answer is not correct; re-check the calculation.",
            "suggestions": ["Keep showing each step."] if ok else ["Re-check each calculation step before writing the final answer."],
            "reference_ids": reference_ids,
        }
    total = len(covered) + len(missing)
    parts = []
    if covered:
        parts.append(f"The answer covers {len(covered)} of {total} key ideas from the chapter.")
    if missing:
        parts.append("Some important points are missing.")
    if unrelated:
        parts.append("Part of the answer is not related to the question.")
    if marks == 0:
        feedback = "The answer does not address the question using ideas from the chapter."
    elif not missing and not unrelated:
        feedback = "Well done: the answer covers the key ideas from the chapter and stays relevant to the question."
    else:
        feedback = " ".join(parts)
    return {
        "marks_obtained": marks, "conceptual_understanding": label_for(marks),
        "correct_points": [f"Covers the idea: “{short(s)}”" for s in covered],
        "missing_points": [f"Does not mention: “{short(s)}”" for s in missing],
        "incorrect_points": [f"Unrelated to the question: “{short(s, 110)}”" for s in unrelated],
        "teacher_feedback": feedback,
        "suggestions": [f"Add: {short(s, 120)}" for s in missing[:2]] or ["Support your answer with one more detail from the chapter."],
        "reference_ids": reference_ids,
    }


def make_example(subject, chapter, question, answer, source, pool, target_builder, rng, group):
    """Wrap one answer in the real inference prompt, with the source passage at a random rank among distractors."""
    distractors = rng.sample([p for p in pool if p.passage_id != source.passage_id], k=2)
    passages = distractors[:]
    position = rng.randint(0, 2)
    passages.insert(position, source)
    messages = build_messages(subject, chapter, question, answer, passages, ocr_warning=False)
    target = target_builder(position + 1)
    return {"group": group, "subject": subject, "messages": messages, "target": target, "marks": target["marks_obtained"]}


def synthetic_examples(passages, max_examples: int, seed: int = 13) -> list[dict]:
    rng = random.Random(seed)
    examples: list[dict] = []
    per_subject = {s: [p for p in plist if len(usable_sentences(p)) >= 3] for s, plist in passages.items()}
    for plist in per_subject.values():
        rng.shuffle(plist)
    quota = max_examples // len(per_subject)  # balance English / Maths / EVS
    quota = min(quota, max(len(v) for v in per_subject.values()))
    tasks = [(s, p) for rank in range(quota) for s, plist in sorted(per_subject.items()) if rank < len(plist) for p in [plist[rank]]]
    for subject, source in tasks:
        sentences = usable_sentences(source)
        count = min(rng.choice([3, 3, 4]), len(sentences))
        start = rng.randrange(0, max(1, len(sentences) - count + 1))
        key = sentences[start : start + count]
        pool = passages[subject]
        question = rng.choice(QUESTION_TEMPLATES[subject]).format(chapter=source.chapter)
        other_subject = rng.choice(sorted(SUBJECTS - {subject}))
        off_topic = rng.choice(usable_sentences(rng.choice([p for p in passages[other_subject] if usable_sentences(p)])))

        variant = rng.choices(["full", "most", "half", "one", "unrelated", "partly_wrong", "blank"], weights=[22, 20, 18, 14, 10, 10, 6])[0]
        total = len(key)
        if variant == "full":
            given, marks, bad = key, 5.0, []
        elif variant == "most":
            given, marks, bad = key[:-1], round_half(5 * (total - 1) / total), []
        elif variant == "half":
            given = key[: max(1, total // 2)]
            marks, bad = round_half(5 * len(given) / total), []
        elif variant == "one":
            given, marks, bad = key[:1], round_half(5 * 1 / total), []
        elif variant == "partly_wrong":
            given, bad = key[:2], [off_topic]
            marks = max(0.5, round_half(5 * len(given) / total - 1))
        else:  # unrelated / blank
            given, marks, bad = [], 0.0, [off_topic] if variant == "unrelated" else []
        missing = [s for s in key if s not in given]
        answer_sentences = given + bad
        if variant == "partly_wrong":
            rng.shuffle(answer_sentences)
        answer = " ".join(answer_sentences)
        if answer and rng.random() < 0.3:
            answer = add_typo(answer, rng)
        if variant == "blank":
            answer = ""
        marks = min(5.0, max(0.0, marks))
        builder = lambda ref, g=given, m=missing, b=bad, mk=marks, v=variant: grade_target(
            mk, g, m if v not in {"unrelated", "blank"} else [], b, [ref], blank=(v == "blank")
        )
        examples.append(make_example(subject, source.chapter, question, answer, source, pool, builder, rng, group=source.passage_id))

    # arithmetic questions (maths): train the model to verify the final result
    for _ in range(max(10, max_examples // 12)):
        a, b = rng.randint(12, 99), rng.randint(2, 12)
        op = rng.choice(["+", "-", "x", "/"])
        if op == "/":
            a = b * rng.randint(2, 20)
        truth = {"+": a + b, "-": a - b, "x": a * b, "/": a // b}[op]
        correct = rng.random() < 0.5
        shown = truth if correct else truth + rng.choice([-10, -2, -1, 1, 2, 10])
        source = rng.choice(passages["maths"])
        question = f"What is {a} {op} {b}?"
        answer = f"{a} {op} {b} = {shown}"
        marks = 5.0 if correct else 1.5
        examples.append(
            make_example("maths", source.chapter, question, answer, source, passages["maths"],
                         lambda ref, c=correct, t=truth, sh=shown, m=marks: grade_target(m, [], [], [], [ref], arithmetic=(c, t, sh)),
                         rng, group=source.passage_id)
        )
    rng.shuffle(examples)
    return examples


def teacher_examples(csv_path: Path, passages, repeat: int = 3, seed: int = 29) -> list[dict]:
    """Real teacher labels -> examples. Evidence comes from the most similar passages of the subject."""
    from src.syllabus import validate_subject
    from src.textutils import content_terms

    rng = random.Random(seed)
    examples = []
    with open(csv_path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            subject = validate_subject(row["subject"])
            question, answer = row["question"].strip(), row["answer"].strip()
            marks = round_half(float(row["marks"]))
            if not 0 <= marks <= 5:
                raise ValueError(f"marks must be between 0 and 5: {row}")
            terms = set(content_terms(f"{row.get('chapter', '')} {question}"))
            ranked = sorted(passages[subject], key=lambda p: -len(terms & set(content_terms(p.text))))[:3]
            feedback = (row.get("feedback") or "").strip() or f"Marked {marks:g} out of 5 by the teacher."
            target = {"marks_obtained": marks, "conceptual_understanding": label_for(marks), "correct_points": [],
                      "missing_points": [], "incorrect_points": [], "teacher_feedback": feedback, "suggestions": [], "reference_ids": [1]}
            messages = build_messages(subject, row.get("chapter", ""), question, answer, ranked, ocr_warning=False)
            for copy in range(repeat):
                examples.append({"group": f"teacher-{len(examples)}-{copy}", "subject": subject, "messages": messages,
                                 "target": target, "marks": marks, "source": "teacher"})
    return examples


def split_train_val(examples: list[dict], val_fraction: float = 0.1, seed: int = 5):
    """Split by source passage so validation passages never appear in training."""
    groups = sorted({str(e["group"]) for e in examples})
    random.Random(seed).shuffle(groups)
    val_groups = set(groups[: max(1, int(len(groups) * val_fraction))])
    train = [e for e in examples if str(e["group"]) not in val_groups]
    val = [e for e in examples if str(e["group"]) in val_groups]
    return train, val


def write_jsonl(path: Path, rows: list[dict]):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def build(pdf_dir: Path, out_dir: Path, max_examples: int = 900, teacher_csv: Optional[Path] = None, seed: int = 13) -> dict:
    passages = load_passages(pdf_dir)
    examples = synthetic_examples(passages, max_examples, seed)
    if teacher_csv:
        examples += teacher_examples(Path(teacher_csv), passages)
    train, val = split_train_val(examples)
    out_dir = Path(out_dir)
    write_jsonl(out_dir / "train.jsonl", train)
    write_jsonl(out_dir / "val.jsonl", val)
    summary = {"train": len(train), "val": len(val), "teacher_rows": sum(e.get("source") == "teacher" for e in examples),
               "synthetic_rows": sum(e.get("source") != "teacher" for e in examples)}
    (out_dir / "dataset_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    parser.add_argument("--out", type=Path, default=Path("data/grader"))
    parser.add_argument("--max-examples", type=int, default=900)
    parser.add_argument("--teacher-csv", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()
    print(json.dumps(build(args.pdf_dir, args.out, args.max_examples, args.teacher_csv, args.seed), indent=2))


if __name__ == "__main__":
    main()
