"""Teacher-style grading dataset built from the syllabus PDFs.

Every record is a complete marking situation:
    subject, chapter, question, question_type, max_marks, reference_answer, marking_scheme (points + marks),
    student_answer, awarded_marks, justification, missing_concepts, improvement_feedback, source (pdf + page).

HOW THE CONTENT IS OBTAINED (and what that means for quality)
* Reference answers and marking-scheme points are *sentence clauses extracted from the chapter text* - never written by
  a model - so they are traceable to a PDF page. Questions are either the textbook's own exercise questions (when the
  answer can be located in the chapter) or fill-in-the-blank / "state N points" questions built from those clauses.
* Student answers are produced by controlled transformations of the reference (correct, reworded/telegraphic, partial,
  half-stated, incomplete, with spelling mistakes, with irrelevant sentences, with a wrong key term, with extra valid
  detail, unrelated, blank). Awarded marks follow a stated rubric applied point by point.
* LIMITS: wording is template-based and answers read more like textbook text than a child's writing; labels come
  from the construction rubric, NOT from human teachers. Use it to evaluate/prepare the grader and to teach format and
  rubric consistency; calibrating to a real teacher still needs teacher-marked answers.

Rubric used for awarded marks
* each scheme point earns its marks when stated correctly, half when stated only partly, 0 when missing or wrong;
* an irrelevant sentence costs 0.5 (never below 0);
* minor spelling/grammar mistakes and different wording are NOT penalised when the meaning is clear;
* extra *valid* detail does not change the marks; full marks need every point.

CLI:  python -m training.teacher_dataset --out data/teacher_dataset --target 2400
"""
import argparse
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from src.clauses import is_reference_clause
from src.embeddings import HashingEncoder
from src.heuristic_grader import HeuristicGrader
from src.paths import DEFAULT_PDF_DIR
from src.syllabus import SUBJECTS, SyllabusPassage, extract_pdf_pages
from src.textutils import STOPWORDS, content_terms, round_half, stem, tokenize
from training.build_dataset import add_typo, load_passages, short

MIN_REFERENCE_WORDS = {1: 1, 2: 12, 3: 24, 5: 45}  # "sufficiently detailed": no padding if the chapter cannot support it
ALLOWED_MAX_MARKS = (1, 2, 3, 5)
QUESTION_STEMS = re.compile(r"^(what|who|whom|whose|where|when|which|why|how|name|write|list|state|describe|explain|give)\b", re.I)
SKIP_QUESTION = re.compile(
    r"\b(picture|figure|image|draw|colou?r|discuss|your (?:friends?|classmates?|teacher|family|parents?|school|home|village)|"
    r"you think|would you|do you|did you|have you|can you|are you|imagine|share|class|group|activity|let us|tick|match|circle|"
    r"look at|page|table|chart|poem)\b", re.I)

IMPERATIVE = re.compile(
    r"^(ask|look|find|write|read|think|discuss|tell|talk|try|count|draw|make|use|choose|observe|collect|share|listen|say|do|fill|"
    r"complete|match|circle|tick|let|help|guess|imagine|remember|see|go|come|take|put|show|play|sing|act|speak|name|list|give|"
    r"measure|cut|fold|arrange|check|compare|decide|identify|mark|pick|solve|sort|visit|wonder|keep)\b", re.I)

TEMPLATES = {
    "short": [
        "State two facts about {kt} from {chapter}.",
        "Write two sentences about {kt} as given in {chapter}.",
        "What does {chapter} tell us about {kt}? Answer in two points.",
    ],
    "medium": [
        "Write three points about {kt} from {chapter}.",
        "Describe {kt}, using three facts from {chapter}.",
        "Give three important points about {kt} that you learnt in {chapter}.",
    ],
    "long": [
        "Explain in detail what {chapter} says about {kt}.",
        "Describe {kt} as presented in {chapter}. Include the important details.",
        "Write a detailed answer on {kt} using what you learnt in {chapter}.",
    ],
}


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("’", "'"))


