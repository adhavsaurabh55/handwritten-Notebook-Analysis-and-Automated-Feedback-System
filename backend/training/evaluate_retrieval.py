"""Measure RAG retrieval quality against the dataset's known source pages.

    python -m training.evaluate_retrieval --records data/teacher_dataset/teacher_dataset.jsonl

For every distinct question we know which PDF page the answer came from. Reported:
  source_hit@k        the source page (same PDF and page) is among the top-k retrieved passages
  source_pdf_hit@k    the source chapter (PDF) is among the top-k retrieved passages
  subject_accuracy    subject identified from the question text alone (no subject given)
  chapter_accuracy    chapter identified from the question text alone (no hint given)
Both with the chapter name given (as the upload form allows) and without it.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from src.syllabus import SyllabusRetriever


def evaluate(records, retriever: SyllabusRetriever, ks=(1, 3, 4, 5)) -> dict:
    questions = {}
    for r in records:
        questions.setdefault((r["subject"], r["question"]), r)
    cases = list(questions.values())
    out = {"questions": len(cases), "encoder": retriever.encoder.name, "search_backend": retriever.search_backend}
    buckets = defaultdict(lambda: defaultdict(list))
    ident_subject, ident_chapter = [], []
    for r in cases:
        src = r["source"]
        for mode, hint in (("with_chapter_hint", r["chapter"]), ("no_hint", "")):
            try:
                passages = retriever.retrieve(r["subject"], hint, r["question"], top_k=max(ks))
            except Exception:
                passages = []
            for k in ks:
                top = passages[:k]
                buckets[mode][f"source_hit@{k}"].append(any(p.source_pdf == src["pdf"] and p.page_number == src["page"] for p in top))
                buckets[mode][f"source_pdf_hit@{k}"].append(any(p.source_pdf == src["pdf"] for p in top))
        try:
            found = retriever.identify_subject_chapter(r["question"], "")
            ident_subject.append(found["subject"] == r["subject"])
            ident_chapter.append(found["subject"] == r["subject"] and found["chapter"] == r["chapter"])
        except Exception:
            ident_subject.append(False)
            ident_chapter.append(False)
    out["retrieval"] = {mode: {k: round(sum(v) / len(v), 4) for k, v in values.items()} for mode, values in buckets.items()}
    out["subject_accuracy"] = round(sum(ident_subject) / len(ident_subject), 4)
    out["chapter_accuracy"] = round(sum(ident_chapter) / len(ident_chapter), 4)
    by_type = defaultdict(list)
    for r in cases:
        by_type[r["question_type"]].append(r)
    out["by_question_type_source_hit@4_with_hint"] = {}
    for qtype, rows in sorted(by_type.items()):
        hits = []
        for r in rows:
            passages = retriever.retrieve(r["subject"], r["chapter"], r["question"], top_k=4)
            hits.append(any(p.source_pdf == r["source"]["pdf"] and p.page_number == r["source"]["page"] for p in passages))
        out["by_question_type_source_hit@4_with_hint"][qtype] = {"questions": len(rows), "hit": round(sum(hits) / len(hits), 4)}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--records", type=Path, default=Path("data/teacher_dataset/teacher_dataset.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("reports/retrieval_evaluation.json"))
    args = parser.parse_args()
    records = [json.loads(line) for line in open(args.records, encoding="utf-8") if line.strip()]
    result = evaluate(records, SyllabusRetriever())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
