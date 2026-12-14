import json

import pymupdf
import pytest

from src.embeddings import HashingEncoder
from src.evaluator import AnswerEvaluator, EvaluationOutputError, parse_evaluation
from src.grader_prompt import build_messages
from src.syllabus import IndexUnavailableError, NoEvidenceError, SyllabusRetriever, derive_chapter_title, split_semantic_chunks


@pytest.fixture()
def retriever(tmp_path):
    from tests.conftest import SYLLABUS_DIR

    return SyllabusRetriever(SYLLABUS_DIR, tmp_path / "idx.sqlite3", HashingEncoder())


def test_derive_chapter_title():
    assert derive_chapter_title("Let us Recite\n1 Papa’s Spectacles\nToday our papa", "x") == "Papa’s Spectacles"
    assert derive_chapter_title("6. Every Drop Counts\nPawan Gupta", "x") == "Every Drop Counts"
    assert derive_chapter_title("5\nChapter\nChapter\nFar and Near\nIdentify the units", "x") == "Far and Near"


def test_split_semantic_chunks_headings():
    chunks = split_semantic_chunks("INTRODUCTION\n" + "Plants need water and light to grow well. " * 5)
    assert chunks and chunks[0][1] == "INTRODUCTION"


def test_retrieval_is_subject_scoped_and_indexes_lazily(retriever):
    passages = retriever.retrieve("english", "", "Where did Papa lose his spectacles?")
    assert passages and all(p.subject == "english" for p in passages)
    assert "pap" in passages[0].text.lower()
    maths = retriever.retrieve("Mathematics", "Fractions", "Which is bigger, 1/2 or 1/3 of a chocolate?")
    assert all(p.subject == "maths" for p in maths)


def test_no_evidence_for_unrelated_query(retriever):
    with pytest.raises(NoEvidenceError):
        retriever.retrieve("english", "", "zxqv blorptastic quantum chromodynamics", minimum_similarity=0.5)


def test_missing_subject_folder(tmp_path):
    empty = SyllabusRetriever(tmp_path / "none", tmp_path / "i.sqlite3", HashingEncoder())
    with pytest.raises(IndexUnavailableError):
        empty.retrieve("evs", "", "anything about animals")


def test_encoder_change_triggers_reindex(retriever):
    retriever.index_pending("english")
    assert retriever.stats()["subjects"]["english"]["ready"] == 1

    class Other(HashingEncoder):
        name = "other-encoder"

    retriever._encoder = Other()
    retriever.retrieve("english", "", "Papa spectacles")  # re-indexes silently
    assert retriever.stats()["encoder"] == "other-encoder"
    assert retriever.stats()["subjects"]["english"]["ready"] == 1


def test_removed_bundled_document_stays_removed(retriever):
    docs = retriever.list_documents("english")
    retriever.index_pending("english")
    retriever.remove_document(docs[0]["id"])
    assert retriever.list_documents("english") == []
    assert retriever.index_pending("english")["indexed"] == 0


@pytest.fixture()
def evaluator(retriever):
    return AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)


def test_blank_answer_gets_zero(evaluator):
    report = evaluator.evaluate("", "What is Papa searching for?", "english")
    assert report.marks_obtained == 0 and report.answers[0].grader == "none"


def test_good_beats_wrong_beats_irrelevant(evaluator):
    q = "What is Papa searching for?"
    good = evaluator.evaluate("Papa is searching for his spectacles.", q, "english").marks_obtained
    wrong = evaluator.evaluate("Papa is searching for his goat in the garden.", q, "english").marks_obtained
    junk = evaluator.evaluate("I like cricket and ice cream.", q, "english").marks_obtained
    assert good >= 4 and wrong <= 2 and junk == 0
    assert good > wrong >= junk


def test_marks_are_half_steps_and_bounded(evaluator):
    for answer in ["Papa lost them", "spectacles", "Papa looked here and there for his spectacles that he lost."]:
        marks = evaluator.evaluate(answer, "What is Papa searching for?", "english").marks_obtained
        assert 0 <= marks <= 5 and marks * 2 == int(marks * 2)


def test_maths_arithmetic_question_is_checked_exactly(evaluator):
    assert evaluator.evaluate("20 / 4 = 5", "What is 20 / 4?", "maths").marks_obtained == 5
    wrong = evaluator.evaluate("20 / 4 = 6", "What is 20 / 4?", "maths")
    assert wrong.marks_obtained <= 1.5 and any("Expected 5" in p for p in wrong.incorrect_points)


def test_references_and_low_ocr_warning(evaluator):
    report = evaluator.evaluate("Papa is searching for his spectacles.", "What is Papa searching for?", "english", ocr_confidence=0.3)
    assert report.ocr_confidence_warning and "uncertain" in report.teacher_feedback.lower()
    assert report.syllabus_references and report.syllabus_references[0].page >= 1


def test_unknown_subject_and_empty_question(evaluator):
    with pytest.raises(ValueError):
        evaluator.evaluate("x", "q", "history")
    with pytest.raises(ValueError):
        evaluator.evaluate("x", "  ", "english")


# ---- LLM path (fake model; no torch needed)
class FakeLLM:
    model_name = "fake"
    adapter_loaded = False
    loaded = True

    def __init__(self, response):
        self.response = response

    def generate(self, messages, max_new_tokens=400):
        assert messages[0]["role"] == "system" and "Student answer" in messages[1]["content"]
        return self.response