def load_page_text(pdf_dir: Path) -> dict:
    """{(subject, pdf, page): normalised page text} - used to prove every clause is verbatim syllabus content."""
    pages = {}
    for subject in SUBJECTS:
        for pdf in sorted((Path(pdf_dir) / subject).glob("*.pdf")):
            try:
                for number, text in extract_pdf_pages(pdf):
                    pages[(subject, pdf.name, number)] = norm(text)
            except Exception:
                continue
    return pages


# ----------------------------------------------------------------------------- source material
def passage_clauses(grader: HeuristicGrader, passage: SyllabusPassage) -> list[str]:
    """Clean, complete clauses of one passage (exercise instructions / headers already removed)."""
    clauses = []
    for item in grader._evidence_sentences([passage]):
        text = re.sub(r"\s+", " ", item.sentence).strip()
        words = text.split()
        if not is_reference_clause(text):
            continue  # exercise/teacher-note text, quotations, numbers, headings and word lists are not reference material
        clauses.append(text)
    return clauses


WEAK_TERMS = {"many", "some", "other", "there", "their", "these", "those", "would", "could", "which", "about", "while", "every",
              "always", "never", "often", "something", "people", "thing", "things", "after", "before", "where", "again", "still",
              "found", "made", "take", "takes", "give", "gives", "want", "like", "just", "very", "much", "more", "most", "help"}


def key_terms(clauses: list[str], limit: int = 2) -> list[str]:
    """Topic words that recur across the clauses; [] when no word is clearly the topic."""
    counts = Counter()
    first_form = {}
    for text in clauses:
        for token in tokenize(text):
            if token not in STOPWORDS and token not in WEAK_TERMS and len(token) >= 5 and token.isalpha():
                counts[stem(token)] += 1
                first_form.setdefault(stem(token), token)
    ranked = [t for t in sorted(counts, key=lambda t: (-counts[t], -len(t))) if counts[t] >= 2]
    return [first_form[t] for t in ranked[:limit]]


def display_chapter(chapter: str) -> str:
    """Chapter titles derived from PDFs are sometimes sentence fragments; do not put those in questions."""
    words = chapter.split()
    if 1 <= len(words) <= 6 and chapter[0].isupper() and not chapter.endswith((",", ".")) and not re.search(r"\b(seemed|made|was|were|had)\b", chapter):
        return f"the lesson '{chapter}'"
    return "this chapter"


def point_key_terms(point: str, question: str) -> list[str]:
    """Up to 3 distinctive stems of a point (what a student must mention to 'cover' it)."""
    q = set(content_terms(question))
    terms = [t for t in dict.fromkeys(content_terms(point)) if t not in q and len(t) >= 4]
    return sorted(terms, key=len, reverse=True)[:3] or list(dict.fromkeys(content_terms(point)))[:2]


def coverage_status(point: str, question: str, answer: str) -> str:
    keys = point_key_terms(point, question)
    present = sum(1 for k in keys if k in set(content_terms(answer)))
    if not keys or present == len(keys) or (len(keys) >= 3 and present >= 2):
        return "full"
    return "partial" if present >= 1 else "missing"


# ----------------------------------------------------------------------------- items (question + scheme)
def make_item(kind, subject, chapter, question, max_marks, points, passage, qtype, rng, extra=None, parts=None):
    marks_each = max_marks / len(points)
    parts = parts or [[p] for p in points]  # verbatim source clauses behind each point (merged points have several)
    item = {
        "subject": subject, "chapter": chapter, "question": question, "question_type": qtype, "max_marks": max_marks,
        "marking_scheme": [{"point": p, "marks": marks_each, "parts": parts[i]} for i, p in enumerate(points)],
        "reference_answer": " ".join(points) if kind != "cloze" else points[0],
        "source": {"pdf": passage.source_pdf, "page": passage.page_number, "passage_id": passage.passage_id, "kind": kind},
    }
    if extra:
        item.update(extra)
    return item


