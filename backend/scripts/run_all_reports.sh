#!/usr/bin/env bash
# Regenerates the dataset, validates it, and re-runs every evaluation that backs the numbers in the documentation.
# Usage (from backend/):  bash scripts/run_all_reports.sh        (takes about 3-5 minutes; needs no GPU)
set -euo pipefail
cd "$(dirname "$0")/.."
export STORAGE_DIR="$(mktemp -d)" EMBEDDING_BACKEND=hash
mkdir -p reports
python3 -m training.teacher_dataset --out data/teacher_dataset --target 2400 --seed 7 > /dev/null
python3 -m training.validate_dataset --data data/teacher_dataset/teacher_dataset.jsonl --report reports/dataset_validation.json
for seed in 99 123; do
  python3 -m training.teacher_dataset --out "$STORAGE_DIR/seed$seed" --target 1200 --seed $seed > /dev/null
  python3 -m training.validate_dataset --data "$STORAGE_DIR/seed$seed/teacher_dataset.jsonl" --report "reports/dataset_validation_seed$seed.json" > /dev/null
done
python3 -m training.evaluate_retrieval --records data/teacher_dataset/teacher_dataset.jsonl --out reports/retrieval_evaluation.json > /dev/null
ev() { python3 -m training.evaluate_grader --records "$1" --models rule_based --conditions rag oracle --limit 1200 --out "$2" > /dev/null; }
ev data/teacher_dataset/records_test.jsonl reports/eval_rule_based_shipped_test.json
ev "$STORAGE_DIR/seed99/teacher_dataset.jsonl" reports/eval_rule_based_seed99.json
ev "$STORAGE_DIR/seed123/teacher_dataset.jsonl" reports/eval_rule_based_seed123.json
COUNT_LIST_ITEMS=0 ev "$STORAGE_DIR/seed123/teacher_dataset.jsonl" reports/eval_rule_based_seed123_no_list_counting.json
CHAPTER_SUPPORT=0 ev "$STORAGE_DIR/seed123/teacher_dataset.jsonl" reports/eval_rule_based_seed123_no_chapter_support.json
python3 -m scripts.verify_models --inspect-only --out reports/model_verification_inspect.json > /dev/null
python3 -m scripts.summarize_reports
