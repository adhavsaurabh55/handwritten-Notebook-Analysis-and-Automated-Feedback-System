"""Evaluate any grader (rule_based / microsoft / meta) on the held-out test split of the teacher-style dataset.

    python -m training.evaluate_grader --records data/teacher_dataset/records_test.jsonl --models rule_based --limit 200
    python -m training.evaluate_grader --models microsoft meta --conditions rag oracle no_rag --limit 150   # on a GPU machine

Conditions (what the grader is given)
  rag      the real pipeline: passages retrieved from the syllabus index + a marking scheme derived from them
  oracle   the dataset's own reference answer + marking scheme (upper bound: perfect scheme) + retrieved passages
  no_rag   no retrieved passages and no scheme (LLMs only): shows what the syllabus context contributes

IMPORTANT - how to read the numbers: gold marks come from the dataset construction rubric, not from human teachers.
They show how closely a grader follows that rubric, and compare models on identical cases. They do not prove agreement
with a teacher. Only models that actually ran are reported; unavailable models are listed with the reason.
"""
import argparse
import json
import math
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from src.evaluator import AnswerEvaluator, EvaluationOutputError
from src.llm_grader import ModelUnavailableError
from src.model_registry import resolve

CONDITIONS = ("rag", "oracle", "no_rag")