def test_parse_evaluation_is_lenient_but_safe():
    parsed = parse_evaluation('```json\n{"marks_obtained": "3.3/5", "teacher_feedback": "ok"}\n```')
    assert parsed["marks_obtained"] == 3.5 and parsed["correct_points"] == []
    for bad in ["no json here", '{"marks_obtained": 9, "teacher_feedback": "x"}', '{"marks_obtained": 2}']:
        with pytest.raises(EvaluationOutputError):
            parse_evaluation(bad)


def test_llm_output_used_and_validated(retriever):
    payload = {"marks_obtained": 4, "conceptual_understanding": "Good", "correct_points": ["a"], "missing_points": [],
               "incorrect_points": [], "teacher_feedback": "Nice work.", "suggestions": [], "reference_ids": [2, 99]}
    evaluator = AnswerEvaluator(backend="llm", syllabus_retriever=retriever, llm=FakeLLM(json.dumps(payload)))
    report = evaluator.evaluate("Papa lost his spectacles.", "What is Papa searching for?", "english")
    assert report.marks_obtained == 4 and report.answers[0].grader == "llm"
    assert len(report.answers[0].syllabus_references) == 1  # invalid id 99 ignored


def test_llm_garbage_falls_back_in_auto_mode_but_not_in_llm_mode(retriever):
    auto = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, llm=FakeLLM("sorry, I cannot"))
    report = auto.evaluate("Papa is searching for his spectacles.", "What is Papa searching for?", "english")
    assert report.answers[0].grader == "heuristic_fallback" and report.marks_obtained >= 4
    strict = AnswerEvaluator(backend="llm", syllabus_retriever=retriever, llm=FakeLLM("sorry, I cannot"))
    with pytest.raises(EvaluationOutputError):
        strict.evaluate("x y z", "What is Papa searching for?", "english")


def test_arithmetic_overlay_applies_to_llm_grades(retriever):
    payload = {"marks_obtained": 5, "teacher_feedback": "Great"}
    evaluator = AnswerEvaluator(backend="llm", syllabus_retriever=retriever, llm=FakeLLM(json.dumps(payload)))
    report = evaluator.evaluate("12 x 3 = 35", "Explain how to multiply 12 by 3 using fractions of a whole.", "maths", chapter="Fractions")
    assert report.marks_obtained == 4 and any("Arithmetic error" in p for p in report.incorrect_points)


def test_heuristic_handles_ocr_typos_partial_reasons_unsupported_and_narrator(evaluator):
    q1 = evaluator.evaluate("para is searching for his spector #", "What is Papa searching for?", "english", chapter="Papa's Spectacles", max_marks=2)
    q1_garbled = evaluator.evaluate("para is searching for his spector #", "of that is rape searching for the month", "english", chapter="Papa's Spectacles", max_marks=2)
    q2 = evaluator.evaluate("He needs spectacles to read", "Why does para need his spectacles?", "english", chapter="Papa's Spectacles", max_marks=2)
    q3 = evaluator.evaluate("He searched in the garden", "where did Papa look for his spectacles?", "english", chapter="Papa's Spectacles", max_marks=2)
    q4 = evaluator.evaluate("He finds his spectacles on his head", "where does Papa finally find his spectacles?", "english", chapter="Papa's Spectacles", max_marks=2)
    q5 = evaluator.evaluate("The child tells Papa that his spectacles are on his head", "who tells Papa where his spectacles are?", "english", chapter="Papa's Spectacles", max_marks=2)
    assert q1.marks_obtained == 2.0 and q1_garbled.marks_obtained == 2.0
    assert q2.marks_obtained == 1.0
    assert q3.marks_obtained == 0.0
    assert q4.marks_obtained == 2.0
    assert q5.marks_obtained == 2.0
    assert q1.answers[0].student_answer == "para is searching for his spector #"
    assert "para->papa" in q1.answers[0].justification and "spector->spectacl" in q1.answers[0].justification
    assert not any("touch the red star" in m.lower() for m in q2.missing_points)
    assert not q1.answers[0].low_evidence and not q5.answers[0].low_evidence


def test_activity_instructions_excluded_from_reference_clauses():
    from src.clauses import is_reference_clause

    assert not is_reference_clause("Touch the red star with the tip of your nose, and look at the candle.")
    assert not is_reference_clause("Move 3 matchsticks to make 3 squares.")


def test_prompt_contains_evidence_and_rubric(retriever):
    passages = retriever.retrieve("english", "", "Papa spectacles")
    text = build_messages("english", "", "Q?", "A.", passages)[1]["content"]
    assert "Retrieved syllabus evidence" in text and "Marking rubric" in text and "[1]" in text
    english = build_messages("english", "", "Q?", "A.", passages)[1]["content"]
    evs = build_messages("evs", "", "Q?", "A.", passages)[1]["content"]
    maths = build_messages("maths", "", "Q?", "A.", passages)[1]["content"]
    assert "Accept accurate paraphrases" in english and "minor language errors" in english
    assert "environmental or scientific understanding" in evs and "age-appropriate language" in evs
    assert "independently verified arithmetic" in maths and "wrong final calculation" in maths