def cloze_item(subject, passage, clauses, rng):
    for clause in rng.sample(clauses, k=len(clauses)):
        words = clause.split()
        candidates = [
            (i, w.strip(".,;:!?\"'“”‘’()"))
            for i, w in enumerate(words)
            if i > 0 and len(w.strip(".,;:!?\"'“”‘’()")) >= 5 and w.strip(".,;:!?\"'“”‘’()").isalpha() and w[0].islower()
            and w.lower().strip(".,;:!?") not in STOPWORDS
        ]
        counts = Counter(w.lower() for w in tokenize(clause))
        candidates = [(i, w) for i, w in candidates if counts[w.lower()] == 1]
        if not candidates:
            continue
        index, target = rng.choice(candidates)
        blanked = " ".join(words[:index] + ["______"] + words[index + 1:])
        question = f"Fill in the blank using {display_chapter(passage.chapter)}: {blanked}"
        item = make_item("cloze", subject, passage.chapter, question, 1, [target], passage, "very_short", rng,
                         {"cloze_sentence": clause})
        item["marking_scheme"][0]["point"] = target
        item["marking_scheme"][0]["parts"] = [clause]
        return item
    return None


def textbook_question_items(subject, chapter_passages, grader, rng, max_items):
    """Use the textbook's own exercise questions when their answer can be located in the same chapter."""
    encoder = grader.encoder
    if subject == "maths":
        return []  # maths exercise questions are computations; their answers are not stated in the chapter text
    pool = []  # (clause, passage)
    for passage in chapter_passages:
        pool += [(c, passage) for c in passage_clauses(grader, passage)]
    if len(pool) < 3:
        return []
    clause_vectors = encoder.encode([c for c, _ in pool])
    items, seen = [], set()
    for passage in chapter_passages:
        for match in re.finditer(r"(?<![\w])([A-Z][^.?!\n]{14,150}\?)", passage.text.replace("\n", " ")):
            question = re.sub(r"\s+", " ", match.group(1)).strip()
            if (not QUESTION_STEMS.match(question) or SKIP_QUESTION.search(question) or question.lower() in seen
                    or re.search(r"\d", question)):
                continue
            seen.add(question.lower())
            q_terms = set(content_terms(question))
            if len(q_terms) < 2:
                continue
            similarity = clause_vectors @ encoder.encode([question])[0]
            order = sorted(range(len(pool)), key=lambda i: float(similarity[i]), reverse=True)
            # the answer clause must share distinctive wording with the question, otherwise we cannot ground it
            chosen = []
            for i in order[:6]:
                clause_terms = set(content_terms(pool[i][0]))
                if float(similarity[i]) >= 0.4 and len(q_terms & clause_terms) >= 2 and pool[i][0] not in [c for c in chosen]:
                    chosen.append(pool[i][0])
                if len(chosen) == 2:
                    break
            if not chosen:
                continue
            wants_two = bool(re.match(r"^(why|how|describe|explain|write|list|give)", question, re.I)) and len(chosen) == 2
            points = chosen[:2] if wants_two else chosen[:1]
            max_marks = 2 if len(points) == 2 else 1
            qtype = "short" if max_marks == 2 else "very_short"
            src = next(p for c, p in pool if c == points[0])
            items.append(make_item("textbook_question", subject, src.chapter, question, max_marks, points, src, qtype, rng))
            if len(items) >= max_items:
                return items
    return items


def synthetic_items(subject, passage, clauses, grader, rng):
    """'State N points' items built from consecutive clauses of one passage."""
    out = []
    n = len(clauses)
    plans = []
    if n >= 2:
        plans.append(("short", 2, 2))
    if n >= 3:
        plans.append(("medium", 3, 3))
    if n >= 5:
        plans.append(("long", 5, min(n, rng.choice([5, 5, 6, 8]))))
    for qtype, max_marks, take in plans:
        start = rng.randrange(0, n - take + 1)
        group = clauses[start : start + take]
        if sum(len(c.split()) for c in group) < MIN_REFERENCE_WORDS[max_marks]:
            continue
        # merge adjacent clauses so a long descriptive answer still has exactly `max_marks` scheme points
        points, parts = group, [[c] for c in group]
        if len(group) > max_marks:
            bucket = len(group) / max_marks
            parts = [group[int(i * bucket) : int((i + 1) * bucket)] for i in range(max_marks)]
            points = [" ".join(chunk) for chunk in parts]
        terms = key_terms(group, 1)
        where = display_chapter(passage.chapter)
        if not terms:
            continue  # no clear topic word: skip rather than write a vague/nonsensical question
        question = rng.choice(TEMPLATES[qtype]).format(kt=terms[0], chapter=where)
        out.append(make_item("synthetic", subject, passage.chapter, question, max_marks, points, passage, qtype, rng, parts=parts))
    return out


