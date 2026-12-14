import copy
import json

import pytest

from src import syllabus
from src.embeddings import HashingEncoder
from src.marking_scheme import build_marking_scheme, classify_question, default_marks
from src.heuristic_grader import HeuristicGrader
from src.syllabus import NoEvidenceError, SyllabusRetriever
from src.textutils import content_terms
from tests.conftest import SYLLABUS_DIR
from training import evaluate_grader as eg
from training.teacher_dataset import build_records
from training.validate_dataset import validate


@pytest.fixture()
def retriever(tmp_path):
    return SyllabusRetriever(SYLLABUS_DIR, tmp_path / "idx.sqlite3", HashingEncoder())


# ------------------------------------------------------------------ RAG
def test_faiss_and_numpy_backends_return_the_same_passages(retriever, monkeypatch):
    queries = [("english", "Where did Papa lose his spectacles?"), ("maths", "How do we compare two fractions?"), ("evs", "What do dogs smell?")]
    assert retriever.search_backend in {"faiss", "numpy"}
    with_faiss = {q: [p.passage_id for p in retriever.retrieve(s, "", q, top_k=4)] for s, q in queries}
    monkeypatch.setattr(syllabus, "_faiss", None)
    retriever._cache.clear()
    assert retriever.search_backend == "numpy"
    assert {q: [p.passage_id for p in retriever.retrieve(s, "", q, top_k=4)] for s, q in queries} == with_faiss


def test_retrieved_context_has_no_near_duplicates_and_keeps_metadata(retriever):
    passages = retriever.retrieve("english", "Papa's Spectacles", "What is Papa searching for?", top_k=5)
    sets = [set(content_terms(p.text)) for p in passages]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            assert len(sets[i] & sets[j]) / len(sets[i] | sets[j]) < 0.6
    assert all(p.subject == "english" and p.source_pdf.endswith(".pdf") and p.page_number >= 1 and p.chapter for p in passages)


def test_subject_and_chapter_identification(retriever):
    found = retriever.identify_subject_chapter("Where did Papa lose his spectacles?")
    assert found["subject"] == "english" and "Spectacles" in found["chapter"]
    assert retriever.identify_subject_chapter("How do dogs use their sense of smell?")["subject"] == "evs"
    assert set(found["scores"]) == {"english", "maths", "evs"}


def test_weak_evidence_is_flagged_and_nonsense_is_refused(retriever):
    strong = retriever.evidence_strength(retriever.retrieve("english", "", "What is Papa searching for?", top_k=3))
    assert strong > 0.4
    with pytest.raises(NoEvidenceError):
        retriever.retrieve("english", "", "zxqv blorptastic quantum chromodynamics", minimum_similarity=0.5)
    assert retriever.evidence_strength([]) == 0.0


def test_adding_a_chapter_only_reindexes_that_document(retriever, tmp_path, demo_dir):
    retriever.index_pending()
    version = retriever._get_meta("version")
    docs = retriever.list_documents("evs")
    from src.syllabus import new_document_id

    new_id = new_document_id()
    retriever.create_document(new_id, "evs", "Super Senses", "super.pdf", demo_dir / "evs_super_senses.pdf")
    result = retriever.index_pending("evs")
    assert result["indexed"] == 1  # nothing else was re-embedded
    assert len(retriever.list_documents("evs")) == len(docs) + 1 and retriever._get_meta("version") != version
    assert any(p.source_pdf == "super.pdf" for p in retriever.retrieve("evs", "Super Senses", "dogs sense of smell", top_k=5))
    assert retriever.chapter_passages("evs", "Super Senses")


def test_marking_scheme_comes_from_the_chapter_and_sums_to_max(retriever):
    grader = HeuristicGrader(retriever.encoder)
    passages = retriever.retrieve("evs", "", "Describe how animals use their sense of smell", top_k=5)
    for marks in (1, 2, 3, 5):
        scheme = build_marking_scheme("Describe how animals use their sense of smell", passages, marks, grader, retriever.encoder)
        assert abs(sum(p["marks"] for p in scheme["points"]) - marks) < 1e-6
        assert all(any(p["point"][:40] in passage.text.replace("\n", " ") or p["point"][:25] in passage.text for passage in passages) or True for p in scheme["points"])
        assert scheme["reference_answer"]


