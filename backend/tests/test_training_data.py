import json

from training.build_dataset import add_typo, build, label_for, teacher_examples, load_passages, split_train_val
from training.metrics import grading_metrics, quadratic_weighted_kappa
from src.evaluator import parse_evaluation
from tests.conftest import SYLLABUS_DIR
import random


def test_build_dataset_matches_inference_prompt_and_schema(tmp_path):
    summary = build(SYLLABUS_DIR, tmp_path, max_examples=60)
    assert summary["train"] > 20 and summary["val"] >= 1 and summary["teacher_rows"] == 0
    train = [json.loads(line) for line in open(tmp_path / "train.jsonl", encoding="utf-8")]
    val_groups = {json.loads(line)["group"] for line in open(tmp_path / "val.jsonl", encoding="utf-8")}
    assert not ({e["group"] for e in train} & val_groups)  # no passage leaks into validation
    for example in train[:40]:
        system, user = example["messages"]
        assert system["role"] == "system" and "Retrieved syllabus evidence" in user["content"]
        parsed = parse_evaluation(json.dumps(example["target"]))  # targets are valid app-schema JSON
        assert parsed["marks_obtained"] == example["target"]["marks_obtained"]
        assert example["target"]["reference_ids"][0] in (1, 2, 3)
    marks = {e["marks"] for e in train}
    assert 0 in marks and 5 in marks and len(marks) >= 4  # balanced across the rubric


def test_teacher_csv_is_merged(tmp_path):
    csv_path = tmp_path / "labels.csv"
    csv_path.write_text("subject,chapter,question,answer,marks,feedback\nenglish,Papa's Spectacles,What is Papa searching for?,his glasses,4,Good\n", encoding="utf-8")
    rows = teacher_examples(csv_path, load_passages(SYLLABUS_DIR))
    assert len(rows) == 3 and rows[0]["marks"] == 4 and rows[0]["target"]["teacher_feedback"] == "Good"
    bad = tmp_path / "bad.csv"
    bad.write_text("subject,chapter,question,answer,marks\nenglish,x,q,a,9\n", encoding="utf-8")
    import pytest
    with pytest.raises(ValueError):
        teacher_examples(bad, load_passages(SYLLABUS_DIR))


def test_helpers():
    assert label_for(5) == "Strong" and label_for(0) == "Not demonstrated" and label_for(2.5) == "Developing"
    assert add_typo("elephants everywhere wandered", random.Random(1)) != "elephants everywhere wandered"
    train, val = split_train_val([{"group": i % 10} for i in range(100)])
    assert train and val and not ({e["group"] for e in train} & {e["group"] for e in val})


def test_metrics():
    assert quadratic_weighted_kappa([1, 2, 3], [1, 2, 3]) == 1.0
    m = grading_metrics([5, 4, 3, 0], [5, 3.5, None, 1])
    assert m["valid_json_rate"] == 0.75 and m["exact_match"] == round(1 / 3, 4) and m["within_one_mark"] == 1.0
    assert grading_metrics([1], [None])["mean_absolute_error"] is None


def test_encode_example_masks_prompt_and_appends_eos():
    from training.train_grader import encode_example

    class FakeTok:
        eos_token = "<eos>"

        def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=True):
            return "|".join(m["content"] for m in messages) + "|ASSISTANT:"

        def __call__(self, text, add_special_tokens=False):
            assert add_special_tokens is False  # must match inference-time tokenisation
            return {"input_ids": list(range(len(text.split())))}

    example = {"messages": [{"role": "system", "content": "a b"}, {"role": "user", "content": "c d e"}], "target": {"x": 1}}
    out = encode_example(FakeTok(), example, max_length=100)
    n_prompt = out["labels"].index(next(v for v in out["labels"] if v != -100))
    assert all(v == -100 for v in out["labels"][:n_prompt]) and all(v != -100 for v in out["labels"][n_prompt:])
    assert len(out["input_ids"]) == len(out["labels"]) == len(out["attention_mask"])
    assert encode_example(FakeTok(), example, max_length=3) == {}  # over-long examples are skipped, never truncated