def test_document_listing_returns_boolean_managed_flag(retriever):
    """An integer 0 here used to be rendered as a stray '0' in the React UI (`{doc.managed && ...}`)."""
    docs = retriever.list_documents("english")
    assert docs and all(type(d["managed"]) is bool for d in docs)
    assert type(retriever.get_document(docs[0]["id"])["managed"]) is bool


def _make_irrelevant_chapter_retriever():
    from src.syllabus import SyllabusPassage

    class IrrelevantRetriever:
        encoder = HashingEncoder()

        def retrieve(self, subject, chapter, question, top_k=5, **kwargs):
            return [
                SyllabusPassage(
                    passage_id=1,
                    subject=subject,
                    chapter="Wooden Bench - 40 g",
                    topic="Balance Scale",
                    page_number=8,
                    source_pdf="bench.pdf",
                    text="Compare the mass of a wooden bench and a feather on a scale.",
                    similarity=0.35,
                )
            ]

        def evidence_strength(self, passages):
            return float(passages[0].similarity) if passages else 0.0

        def chapter_passages(self, subject, chapter):
            return []

    return IrrelevantRetriever()


def test_chapter_mismatch_excludes_irrelevant_passages_and_warns():
    retriever = _make_irrelevant_chapter_retriever()
    evaluator = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    report = evaluator.evaluate(
        "2 l = 2000 ml",
        "Convert 2 litres into millilitres.",
        "maths",
        chapter="Volume and Capacity",
        max_marks=2,
    )
    ans = report.answers[0]
    assert ans.low_evidence is True
    assert "chapter mismatch warning" in ans.justification.lower()
    assert ans.syllabus_references == []
    assert report.marks_obtained == 2.0


def test_low_confidence_ocr_preserves_text_flags_review_and_ignores_noise(evaluator):
    noisy_math = "20x00, UsCD remaln 2000 ml"
    report = evaluator.evaluate(
        noisy_math,
        "Convert 2 litres into millilitres.",
        "maths",
        chapter="Fractions",
        ocr_confidence=0.48,
        max_marks=2,
    )
    ans = report.answers[0]
    assert report.ocr_confidence_warning is True
    assert ans.ocr_confidence == 0.48
    assert ans.student_answer == noisy_math
    assert not any("UsCD" in p or "remaln" in p or "Arithmetic error" in p for p in ans.incorrect_points)
    assert "ocr" in ans.justification.lower()


def test_maths_conversions_partial_credit_and_wrong_answers(evaluator):
    # Correct unit conversion and numerical equivalence
    exact = evaluator.evaluate("2 l = 2000 ml", "Convert 2 litres into millilitres.", "maths", chapter="Fractions", max_marks=2)
    equiv = evaluator.evaluate("3 km = 300000 cm", "Convert 3 km into m.", "maths", chapter="Fractions", max_marks=2)
    assert exact.marks_obtained == 2.0 and equiv.marks_obtained == 2.0

    # Correct numeric value with missing target unit receives partial deduction
    no_unit = evaluator.evaluate("2 * 1000 = 2000", "Convert 2 litres into millilitres.", "maths", chapter="Fractions", max_marks=2)
    assert 0.5 <= no_unit.marks_obtained < 2.0
    assert any("unit" in p.lower() for p in no_unit.missing_points)

    # Word problem: correct operation, result, and unit
    word_ok = evaluator.evaluate("8 - 3 = 5 litres remaining", "A bucket has 8 litres of water. 3 litres are used. How much water remains?", "maths", chapter="Fractions", max_marks=2)
    assert word_ok.marks_obtained == 2.0

    # Partially correct: right conversion factor / operation, wrong final calculation
    partial = evaluator.evaluate("2 * 1000 = 200 ml", "Convert 2 litres into millilitres.", "maths", chapter="Fractions", max_marks=2)
    assert 0 < partial.marks_obtained < 2.0
    assert "method is correct" in partial.teacher_feedback.lower()

    # Completely incorrect answer gets zero and never invents correct steps
    wrong = evaluator.evaluate("500 kg", "Convert 2 litres into millilitres.", "maths", chapter="Fractions", max_marks=2)
    assert wrong.marks_obtained == 0.0 and wrong.correct_points == []