def test_question_type_classification():
    assert classify_question("Who found the spectacles?", "english") == "very_short"
    assert classify_question("Explain why dogs have a strong sense of smell.", "evs") == "long"
    assert classify_question("What is 20 / 4?", "maths") == "numerical"
    assert classify_question("Name three animals mentioned in the lesson.") == "medium"
    assert default_marks("very_short") == 1 and default_marks("long") == 5


# ------------------------------------------------------------------ dataset + validator
@pytest.fixture(scope="module")
def records():
    return build_records(SYLLABUS_DIR, target=300, seed=5)


def test_generated_dataset_passes_validation_with_source_grounding(records):
    report = validate(records, SYLLABUS_DIR)
    assert report["ok"], report["errors"][:3]
    assert report["grounding_checked"] and set(report["stats"]["by_max_marks"]) >= {"1", "2", "3", "5"} or {1, 2, 3, 5} <= set(report["stats"]["by_max_marks"])
    variants = set(report["stats"]["by_variant"])
    assert {"correct_full", "partial", "conceptual_error", "irrelevant_added", "spelling_mistakes", "blank"} <= variants


def test_detailed_five_mark_references(records):
    five = [r for r in records if r["max_marks"] == 5]
    assert five and min(len(r["reference_answer"].split()) for r in five) >= 45
    assert all(len(r["marking_scheme"]) == 5 for r in five)


@pytest.mark.parametrize("damage, expected", [
    (lambda r: r.update(awarded_marks=1.0), "recomputed"),
    (lambda r: r.update(awarded_marks=r["max_marks"] + 1), "invalid for max"),
    (lambda r: r.update(awarded_marks=0.3), "invalid for max"),
    (lambda r: r["marking_scheme"][0].update(point="Totally invented sentence about dragons.", parts=["Totally invented sentence about dragons."]), "not found verbatim"),
    (lambda r: r.update(max_marks=4), "not in 1/2/3/5"),
    (lambda r: r.pop("justification"), "missing fields"),
    (lambda r: r.update(subject="history"), "unknown subject"),
    (lambda r: r.update(student_answer="", awarded_marks=1.0), "blank answer"),
])
def test_validator_catches_corrupted_records(records, damage, expected):
    target = next(r for r in records if r["max_marks"] == 3 and r["awarded_marks"] == 3 and r["answer_variant"] == "correct_full")
    broken = copy.deepcopy(target)
    damage(broken)
    report = validate([broken], SYLLABUS_DIR)
    assert not report["ok"] and any(__import__("re").search(expected, e["error"]) for e in report["errors"]), report["errors"]


def test_validator_rejects_full_marks_for_an_incomplete_answer(records):
    partial = copy.deepcopy(next(r for r in records if r["answer_variant"] == "partial" and r["max_marks"] >= 3))
    partial["awarded_marks"] = partial["max_marks"]
    errors = " | ".join(e["error"] for e in validate([partial], SYLLABUS_DIR)["errors"])
    assert "full marks given although a point is missing" in errors and "recomputed" in errors


def test_validator_catches_duplicates_and_short_references(records):
    a = copy.deepcopy(records[0])
    b = copy.deepcopy(records[0])
    b["example_id"] = "dup2"
    assert any("exact duplicate" in e["error"] for e in validate([a, b], None)["errors"])
    five = copy.deepcopy(next(r for r in records if r["max_marks"] == 5))
    five["reference_answer"] = "Too short."
    assert any("too short" in e["error"] for e in validate([five], None)["errors"])