def load_records(path: Path, limit: Optional[int] = None, seed: int = 11) -> list[dict]:
    import random

    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    if limit and limit < len(rows):  # stratified by max_marks so every answer length is represented
        rng = random.Random(seed)
        buckets = defaultdict(list)
        for row in rows:
            buckets[row["max_marks"]].append(row)
        picked = []
        per = max(1, limit // len(buckets))
        for _, bucket in sorted(buckets.items()):
            picked += rng.sample(bucket, k=min(per, len(bucket)))
        rows = picked
    return rows


def _rank_correlation(a: list[float], b: list[float]) -> Optional[float]:
    """Spearman correlation (average ranks)."""
    if len(a) < 3 or len(set(a)) < 2 or len(set(b)) < 2:
        return None

    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result

    ra, rb = ranks(a), ranks(b)
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return round(num / den, 4) if den else None


def summarize(gold: list[float], pred: list[Optional[float]], maxes: list[float], seconds: list[float], errors: int) -> dict:
    pairs = [(g, p, m) for g, p, m in zip(gold, pred, maxes) if p is not None]
    result = {"cases": len(gold), "graded": len(pairs), "failed": errors}
    if not pairs:
        return {**result, "valid_output_rate": 0.0}
    diffs = [p - g for g, p, _ in pairs]
    frac = [abs(p - g) / m for g, p, m in pairs]
    partial = [(g / m, p / m) for g, p, m in pairs if 0 < g < m]
    over = sum(p > m + 1e-9 for _, p, m in pairs)
    result.update(
        valid_output_rate=round(len(pairs) / len(gold), 4),
        mae_marks=round(statistics.fmean(abs(d) for d in diffs), 3),
        rmse_marks=round(math.sqrt(statistics.fmean(d * d for d in diffs)), 3),
        mae_percent_of_max=round(100 * statistics.fmean(frac), 2),
        exact_agreement=round(sum(abs(d) < 1e-9 for d in diffs) / len(pairs), 4),
        within_half_mark=round(sum(abs(d) <= 0.5 + 1e-9 for d in diffs) / len(pairs), 4),
        within_one_mark=round(sum(abs(d) <= 1.0 + 1e-9 for d in diffs) / len(pairs), 4),
        bias_marks=round(statistics.fmean(diffs), 3),
        exceeded_max=over,
        partial_credit_cases=len(partial),
        partial_credit_spearman=_rank_correlation([x for x, _ in partial], [y for _, y in partial]),
        mean_seconds_per_answer=round(statistics.fmean(seconds), 3) if seconds else None,
        p95_seconds_per_answer=round(sorted(seconds)[int(0.95 * (len(seconds) - 1))], 3) if seconds else None,
    )
    return result


def by_group(records, gold, pred, maxes, key) -> dict:
    out = {}
    groups = defaultdict(list)
    for r, g, p, m in zip(records, gold, pred, maxes):
        groups[str(key(r))].append((g, p, m))
    for name, rows in sorted(groups.items()):
        usable = [(g, p, m) for g, p, m in rows if p is not None]
        out[name] = {"cases": len(rows),
                     "mae_marks": round(statistics.fmean(abs(p - g) for g, p, _ in usable), 3) if usable else None,
                     "within_one_mark": round(sum(abs(p - g) <= 1 for g, p, _ in usable) / len(usable), 3) if usable else None}
    return out


def evaluate_model(evaluator: AnswerEvaluator, model: str, condition: str, records: list[dict], progress=None) -> dict:
    gold, pred, maxes, seconds, errors, samples = [], [], [], [], 0, []
    peak_gb = None
    for index, record in enumerate(records, start=1):
        gold.append(record["awarded_marks"])
        maxes.append(record["max_marks"])
        started = time.time()
        try:
            kwargs = dict(model=model, max_marks=record["max_marks"], question_type=record["question_type"], use_rag=condition != "no_rag")
            if condition == "oracle":
                kwargs.update(reference_answer=record["reference_answer"], marking_scheme=record["marking_scheme"])
            report = evaluator.evaluate(record["student_answer"], record["question"], record["subject"], chapter=record["chapter"], **kwargs)
            answer = report.answers[0]
            pred.append(answer.marks_obtained)
            seconds.append(round(time.time() - started, 3))
            if len(samples) < 6:
                samples.append({"id": record["example_id"], "gold": record["awarded_marks"], "pred": answer.marks_obtained,
                                "max": record["max_marks"], "justification": answer.justification[:240], "grader": answer.grader})
        except ModelUnavailableError:
            raise
        except (EvaluationOutputError, ValueError):
            pred.append(None)
            errors += 1
        if progress and index % 25 == 0:
            progress(index, len(records))
    try:
        import torch

        if torch.cuda.is_available():
            peak_gb = round(torch.cuda.max_memory_allocated() / 1e9, 2)
    except ImportError:
        pass
    result = summarize(gold, pred, maxes, seconds, errors)
    result["peak_gpu_gb"] = peak_gb
    result["by_max_marks"] = by_group(records, gold, pred, maxes, lambda r: r["max_marks"])
    result["by_subject"] = by_group(records, gold, pred, maxes, lambda r: r["subject"])
    result["by_variant"] = by_group(records, gold, pred, maxes, lambda r: r.get("answer_variant"))
    result["samples"] = samples
    return result


def run(records, models, conditions, evaluator=None, progress=None) -> dict:
    evaluator = evaluator or AnswerEvaluator()
    report = {"records": len(records), "models": {}, "unavailable": {}}
    for model in models:
        if model in {"microsoft", "meta"}:
            spec = resolve(model)
            if not spec.available:
                report["unavailable"][model] = spec.issues
                continue
        report["models"][model] = {}
        for condition in conditions:
            if model == "rule_based" and condition == "no_rag":
                report["models"][model][condition] = {"skipped": "the rule-based grader cannot grade without retrieved evidence"}
                continue
            try:
                report["models"][model][condition] = evaluate_model(evaluator, model, condition, records, progress)
            except ModelUnavailableError as error:
                report["unavailable"][model] = [str(error)]
                report["models"].pop(model, None)
                break
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--records", type=Path, default=Path("data/teacher_dataset/records_test.jsonl"))
    parser.add_argument("--models", nargs="+", default=["rule_based"], choices=["rule_based", "microsoft", "meta"])
    parser.add_argument("--conditions", nargs="+", default=["rag", "oracle"], choices=list(CONDITIONS))
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--out", type=Path, default=Path("reports/model_evaluation.json"))
    args = parser.parse_args()
    records = load_records(args.records, args.limit)
    report = run(records, args.models, args.conditions, progress=lambda i, n: print(f"  {i}/{n}", flush=True))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for model, conds in report["models"].items():
        for cond, m in conds.items():
            print(model, cond, {k: m.get(k) for k in ("graded", "mae_marks", "rmse_marks", "exact_agreement", "within_one_mark", "mean_seconds_per_answer")})
    for model, why in report["unavailable"].items():
        print("NOT RUN:", model, "->", "; ".join(why))
    print("saved", args.out)


if __name__ == "__main__":
    main()