# ----------------------------------------------------------------------------- student answers
FILLER = re.compile(r"\b(very|really|quite|also|just|only|then|so|and then|however|but|because|indeed|actually)\b", re.I)


def reworded(point: str) -> str:
    """Telegraphic/simple re-statement that keeps the key words but changes sentence form."""
    text = re.sub(r"\([^)]*\)|[“”\"']", "", point)
    text = FILLER.sub("", text)
    words = [w for w in re.sub(r"[,;:]", " ", text).split() if w.lower() not in {"the", "a", "an", "of"} or len(w) > 4]
    return " ".join(words).strip(" .").lower()


def distractor_terms(passages, subject, avoid: set, rng, n=6) -> list[str]:
    words = []
    for p in rng.sample(passages[subject], k=min(12, len(passages[subject]))):
        for t in tokenize(p.text):
            if t.isalpha() and len(t) >= 5 and t not in STOPWORDS and stem(t) not in avoid:
                words.append(t)
        if len(words) > 200:
            break
    return rng.sample(words, k=min(n, len(words))) if words else ["something"]


def offtopic_sentence(passages, subject, avoid_chapter, grader, rng):
    pool = [p for s in SUBJECTS if s != subject for p in passages[s]] or passages[subject]
    for _ in range(20):
        clauses = passage_clauses(grader, rng.choice(pool))
        if clauses:
            return rng.choice(clauses)
    return "I like playing cricket in the evening."


VARIANTS = [
    ("correct_full", 20), ("correct_reworded", 14), ("partial", 16), ("half_stated", 8), ("incomplete", 8),
    ("spelling_mistakes", 8), ("irrelevant_added", 7), ("conceptual_error", 8), ("extra_valid_detail", 5), ("unrelated", 4), ("blank", 2),
]