def test_meta_prompt_separation_irrelevant_rag_isolation_and_model_identity():
    retriever = _make_irrelevant_chapter_retriever()
    seen = {}

    class CapturingMetaManager:
        def describe(self):
            return {"models": [{"id": "meta", "available": True, "issues": []}], "active_family": "meta"}

        def generate(self, family, messages, max_new_tokens=400):
            seen["family"] = family
            seen["messages"] = messages
            return json.dumps({
                "marks_obtained": 0,
                "conceptual_understanding": "Not demonstrated",
                "justification": "No chapter passage available.",
                "correct_points": [],
                "missing_points": ["Convert litres"],
                "incorrect_points": ["Wooden Bench - 40 g"],
                "teacher_feedback": "Check units.",
                "suggestions": [],
                "reference_ids": [1],
            })

    ev = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=CapturingMetaManager())
    report = ev.evaluate(
        "2 l = 2000 ml",
        "Convert 2 litres into millilitres.",
        "maths",
        chapter="Volume and Capacity",
        model="meta",
        max_marks=2,
    )
    assert seen["family"] == "meta"
    prompt_user = seen["messages"][1]["content"]
    assert "Student answer (evaluate only what the student wrote" in prompt_user
    assert "Retrieved syllabus evidence (do not confuse with student answer)" in prompt_user
    assert "(none relevant" in prompt_user
    assert "Wooden Bench" not in prompt_user
    assert "Deterministic math verification:" in prompt_user
    assert report.answers[0].grader == "meta" and report.model_source.startswith("meta")
    assert report.answers[0].syllabus_references == []
    assert "chapter mismatch warning" in report.answers[0].justification.lower()
    assert report.marks_obtained == 2.0  # verified math answer not penalized for missing irrelevant passage

    # Partial calculation with wrong final result under Meta
    partial_report = ev.evaluate(
        "2 * 1000 = 200 ml",
        "Convert 2 litres into millilitres.",
        "maths",
        chapter="Volume and Capacity",
        model="meta",
        max_marks=2,
    )
    assert 0 < partial_report.marks_obtained < 2.0
    assert partial_report.answers[0].grader == "meta"

    # Explicit Meta unavailable must raise, never silently fall back
    class FailingMetaManager(CapturingMetaManager):
        def generate(self, family, messages, max_new_tokens=400):
            from src.llm_grader import ModelUnavailableError
            raise ModelUnavailableError("Meta Llama offline")

    strict_ev = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=FailingMetaManager())
    with pytest.raises(Exception, match="Meta Llama offline"):
        strict_ev.evaluate("2 l = 2000 ml", "Convert 2 litres into millilitres.", "maths", model="meta", max_marks=2)


def test_multi_question_math_sheet_stepwise_partial_credit_and_chapter_mismatch():
    """Verify Q1-Q4 multi-question segmentation, stepwise math grading, and chapter mismatch isolation."""
    from src.segmenter import QuestionSegmenter

    retriever = _make_irrelevant_chapter_retriever()
    ocr_sheet = (
        "Q1 Convert 3 kg into grams (2 marks)\n"
        "Answer: 3 × 1000 = 3000 grams.\n"
        "Q2 A bag contains 5 kg of rice. If 2 kg is used, how much rice is left? (2 marks)\n"
        "Answer: 5 - 2 = 2 kg.\n"
        "Q3 Convert 2 litres into millilitres (2 marks)\n"
        "Answer: 2 × 1000 = 2000 ml.\n"
        "Q4 A water tank contains 8 litres. If 3 litres are used, how much water remains? (2 marks)\n"
        "Answer: 8 + 3 = 11 litres."
    )
    pairs = QuestionSegmenter().segment_questions_answers(ocr_sheet)
    assert len(pairs) == 4
    eval_items = [
        {"question": p["question"], "student_answer": p["answer"], "max_marks": 2.0}
        for p in pairs
    ]

    # Rule-based offline evaluator
    rule_ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    rule_rep = rule_ev.evaluate_many(
        eval_items, "maths", chapter="how big? how heavy?", ocr_confidence=0.58, model="rule_based"
    )
    assert [a.marks_obtained for a in rule_rep.answers] == [2.0, 1.0, 2.0, 0.0]
    assert rule_rep.marks_obtained == 5.0 and rule_rep.maximum_marks == 8.0
    assert rule_rep.ocr_confidence_warning is True
    assert all(a.syllabus_references == [] for a in rule_rep.answers)
    assert all("chapter mismatch warning" in a.justification.lower() for a in rule_rep.answers)

    # Meta Llama path preserves grader identity and excludes unrelated chapter passages
    class StubMetaManager:
        def describe(self):
            return {"models": [{"id": "meta", "available": True, "issues": []}], "active_family": "meta"}

        def generate(self, family, messages, max_new_tokens=400):
            assert "Wooden Bench" not in messages[1]["content"]
            return json.dumps({
                "marks_obtained": 0,
                "conceptual_understanding": "Developing",
                "justification": "Evaluated steps.",
                "correct_points": [],
                "missing_points": [],
                "incorrect_points": [],
                "teacher_feedback": "Checked steps.",
                "suggestions": [],
                "reference_ids": [1],
            })

    meta_ev = AnswerEvaluator(backend="auto", syllabus_retriever=retriever, manager=StubMetaManager())
    meta_rep = meta_ev.evaluate_many(
        eval_items, "maths", chapter="how big? how heavy?", ocr_confidence=0.58, model="meta"
    )
    assert [a.marks_obtained for a in meta_rep.answers] == [2.0, 1.0, 2.0, 0.0]
    assert meta_rep.marks_obtained == 5.0 and meta_rep.maximum_marks == 8.0
    assert all(a.grader == "meta" for a in meta_rep.answers)
    assert meta_rep.model_source.startswith("meta")


def test_evs_evaluation_semantic_partial_wrong_and_chapter_grounded(retriever):
    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    q = "How do animals use their sense of smell?"
    paraphrase = ev.evaluate(
        "Animals use different senses to survive. Many creatures locate their companions by smell, while eagles spot prey from a great distance.",
        q, "evs", chapter="Super Senses", max_marks=4,
    )
    partial = ev.evaluate("Animals find food by smell.", q, "evs", chapter="Super Senses", max_marks=4)
    wrong = ev.evaluate("Cricket bats and spaceships fly to Mars every Tuesday.", q, "evs", chapter="Super Senses", max_marks=4)
    assert paraphrase.marks_obtained > partial.marks_obtained > wrong.marks_obtained
    assert wrong.marks_obtained == 0.0 and wrong.incorrect_points
    assert paraphrase.syllabus_references and paraphrase.syllabus_references[0].chapter == "Super Senses"