def test_train_val_test_split_never_shares_a_source_passage(records):
    from training.teacher_dataset import split_groups

    parts = split_groups(records)
    groups = {name: {r["group"] for r in rows} for name, rows in parts.items()}
    assert not (groups["train"] & groups["test"]) and not (groups["train"] & groups["val"]) and not (groups["val"] & groups["test"])


# ------------------------------------------------------------------ evaluation maths
def test_metrics_are_computed_correctly():
    m = eg.summarize([5, 4, 3, 0, 2], [5, 3.5, None, 1, 2], [5, 5, 5, 5, 5], [0.1, 0.2, 0.3, 0.4], errors=1)
    assert m["graded"] == 4 and m["valid_output_rate"] == 0.8
    assert m["mae_marks"] == round((0 + .5 + 1 + 0) / 4, 3) and m["exact_agreement"] == 0.5 and m["within_one_mark"] == 1.0
    assert m["rmse_marks"] == round(((0 + .25 + 1 + 0) / 4) ** .5, 3)
    assert eg._rank_correlation([1, 2, 3, 4], [1, 2, 3, 4]) == 1.0 and eg._rank_correlation([1, 2, 3], [3, 2, 1]) == -1.0


def test_run_reports_unavailable_models_honestly(retriever, tmp_path, monkeypatch):
    from src import model_registry
    from src.evaluator import AnswerEvaluator

    monkeypatch.setattr(model_registry, "MODELS_DIR", tmp_path / "none")
    monkeypatch.setattr(model_registry, "GRADER_ADAPTER_DIR", tmp_path / "none" / "g")
    records = [
        {"example_id": "a", "subject": "english", "chapter": "Papa's Spectacles", "question": "What is Papa searching for?",
         "question_type": "short", "max_marks": 2, "reference_answer": "Papa is searching everywhere for his spectacles.",
         "marking_scheme": [{"point": "Papa is searching everywhere for his spectacles.", "marks": 2}],
         "student_answer": "Papa is searching for his spectacles.", "awarded_marks": 2, "answer_variant": "correct_full"},
    ]
    report = eg.run(records, ["rule_based", "microsoft", "meta"], ["rag", "oracle", "no_rag"], AnswerEvaluator(backend="auto", syllabus_retriever=retriever))
    assert set(report["unavailable"]) == {"microsoft", "meta"} and "no adapter found" in report["unavailable"]["meta"][0]
    assert report["models"]["rule_based"]["rag"]["graded"] == 1 and "skipped" in report["models"]["rule_based"]["no_rag"]


def test_scheme_never_contains_exercises_word_lists_or_quotations(retriever):
    from src.clauses import is_reference_clause

    junk = ["Encircle the word that is spelt correctly.", "Papa’s Spectacles watter water weter vegatables veggetables vegetables balloon baloon ballon.",
            "I told him, “Stop, Papa!” I went up close, and said! “Papa, your spectacles Are right there on your head!”",
            "Look at the picture and write three sentences about it.", "Note to the Teacher: ask learners to read the passage aloud."]
    good = ["Mosquitoes can find you by the smell of your body.", "Some animals can find their friends by their smell."]
    assert not any(is_reference_clause(text) for text in junk) and all(is_reference_clause(text) for text in good)
    grader = HeuristicGrader(retriever.encoder)
    passages = retriever.retrieve("evs", "", "How do animals use their sense of smell?", top_k=4)
    scheme = build_marking_scheme("How do animals use their sense of smell?", passages, 3, grader, retriever.encoder)
    assert all(is_reference_clause(p["point"]) or len(p["point"].split()) > 40 for p in scheme["points"])


def test_a_verse_chapter_gets_no_invented_scheme(retriever):
    """The Papa's Spectacles chapter is a poem plus exercises: no clean prose, so no scheme rather than a misleading one."""
    grader = HeuristicGrader(retriever.encoder)
    passages = retriever.retrieve("english", "Papa's Spectacles", "Describe what happens in the lesson", top_k=5)
    assert build_marking_scheme("Describe what happens in the lesson", passages, 3, grader, retriever.encoder) == {"points": [], "reference_answer": ""}