def build_answer(item, variant, passages, grader, rng, same_chapter_clauses):
    """Returns (student_answer, statuses per point, irrelevant_count, notes, wrong_info) or None if not applicable."""
    points = [p["point"] for p in item["marking_scheme"]]
    n = len(points)
    cloze = item["source"]["kind"] == "cloze"
    statuses = ["missing"] * n
    irrelevant, notes, wrong_info = 0, [], {}
    text = ""

    if cloze:
        target = points[0]
        if variant in {"correct_full", "extra_valid_detail", "correct_reworded"}:
            text, statuses = target, ["full"]
        elif variant == "spelling_mistakes":
            if len(target) < 6:
                return None
            text, statuses = add_typo(target, rng), ["full"]
            if text == target:
                return None
            notes.append("spelling")
        elif variant == "conceptual_error":
            wrong = distractor_terms(passages, item["subject"], {stem(target)}, rng, 1)[0]
            text, statuses = wrong, ["wrong"]
            wrong_info[0] = wrong
        elif variant == "unrelated":
            text = rng.choice(["I do not know", "banana", "playground", "yesterday"])
        elif variant == "blank":
            text = ""
        elif variant == "irrelevant_added":
            text, statuses, irrelevant = f"{target}. I like cricket.", ["full"], 1
        elif variant in {"incomplete", "partial", "half_stated"}:
            return None
        return text, statuses, irrelevant, notes, wrong_info

    if variant == "correct_full":
        text, statuses = " ".join(points), ["full"] * n
    elif variant == "correct_reworded":
        text = ". ".join(reworded(p) for p in points) + "."
        statuses = [coverage_status(p, item["question"], text) for p in points]
        notes.append("reworded")
    elif variant == "partial":
        if n < 2:
            return None
        keep = sorted(rng.sample(range(n), k=rng.randint(1, n - 1)))
        text = " ".join(points[i] for i in keep)
        statuses = ["full" if i in keep else "missing" for i in range(n)]
    elif variant == "half_stated":
        i = rng.randrange(n)
        words = points[i].split()
        if len(words) < 8:
            return None
        text = " ".join(words[: max(3, len(words) // 3)])  # statement stops before the key information
        rest = [points[j] for j in range(n) if j != i and rng.random() < 0.6]
        text = " ".join(rest + [text]) if rng.random() < 0.5 else " ".join([text] + rest)
        statuses = [coverage_status(points[j], item["question"], text) for j in range(n)]
        if statuses[i] == "full":
            statuses[i] = "partial"
    elif variant == "incomplete":
        if n < 2:
            return None
        text = points[0]
        statuses = ["full"] + ["missing"] * (n - 1)
    elif variant == "spelling_mistakes":
        keep = list(range(n)) if rng.random() < 0.6 or n < 2 else sorted(rng.sample(range(n), k=rng.randint(1, n - 1)))
        text = add_typo(" ".join(points[i] for i in keep), rng)
        statuses = ["full" if i in keep else "missing" for i in range(n)]
        if text == " ".join(points[i] for i in keep):
            return None
        notes.append("spelling")
    elif variant == "irrelevant_added":
        keep = list(range(n)) if n < 2 or rng.random() < 0.5 else sorted(rng.sample(range(n), k=rng.randint(1, n - 1)))
        extra = offtopic_sentence(passages, item["subject"], item["chapter"], grader, rng)
        parts = [points[i] for i in keep] + [extra]
        rng.shuffle(parts)
        text, irrelevant = " ".join(parts), 1
        statuses = ["full" if i in keep else "missing" for i in range(n)]
    elif variant == "conceptual_error":
        i = rng.randrange(n)
        terms = point_key_terms(points[i], item["question"])
        if not terms:
            return None
        original = next((w for w in points[i].split() if stem(w.lower().strip(".,;:!?\"'")) == terms[0]), None)
        if original is None:
            return None
        wrong = distractor_terms(passages, item["subject"], {terms[0]}, rng, 1)[0]
        broken = points[i].replace(original, wrong, 1)
        keep_others = [points[j] for j in range(n) if j != i]
        text = " ".join(keep_others[: len(keep_others)] + [broken]) if rng.random() < 0.5 else " ".join([broken] + keep_others)
        statuses = ["full" if j != i else "wrong" for j in range(n)]
        wrong_info[i] = f"{original.strip('.,;:!?')} -> {wrong}"
    elif variant == "extra_valid_detail":
        extras = [c for c in same_chapter_clauses if c not in points]
        if not extras:
            return None
        text, statuses = " ".join(points + [rng.choice(extras)]), ["full"] * n
        notes.append("extra_valid")
    elif variant == "unrelated":
        text = offtopic_sentence(passages, item["subject"], item["chapter"], grader, rng)
    elif variant == "blank":
        text = ""
    return text, statuses, irrelevant, notes, wrong_info


def award(item, statuses, irrelevant):
    marks = 0.0
    for point, status in zip(item["marking_scheme"], statuses):
        marks += point["marks"] if status == "full" else point["marks"] / 2 if status == "partial" else 0.0
    marks -= 0.5 * irrelevant
    return float(max(0.0, min(item["max_marks"], round_half(marks))))


def explain(item, statuses, irrelevant, notes, wrong_info, awarded):
    scheme = item["marking_scheme"]
    lines, missing, feedback_bits = [], [], []
    for i, (point, status) in enumerate(zip(scheme, statuses), start=1):
        label = short(point["point"], 80)
        if status == "full":
            lines.append(f"Point {i} (“{label}”) is stated correctly: +{point['marks']:g}.")
        elif status == "partial":
            lines.append(f"Point {i} (“{label}”) is only partly stated: +{point['marks'] / 2:g} of {point['marks']:g}.")
            missing.append(point["point"])
            feedback_bits.append(f"state point {i} completely")
        elif status == "wrong":
            lines.append(f"Point {i} (“{label}”) is stated incorrectly ({wrong_info.get(i - 1, 'wrong detail')}): 0 of {point['marks']:g}.")
            missing.append(point["point"])
            feedback_bits.append(f"correct point {i}")
        else:
            lines.append(f"Point {i} (“{label}”) is missing: 0 of {point['marks']:g}.")
            missing.append(point["point"])
            feedback_bits.append(f"add point {i}")
    if irrelevant:
        lines.append(f"{irrelevant} irrelevant statement(s) deducted {0.5 * irrelevant:g}.")
        feedback_bits.append("leave out sentences unrelated to the question")
    if "spelling" in notes:
        lines.append("Spelling mistakes were not penalised because the meaning is clear.")
    if "reworded" in notes:
        lines.append("Different wording was accepted where the key ideas are present.")
    if "extra_valid" in notes:
        lines.append("Additional valid detail is correct but does not change the marks.")
    lines.append(f"Total: {awarded:g} out of {item['max_marks']:g}.")
    if awarded >= item["max_marks"]:
        feedback = "Excellent answer: every point of the marking scheme is covered."
    elif awarded == 0:
        feedback = "This answer does not address the question. Re-read the chapter and answer using its main points."
    else:
        feedback = "To improve: " + "; ".join(feedback_bits) + "."
    return " ".join(lines), missing, feedback


# ----------------------------------------------------------------------------- build
def build_records(pdf_dir: Path, target: int, seed: int = 7, include_textbook_questions: bool = False) -> list[dict]:
    rng = random.Random(seed)
    passages = load_passages(pdf_dir)
    page_text = load_page_text(pdf_dir)
    grader = HeuristicGrader(HashingEncoder())
    by_chapter: dict[tuple, list[SyllabusPassage]] = defaultdict(list)
    for subject, plist in passages.items():
        for p in plist:
            by_chapter[(subject, p.chapter)].append(p)
    clause_cache = {
        p.passage_id: [c for c in passage_clauses(grader, p) if norm(c) in page_text.get((p.subject, p.source_pdf, p.page_number), "")]
        for plist in passages.values() for p in plist
    }  # only clauses that appear verbatim on the cited PDF page

    items = []
    for (subject, chapter), plist in sorted(by_chapter.items()):
        if include_textbook_questions:  # off by default: answer clauses are matched by similarity and can be wrong
            items += textbook_question_items(subject, plist, grader, rng, max_items=8)
        for p in rng.sample(plist, k=len(plist)):
            clauses = clause_cache[p.passage_id]
            if len(clauses) >= 2:
                items += synthetic_items(subject, p, clauses, grader, rng)
            if clauses and rng.random() < 0.7:
                cz = cloze_item(subject, p, clauses, rng)
                if cz:
                    items.append(cz)
    rng.shuffle(items)

    per_type_goal = {1: 0.28, 2: 0.26, 3: 0.2, 5: 0.26}
    subject_cap = {s: target * 0.36 for s in SUBJECTS}  # keep EVS (the largest book set) from dominating
    records, seen_answers, kept_items = [], set(), 0
    by_marks, by_subject = Counter(), Counter()
    for item in items:
        m = int(item["max_marks"])
        if by_marks[m] >= target * per_type_goal[m] or by_subject[item["subject"]] >= subject_cap[item["subject"]]:
            continue
        chapter_clauses = [c for p in by_chapter[(item["subject"], item["chapter"])] for c in clause_cache[p.passage_id]]
        variants = rng.sample([v for v, w in VARIANTS for _ in range(w)], k=40)
        chosen, produced = [], 0
        for variant in dict.fromkeys(variants):  # keep order, unique
            if produced >= (6 if m >= 3 else 5):
                break
            result = build_answer(item, variant, passages, grader, rng, chapter_clauses)
            if result is None:
                continue
            text, statuses, irrelevant, notes, wrong_info = result
            key = (item["question"], re.sub(r"\W+", "", text.lower()))
            if key in seen_answers:
                continue
            seen_answers.add(key)
            awarded = award(item, statuses, irrelevant)
            justification, missing, feedback = explain(item, statuses, irrelevant, notes, wrong_info, awarded)
            records.append({
                "example_id": f"ex{len(records):05d}",
                "subject": item["subject"], "chapter": item["chapter"], "question": item["question"],
                "question_type": item["question_type"], "max_marks": item["max_marks"],
                "reference_answer": item["reference_answer"], "marking_scheme": item["marking_scheme"],
                "student_answer": text, "answer_variant": variant, "awarded_marks": awarded,
                "points_status": statuses, "irrelevant_statements": irrelevant,
                "justification": justification, "missing_concepts": missing, "improvement_feedback": feedback,
                "source": item["source"], "group": f"{item['source']['passage_id']}",
            })
            produced += 1
        if produced:
            by_subject[item["subject"]] += produced
            by_marks[m] += produced
            kept_items += 1
    return records


def to_sft(record: dict, passages_by_id: dict, rng: random.Random) -> dict:
    """Prompt/target pair for LoRA fine-tuning, using the same prompt builder the app uses at inference."""
    from src.grader_prompt import build_messages

    src = passages_by_id[int(record["source"]["passage_id"])]
    pool = [p for p in passages_by_id.values() if p.subject == record["subject"] and p.passage_id != src.passage_id]
    context = [src] + rng.sample(pool, k=min(2, len(pool)))
    rng.shuffle(context)
    position = context.index(src) + 1
    messages = build_messages(
        record["subject"], record["chapter"], record["question"], record["student_answer"], context, False,
        record["max_marks"], record["question_type"], record["reference_answer"], record["marking_scheme"],
    )
    target = {
        "marks_obtained": record["awarded_marks"],
        "conceptual_understanding": "Strong" if record["awarded_marks"] >= 0.8 * record["max_marks"] else
        "Good" if record["awarded_marks"] >= 0.6 * record["max_marks"] else
        "Developing" if record["awarded_marks"] >= 0.3 * record["max_marks"] else
        "Limited" if record["awarded_marks"] > 0 else "Not demonstrated",
        "justification": record["justification"],
        "correct_points": [p["point"] for p, s in zip(record["marking_scheme"], record["points_status"]) if s == "full"],
        "missing_points": record["missing_concepts"],
        "incorrect_points": [],
        "teacher_feedback": record["improvement_feedback"],
        "suggestions": [f"Add: {short(m, 110)}" for m in record["missing_concepts"][:2]] or ["Support your answer with one more detail."],
        "reference_ids": [position],
    }
    return {"example_id": record["example_id"], "group": record["group"], "subject": record["subject"],
            "max_marks": record["max_marks"], "question_type": record["question_type"], "marks": record["awarded_marks"],
            "messages": messages, "target": target}


def split_groups(records, val=0.1, test=0.15, seed=3):
    groups = sorted({r["group"] for r in records})
    random.Random(seed).shuffle(groups)
    n_test, n_val = int(len(groups) * test), int(len(groups) * val)
    test_g, val_g = set(groups[:n_test]), set(groups[n_test : n_test + n_val])
    split = lambda r: "test" if r["group"] in test_g else "val" if r["group"] in val_g else "train"
    return {name: [r for r in records if split(r) == name] for name in ("train", "val", "test")}


def write_jsonl(path: Path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def build(pdf_dir: Path, out_dir: Path, target: int = 2400, seed: int = 7) -> dict:
    records = build_records(pdf_dir, target, seed)
    passages = load_passages(pdf_dir)
    passages_by_id = {p.passage_id: p for plist in passages.values() for p in plist}
    splits = split_groups(records)
    out_dir = Path(out_dir)
    write_jsonl(out_dir / "teacher_dataset.jsonl", records)
    rng = random.Random(seed)
    for name, rows in splits.items():
        write_jsonl(out_dir / f"sft_{name}.jsonl", [to_sft(r, passages_by_id, rng) for r in rows])
        write_jsonl(out_dir / f"records_{name}.jsonl", rows)
    summary = {
        "records": len(records), "splits": {k: len(v) for k, v in splits.items()},
        "by_subject": dict(Counter(r["subject"] for r in records)),
        "by_max_marks": dict(sorted(Counter(r["max_marks"] for r in records).items())),
        "by_variant": dict(Counter(r["answer_variant"] for r in records)),
        "by_source_kind": dict(Counter(r["source"]["kind"] for r in records)),
        "labels": "rubric-derived (construction), not human-teacher labels",
    }
    (out_dir / "dataset_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR)
    parser.add_argument("--out", type=Path, default=Path("data/teacher_dataset"))
    parser.add_argument("--target", type=int, default=2400)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    print(json.dumps(build(args.pdf_dir, args.out, args.target, args.seed), indent=2))


if __name__ == "__main__":
    main()