def test_scoring_consistency_and_pointwise_sum(retriever):
    from src.grader_prompt import point_payload

    scheme = [
        {"point": "Ants leave a scent trail", "marks": 1.0},
        {"point": "Other ants follow the smell", "marks": 1.0},
    ]
    passages = retriever.retrieve("evs", "Super Senses", "How do ants find their way?", top_k=2)
    resp = json.dumps({
        "points": [
            {"id": 1, "status": "correct", "quote": "leave a scent"},
            {"id": 2, "status": "partial", "quote": "follow"},
        ]
    })
    parsed = point_payload(resp, scheme, 2.0, "Ants leave a scent and other ants follow.", passages)
    assert parsed["marks_obtained"] == 1.5
    assert "Total" in parsed["justification"]

    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    rep = ev.evaluate_many(
        [
            {"question": "What is Papa searching for?", "student_answer": "Papa is searching for his spectacles.", "max_marks": 2},
            {"question": "Where does Papa find his spectacles?", "student_answer": "On his head.", "max_marks": 2},
            {"question": "Why does Papa need spectacles?", "student_answer": "I like cricket.", "max_marks": 1},
        ],
        "english", chapter="Papa's Spectacles",
    )
    assert rep.marks_obtained == sum(a.marks_obtained for a in rep.answers)
    assert rep.maximum_marks == sum(a.maximum_marks for a in rep.answers) == 5.0
    assert all(0 <= a.marks_obtained <= a.maximum_marks for a in rep.answers)


def test_point_payload_validation_and_paraphrase_tolerance(retriever):
    from src.grader_prompt import point_payload

    scheme = [
        {"point": "Ants leave a scent trail", "marks": 1.0},
        {"point": "Other ants follow the smell", "marks": 1.0},
    ]
    passages = retriever.retrieve("evs", "Super Senses", "Why do ants move in a line?", top_k=2)

    # Missing classification (only 1 of 2 IDs)
    with pytest.raises(ValueError, match="Expected 2 classifications"):
        point_payload(json.dumps({"points": [{"id": 1, "status": "correct", "quote": ""}]}), scheme, 2.0, "Ants leave a scent.", passages)

    # Duplicate ID
    with pytest.raises(ValueError, match="Duplicate"):
        point_payload(json.dumps({"points": [{"id": 1, "status": "correct"}, {"id": 1, "status": "partial"}]}), scheme, 2.0, "Ants leave a scent.", passages)

    # Invalid status
    with pytest.raises(ValueError, match="Invalid classification status"):
        point_payload(json.dumps({"points": [{"id": 1, "status": "wrong"}, {"id": 2, "status": "missing"}]}), scheme, 2.0, "Ants leave a scent.", passages)

    # Credit on empty answer
    with pytest.raises(ValueError, match="empty student answer"):
        point_payload(json.dumps({"points": [{"id": 1, "status": "correct"}, {"id": 2, "status": "missing"}]}), scheme, 2.0, "   ", passages)

    # Paraphrased quote is accepted without crashing
    ok = point_payload(
        json.dumps({"points": [{"id": 1, "status": "correct", "quote": "they drop a chemical odor"}, {"id": 2, "status": "correct", "quote": "friends trace it"}]}),
        scheme, 2.0, "Ants drop a scent as they walk so their friends can trace the path.", passages,
    )
    assert ok["marks_obtained"] == 2.0
    assert ok["point_validated"] is True


def test_point_grading_retry_with_short_prompt(retriever):
    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    passages = retriever.retrieve("evs", "Super Senses", "Why do ants move in a line?", top_k=2)
    scheme = [{"point": "Ants leave a scent on the ground", "marks": 2.0}]
    calls = []

    def fake_generate(choice, messages, max_new_tokens):
        calls.append((choice, len(messages), max_new_tokens))
        if len(calls) == 1:
            return "not valid json"
        return json.dumps({"points": [{"id": 1, "status": "correct"}]})

    ev._generate = fake_generate
    payload = ev._llm_payload("meta", "evs", "Super Senses", "Why do ants move in a line?", "Ants leave a smell trail for others to follow.", passages, False, 2.0, "short", scheme[0]["point"], scheme)
    assert len(calls) == 2
    assert payload["marks_obtained"] == 2.0
    assert payload["point_validated"] is True
    assert payload["point_retried"] is True


