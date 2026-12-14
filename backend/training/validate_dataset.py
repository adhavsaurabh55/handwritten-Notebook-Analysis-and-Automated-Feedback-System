"""Validate a teacher-style grading dataset. Exit code 1 if any ERROR is found.

    python -m training.validate_dataset --data data/teacher_dataset/teacher_dataset.jsonl [--pdf-dir ../ncert_data] [--report report.json]

Checks (ERROR unless noted):
  schema     required fields, types, allowed max_marks (1/2/3/5), question types, subject names
  marks      0 <= awarded <= max, half-mark steps, scheme marks sum to max, awarded == marks recomputed independently from
             per-point statuses and the irrelevant-sentence deduction, never full marks with a missing/partial/wrong point
  grounding  every scheme point (reference answer) is found in the cited source PDF page text (normalised comparison)
  length     minimum reference-answer length per mark band ("5-mark answers must be detailed")
  format     no control characters / PDF artefacts, sensible length
  duplicates exact (question + answer) duplicates; near-duplicate student answers for one question (WARNING);
             near-duplicate questions across items (WARNING)
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from src.paths import DEFAULT_PDF_DIR
from src.syllabus import extract_pdf_pages
from src.textutils import content_terms, round_half

REQUIRED = ["example_id", "subject", "chapter", "question", "question_type", "max_marks", "reference_answer", "marking_scheme",
            "student_answer", "awarded_marks", "justification", "missing_concepts", "improvement_feedback", "source"]
MIN_WORDS = {1: 1, 2: 12, 3: 24, 5: 45}
TYPES = {"very_short", "short", "medium", "long", "numerical"}
SUBJECTS = {"english", "maths", "evs"}


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower().replace("’", "'"))


def jaccard(a: str, b: str) -> float:
    x, y = set(content_terms(a)), set(content_terms(b))
    return len(x & y) / len(x | y) if x and y else 0.0


def load_pages(pdf_dir: Path) -> dict:
    pages = {}
    for subject in SUBJECTS:
        for pdf in sorted((Path(pdf_dir) / subject).glob("*.pdf")):
            try:
                pages[(subject, pdf.name)] = {n: norm(t) for n, t in extract_pdf_pages(pdf)}
            except Exception:
                continue
    return pages


def recompute(record) -> float:
    marks = 0.0
    for point, status in zip(record["marking_scheme"], record.get("points_status", [])):
        marks += point["marks"] if status == "full" else point["marks"] / 2 if status == "partial" else 0.0
    marks -= 0.5 * record.get("irrelevant_statements", 0)
    return max(0.0, min(record["max_marks"], round_half(marks)))


def validate(records: list, pdf_dir: Path = None, near_dup_threshold: float = 0.9) -> dict:
    errors, warnings = [], []
    err = lambda rec, msg: errors.append({"example_id": rec.get("example_id"), "error": msg})
    warn = lambda rec, msg: warnings.append({"example_id": rec.get("example_id"), "warning": msg})
    pages = load_pages(pdf_dir) if pdf_dir else None
    exact, by_question = set(), defaultdict(list)
    ids = Counter(r.get("example_id") for r in records)

    for r in records:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            err(r, f"missing fields {missing}")
            continue
        if ids[r["example_id"]] > 1:
            err(r, "duplicate example_id")
        if r["subject"] not in SUBJECTS:
            err(r, f"unknown subject {r['subject']}")
        if r["question_type"] not in TYPES:
            err(r, f"unknown question_type {r['question_type']}")
        if r["max_marks"] not in (1, 2, 3, 5):
            err(r, f"max_marks {r['max_marks']} not in 1/2/3/5")
            continue
        if not isinstance(r["student_answer"], str) or not r["question"].strip() or not r["reference_answer"].strip():
            err(r, "empty question / reference answer or non-string student answer")
            continue
        # ---- marks
        m, mx = r["awarded_marks"], r["max_marks"]
        if not (0 <= m <= mx) or abs(m * 2 - round(m * 2)) > 1e-9:
            err(r, f"awarded_marks {m} invalid for max {mx}")
        if abs(sum(p["marks"] for p in r["marking_scheme"]) - mx) > 1e-6:
            err(r, "scheme marks do not sum to max_marks")
        if "points_status" in r:
            if len(r["points_status"]) != len(r["marking_scheme"]):
                err(r, "points_status length differs from scheme")
            elif abs(recompute(r) - m) > 1e-9:
                err(r, f"awarded_marks {m} != recomputed {recompute(r)} from the marking scheme")
            if m >= mx and any(s != "full" for s in r["points_status"]):
                err(r, "full marks given although a point is missing/partial/wrong")
            if m == 0 and all(s == "full" for s in r["points_status"]) and r.get("irrelevant_statements", 0) == 0:
                err(r, "zero marks although every point is correct")
        if not r["student_answer"].strip() and m != 0:
            err(r, "blank answer must get 0")
        # ---- length (detailed reference answers)
        words = len(r["reference_answer"].split())
        if words < MIN_WORDS[mx]:
            err(r, f"reference answer too short for {mx} marks ({words} words < {MIN_WORDS[mx]})")
        # ---- format
        blob = " ".join([r["question"], r["reference_answer"], r["student_answer"], r["justification"]])
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]", blob):
            err(r, "control or replacement characters present")
        if len(r["student_answer"].split()) > 400:
            err(r, "student answer unusually long")
        if not r["justification"].strip() or not r["improvement_feedback"].strip():
            err(r, "missing justification or feedback")
        # ---- grounding in the syllabus PDF
        if pages is not None:
            src = r["source"]
            text = pages.get((r["subject"], src["pdf"]), {}).get(src["page"])
            if text is None:
                err(r, f"source page {src['pdf']} p{src['page']} not found")
            else:
                for point in r["marking_scheme"]:
                    for part in point.get("parts") or [point["point"]]:
                        needle = norm(part)
                        if len(needle) >= 4 and needle not in text:
                            err(r, f"scheme clause not found verbatim on {src['pdf']} p{src['page']}: {part[:60]!r}")
                            break
                    else:
                        if src.get("kind") == "cloze":
                            if norm(point["point"]) not in norm(" ".join(point["parts"])) or "______" not in r["question"]:
                                err(r, "cloze answer is not part of its source sentence")
                        elif "parts" in point and " ".join(point["parts"]) != point["point"]:
                            err(r, "scheme point is not the concatenation of its source clauses")
                        continue
                    break
        # ---- duplicates
        key = (r["question"], norm(r["student_answer"]))
        if key in exact:
            err(r, "exact duplicate (question + student answer)")
        exact.add(key)
        by_question[r["question"]].append(r)

    for question, rows in by_question.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                a, b = rows[i]["student_answer"], rows[j]["student_answer"]
                if len(a.split()) >= 8 and jaccard(a, b) >= near_dup_threshold and rows[i]["awarded_marks"] != rows[j]["awarded_marks"]:
                    warn(rows[i], f"near-identical answers with different marks ({rows[i]['example_id']} vs {rows[j]['example_id']})")
    questions = list(by_question)
    seen_q = []
    for q in questions:
        if any(jaccard(q, other) >= 0.85 and q != other for other in seen_q[-300:]):
            warn({"example_id": by_question[q][0]["example_id"]}, f"near-duplicate question: {q[:60]!r}")
        seen_q.append(q)

    stats = {
        "records": len(records), "questions": len(by_question),
        "by_subject": dict(Counter(r["subject"] for r in records)),
        "by_max_marks": dict(sorted(Counter(r["max_marks"] for r in records).items())),
        "by_question_type": dict(Counter(r["question_type"] for r in records)),
        "by_variant": dict(Counter(r.get("answer_variant") for r in records)),
        "by_mark_fraction": dict(sorted(Counter(round(r["awarded_marks"] / r["max_marks"], 2) for r in records).items())),
        "reference_words_by_max_marks": {
            str(mx): {"min": min(len(r["reference_answer"].split()) for r in records if r["max_marks"] == mx),
                      "max": max(len(r["reference_answer"].split()) for r in records if r["max_marks"] == mx)}
            for mx in sorted({r["max_marks"] for r in records})
        },
        "student_answer_words": {"min": min(len(r["student_answer"].split()) for r in records),
                                 "max": max(len(r["student_answer"].split()) for r in records)},
    }
    return {"ok": not errors, "error_count": len(errors), "warning_count": len(warnings), "stats": stats,
            "errors": errors[:200], "warnings": warnings[:200], "grounding_checked": pages is not None}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=Path("data/teacher_dataset/teacher_dataset.jsonl"))
    parser.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDF_DIR, help="enables the source-grounding check")
    parser.add_argument("--no-grounding", action="store_true")
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    records = [json.loads(line) for line in open(args.data, encoding="utf-8") if line.strip()]
    report = validate(records, None if args.no_grounding else args.pdf_dir)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("ok", "error_count", "warning_count", "grounding_checked")}, indent=2))
    for item in report["errors"][:10]:
        print("ERROR:", item)
    for item in report["warnings"][:5]:
        print("WARNING:", item)
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