def test_evs_five_question_sheet_independent_and_low_ocr(retriever):
    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    items = [
        {"question_number": 1, "question": "How do animals use their sense of smell?", "student_answer": "Animals use smell to find food, recognize friends and sense danger.", "max_marks": 2.0},
        {"question_number": 2, "question": "Why do ants move in a line?", "student_answer": "Ants leave a smell on the ground and other ants follow it.", "max_marks": 2.0},
        {"question_number": 3, "question": "How do dogs help humans with their sense of smell?", "student_answer": "Dogs help find things.", "max_marks": 2.0},
        {"question_number": 4, "question": "What happens when you drop something sweet on the ground?", "student_answer": "Within minutes many ants collect around it.", "max_marks": 2.0},
        {"question_number": 5, "question": "Why does a sleeping dog wake up when you walk past?", "student_answer": "Cars run on petrol.", "max_marks": 2.0},
    ]
    rep = ev.evaluate_many(items, "evs", chapter="Super Senses", ocr_confidence=0.58)
    assert len(rep.answers) == 5
    assert rep.ocr_confidence_warning is True
    assert rep.marks_obtained == sum(a.marks_obtained for a in rep.answers)
    assert rep.maximum_marks == 10.0
    assert all(0 <= a.marks_obtained <= a.maximum_marks for a in rep.answers)
    assert rep.answers[0].marks_obtained >= rep.answers[2].marks_obtained > rep.answers[4].marks_obtained
    assert rep.answers[4].marks_obtained == 0.0


def test_evs_super_senses_drop_sweet_avoids_playground_roti():
    from src.marking_scheme import build_marking_scheme

    ev = AnswerEvaluator(backend="heuristic")
    q = "What happens when you drop something sweet on the ground?"
    ps = ev.syllabus_retriever.retrieve("evs", "Super Senses", q, top_k=5)
    sch = build_marking_scheme(q, ps, 2.0, ev._heuristic_grader(), ev.syllabus_retriever.encoder)
    assert sch["points"]
    point_text = sch["points"][0]["point"].lower()
    assert "sweet" in point_text and "ants" in point_text
    assert "playground" not in point_text and "roti" not in point_text


def test_maths_score_consistency_and_no_contradictory_concepts(retriever):
    from src.arithmetic import assess_math_answer, check_arithmetic

    # Decimal and integer arithmetic verification
    assert [c.actual for c in check_arithmetic("0.1 + 4 = 4.1")] == [4.1]
    assert [c.correct for c in check_arithmetic("5 - 2.2 = 2.8")] == [True]
    assert [c.correct for c in check_arithmetic("2 + 1000 = 200")] == [False]
    assert assess_math_answer("A tank contains 8 litres of water. If 3 litres are used, how much remains?", "8 - 3 = 5 litres", 2.0).marks == 2.0

    # Deterministic override must synchronize justification, correct_points, and feedback (no 1/2 vs 0/2 contradiction)
    class FakeLLM:
        def generate(self, messages, max_new_tokens=400):
            return json.dumps({
                "marks_obtained": 1.0,
                "conceptual_understanding": "Developing",
                "correct_points": ["Use the correct conversion relation (multiply by 1000)"],
                "missing_points": ["Write the final converted value with unit (2000 ml)"],
                "incorrect_points": [],
                "justification": "Point 1 is stated correctly: +1. Total: 1 out of 2.",
                "teacher_feedback": "To improve: add point 2.",
                "suggestions": ["Add: Write the final converted value with unit (2000 ml)"],
                "reference_ids": [],
            })

    ev = AnswerEvaluator(backend="llm", syllabus_retriever=retriever, llm=FakeLLM())
    rep = ev.evaluate("2 + 1000 = 200.000ml", "convert 2 litres into milliliters?", "maths", chapter="Fractions", ocr_confidence=0.58, max_marks=2.0)
    ans = rep.answers[0]
    assert ans.marks_obtained == 0.0
    assert ans.low_evidence is True
    assert "Total: 1 out of 2" not in ans.justification
    assert "Final awarded mark: 0/2" in ans.justification
    assert ans.correct_points == []
    assert any("1002" in x for x in ans.incorrect_points)

    # Contradictory identical correct_points and missing_points are deduplicated
    class ContradictoryLLM:
        def generate(self, messages, max_new_tokens=400):
            return json.dumps({
                "marks_obtained": 1.0,
                "conceptual_understanding": "Developing",
                "correct_points": ["Add 0.1 and 4", "= 5"],
                "missing_points": ["Add 0.1 and 4", "= 5"],
                "incorrect_points": [],
                "justification": "Partial.",
                "teacher_feedback": "Review working.",
                "suggestions": ["Add: Add 0.1 and 4"],
                "reference_ids": [],
            })

    ev2 = AnswerEvaluator(backend="llm", syllabus_retriever=retriever, llm=ContradictoryLLM())
    rep2 = ev2.evaluate("20 / 4 = 5", "Calculate 20 / 4", "maths", chapter="Fractions", ocr_confidence=0.58, max_marks=2.0)
    ans2 = rep2.answers[0]
    assert not (set(ans2.correct_points) & set(ans2.missing_points))
    assert ans2.low_evidence is True


def test_five_maths_questions_all_correct_and_incorrect_cases(retriever):
    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    correct_items = [
        {"question_number": 1, "question": "Convert 3 kg into grams.", "student_answer": "3 × 1000 = 3000 grams.", "max_marks": 2.0},
        {"question_number": 2, "question": "A bag contains 5 kg of rice. If 2 kg is used, how much remains?", "student_answer": "5 - 2 = 3 kg.", "max_marks": 2.0},
        {"question_number": 3, "question": "Convert 2 litres into millilitres.", "student_answer": "2 × 1000 = 2000 ml.", "max_marks": 2.0},
        {"question_number": 4, "question": "A tank contains 8 litres of water. If 3 litres are used, how much remains?", "student_answer": "8 - 3 = 5 litres.", "max_marks": 2.0},
        {"question_number": 5, "question": "Calculate 20 / 4.", "student_answer": "20 / 4 = 5.", "max_marks": 2.0},
    ]
    rep = ev.evaluate_many(correct_items, "maths", chapter="Fractions")
    assert [a.marks_obtained for a in rep.answers] == [2.0, 2.0, 2.0, 2.0, 2.0]
    assert rep.marks_obtained == 10.0 and rep.maximum_marks == 10.0
    assert all(len(a.marking_scheme) == 2 for a in rep.answers)
    assert all(a.syllabus_references == [] for a in rep.answers)

    mixed_wrong = [
        {"question_number": 1, "question": "Convert 3 kg into grams.", "student_answer": "3 × 1000 = 3000 grams.", "max_marks": 2.0},
        {"question_number": 2, "question": "A bag contains 5 kg of rice. If 2 kg is used, how much remains?", "student_answer": "2 kg", "max_marks": 2.0},
        {"question_number": 3, "question": "Convert 2 litres into millilitres.", "student_answer": "2 + 1000 = 1002 ml", "max_marks": 2.0},
        {"question_number": 4, "question": "A tank contains 8 litres of water. If 3 litres are used, how much remains?", "student_answer": "8 + 3 = 11 litres.", "max_marks": 2.0},
        {"question_number": 5, "question": "Calculate 20 / 4.", "student_answer": "20 / 4 = 4", "max_marks": 2.0},
    ]
    rep_w = ev.evaluate_many(mixed_wrong, "maths", chapter="Fractions", ocr_confidence=0.58)
    assert [a.marks_obtained for a in rep_w.answers] == [2.0, 0.0, 0.0, 0.0, 0.0]
    assert rep_w.ocr_confidence_warning is True
    assert all(a.low_evidence is True for a in rep_w.answers)


def test_maths_fractions_only_five_questions():
    ev = AnswerEvaluator(backend="heuristic")
    items = [
        {"question_number": 1, "question": "Add 1/4 + 2/4.", "student_answer": "1/4 + 2/4 = 3/4.", "max_marks": 2.0},
        {"question_number": 2, "question": "Subtract 1/5 from 4/5.", "student_answer": "4/5 - 1/5 = 2/5.", "max_marks": 2.0},
        {"question_number": 3, "question": "Which is greater: 1/2 or 1/4?", "student_answer": "1/2 is greater than 1/4.", "max_marks": 2.0},
        {"question_number": 4, "question": "Add 1/3 + 1/3.", "student_answer": "1/3 + 1/3 = 3/3.", "max_marks": 2.0},
        {"question_number": 5, "question": "Write the fraction for 3 parts out of 8 equal parts.", "student_answer": "5/8.", "max_marks": 2.0},
    ]
    rep = ev.evaluate_many(items, "maths", chapter="Fractions")
    assert [a.marks_obtained for a in rep.answers] == [2.0, 1.0, 2.0, 1.0, 0.0]
    assert rep.marks_obtained == 6.0 and rep.maximum_marks == 10.0
    assert all(a.syllabus_references and a.syllabus_references[0].chapter == "Fractions" for a in rep.answers)


def test_maths_fractions_excludes_unrelated_narrative_scheme():
    from unittest.mock import patch
    from src.syllabus import SyllabusPassage

    ev = AnswerEvaluator(backend="heuristic")
    narrative_passage = SyllabusPassage(
        passage_id=1,
        subject="maths",
        chapter="Fractions",
        topic="Fractions story",
        page_number=5,
        source_pdf="eemm109.pdf",
        text="He makes a whole using two different fraction pieces. He draws horizontal lines to divide the shapes into more equal parts.",
        similarity=0.45,
    )
    with patch.object(ev.syllabus_retriever, "retrieve", return_value=[narrative_passage]):
        rep = ev.evaluate_many(
            [{"question_number": 1, "question": "Compare 1/2 and 1/4", "student_answer": "unreadable", "max_marks": 2.0}],
            "maths",
            chapter="Fractions",
        )
    assert len(rep.answers) == 1
    assert rep.answers[0].marking_scheme == []
    assert not any("horizontal lines" in str(m).lower() for m in rep.answers[0].marking_scheme)
    assert not any("fraction pieces" in str(m).lower() for m in rep.answers[0].marking_scheme)


def test_decimals_five_question_isolated_evaluation(tmp_path):
    from src.syllabus import SyllabusRetriever

    syllabus_dir = tmp_path / "syllabus"
    maths_dir = syllabus_dir / "maths"
    maths_dir.mkdir(parents=True)
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for line in [
        "1 Decimals",
        "Meaning of Decimal Numbers",
        "A decimal number is a number that has a decimal point.",
        "The decimal point separates the whole number part from the fractional part.",
        "Tenths and Hundredths Place",
        "The first digit after the decimal point is in the tenths place.",
        "The second digit after the decimal point is in the hundredths place.",
        "Reading and Writing Decimal Numbers",
        "Seven tenths is written in decimal form as 0.7.",
        "Comparing decimal numbers compares place values from left to right.",
    ]:
        page.insert_textbox(pymupdf.Rect(50, y, 545, y + 40), line, fontsize=12)
        y += 45
    doc.save(maths_dir / "decimals.pdf")

    retriever = SyllabusRetriever(syllabus_dir, tmp_path / "idx.sqlite3", HashingEncoder())
    ev = AnswerEvaluator(backend="heuristic", syllabus_retriever=retriever)
    items = [
        {"question_number": 1, "question": "What is a decimal number?", "student_answer": "A decimal number has a decimal point.", "max_marks": 2.0},
        {"question_number": 2, "question": "What is the place value of 5 in 3.5?", "student_answer": "5", "max_marks": 2.0},
        {"question_number": 3, "question": "Write seven tenths in decimal form.", "student_answer": "0.7", "max_marks": 2.0},
        {"question_number": 4, "question": "Which is greater: 0.8 or 0.5?", "student_answer": "0.5 is greater.", "max_marks": 2.0},
        {"question_number": 5, "question": "In 4.26, what is the digit in the hundredths place?", "student_answer": "6", "max_marks": 2.0},
    ]
    rep = ev.evaluate_many(items, "maths", chapter="Decimals")
    assert len(rep.answers) == 5
    assert rep.answers[0].marks_obtained >= 1.5
    assert rep.answers[1].marks_obtained == 1.0
    assert rep.answers[2].marks_obtained == 2.0
    assert rep.answers[3].marks_obtained == 0.0
    assert rep.answers[4].marks_obtained == 2.0
    assert all(
        all(ref.chapter == "Decimals" for ref in a.syllabus_references)
        for a in rep.answers
    )


def test_decimal_excludes_unrelated_dividend_and_travellers_chapters():
    from unittest.mock import patch
    from src.syllabus import SyllabusPassage

    ev = AnswerEvaluator(backend="heuristic")
    unrelated = [
        SyllabusPassage(1, "maths", "Dividend (N) Divisor (D) Quotient (Q)", "Dividend", 4, "eemm.pdf", "Now fill the place value chart.", 0.52),
        SyllabusPassage(2, "maths", "We the Travellers — I", "Travellers", 8, "eemm.pdf", "Find the digit in the hundredths place on the chart.", 0.48),
    ]
    with patch.object(ev.syllabus_retriever, "retrieve", return_value=unrelated):
        rep = ev.evaluate_many(
            [
                {"question_number": 2, "question": "What is the place value of 5 in 3.5?", "student_answer": "5", "max_marks": 2.0},
                {"question_number": 5, "question": "In 4.26 , What is the digit in the\nIt hundredths place?", "student_answer": "6", "max_marks": 2.0},
            ],
            "maths",
            chapter="Decimal",
            ocr_confidence=0.58,
        )
    assert len(rep.answers) == 2
    assert all(a.syllabus_references == [] for a in rep.answers)
    assert all(a.low_evidence is True for a in rep.answers)
    assert not any("place value chart" in str(m).lower() for a in rep.answers for m in a.marking_scheme)
    assert rep.answers[0].marks_obtained == 1.0
    assert rep.answers[1].marks_obtained == 2.0


def test_decimal_question_specific_scheme_without_syllabus():
    from unittest.mock import patch
    from src.syllabus import SyllabusPassage

    ev = AnswerEvaluator(backend="heuristic")
    unrelated = [
        SyllabusPassage(1, "maths", "The Dairy Farm", "Dairy Farm", 2, "eemm.pdf", "Calculate milk sold in litres.", 0.50),
        SyllabusPassage(2, "maths", "Dividend (N) Divisor (D) Quotient (Q)", "Dividend", 4, "eemm.pdf", "Now fill the place value chart.", 0.52),
        SyllabusPassage(3, "maths", "We the Travellers — I", "Travellers", 8, "eemm.pdf", "How many km did they travel?", 0.48),
    ]
    items = [
        {"question_number": 1, "question": "What is a decimal number?", "student_answer": "A decimal number has a decimal point.", "max_marks": 2.0},
        {"question_number": 2, "question": "What is the place value of 5?", "student_answer": "5.000000000000000", "max_marks": 2.0},
        {"question_number": 3, "question": "Write seven tenths in decimal form.", "student_answer": "0.7", "max_marks": 2.0},
        {"question_number": 4, "question": "Which is greater: 0.8 or 0.5?", "student_answer": "0.5 is greater.", "max_marks": 2.0},
        {"question_number": 5, "question": "In 4.26, what is the digit in the hundredths place?", "student_answer": "6", "max_marks": 2.0},
    ]
    with patch.object(ev.syllabus_retriever, "retrieve", return_value=unrelated):
        rep = ev.evaluate_many(items, "maths", chapter="Decimal")

    assert len(rep.answers) == 5
    assert all(a.syllabus_references == [] and a.low_evidence is True for a in rep.answers)
    assert rep.answers[0].marking_scheme and "decimal point" in rep.answers[0].marking_scheme[0].point.lower()
    assert rep.answers[1].marking_scheme and not any("units" in p.point.lower() for p in rep.answers[1].marking_scheme)
    assert rep.answers[2].marks_obtained == 2.0
    assert rep.answers[3].marks_obtained == 0.0
    assert rep.answers[4].marks_obtained == 2.0
