"""Syllabus-grounded answer evaluation: RAG -> marking scheme -> (Microsoft | Meta | rule-based) grader -> validated result.

Both LLM families receive IDENTICAL inputs: the same retrieved passages, expected answer, marking scheme, rubric and
output schema. Only the model that reasons about the answer differs.

GRADER_BACKEND:  auto (default) | llm | heuristic
  auto       use an available fine-tuned LLM family, else the offline rubric grader (also the fallback if an LLM fails)
  llm        LLM only; failures are reported instead of falling back
  heuristic  never use an LLM
`model` per request: auto | microsoft | meta | rule_based. An explicit choice is never silently replaced.
"""
import json
import logging
import os
import re
import time
from contextlib import nullcontext
from typing import Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.arithmetic import assess_math_answer, check_arithmetic, decimal_question_scheme, expected_result
from src.embeddings import Encoder
from src.grader_prompt import build_messages, extract_json_object, load_prompt_template, normalize_payload, reconcile_scheme_payload, build_point_messages, point_payload
from src.heuristic_grader import HeuristicGrader
from src.llm_grader import ModelManager, ModelUnavailableError
from src.marking_scheme import build_marking_scheme, classify_question
from src.model_registry import FAMILIES, resolve
from src.syllabus import NoEvidenceError, SyllabusPassage, SyllabusRetriever, validate_subject
from src.textutils import content_terms, round_half, split_sentences

logger = logging.getLogger(__name__)
LOW_OCR_CONFIDENCE = float(os.getenv("LOW_OCR_CONFIDENCE", "0.6"))
LOW_EVIDENCE = float(os.getenv("LOW_EVIDENCE_STRENGTH", "0.25"))
LLM_RETRY_AFTER_SECONDS = 120
MODEL_CHOICES = ("auto", "microsoft", "meta", "rule_based")


class EvaluationOutputError(ValueError):
    """The grader returned something that cannot be turned into a valid evaluation."""


class SyllabusReference(BaseModel):
    chapter: str
    topic: str
    page: int = Field(ge=1)
    source_pdf: str


class SchemePoint(BaseModel):
    point: str
    marks: float


class AnswerEvaluation(BaseModel):
    question: str
    question_number: Optional[int] = None
    student_answer: str
    question_type: str = "short"
    marks_obtained: float = Field(ge=0)
    maximum_marks: float = Field(default=5, gt=0)
    conceptual_understanding: str
    topic: str
    reference_answer: str = ""
    marking_scheme: list[SchemePoint] = Field(default_factory=list)
    justification: str = ""
    correct_points: list[str]
    missing_points: list[str]
    incorrect_points: list[str]
    teacher_feedback: str
    suggestions: list[str]
    syllabus_references: list[SyllabusReference]
    evidence_confidence: float = 1.0
    low_evidence: bool = False
    ocr_confidence_warning: bool = False
    ocr_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    grader: str = "heuristic"
    inference_seconds: Optional[float] = None

    @field_validator("marks_obtained")
    @classmethod
    def validate_half_mark_increment(cls, value: float) -> float:
        if abs(value * 2 - round(value * 2)) > 1e-6:
            raise ValueError("marks_obtained must be in increments of 0.5.")
        return value

    @model_validator(mode="after")
    def marks_within_maximum(self):
        if self.marks_obtained > self.maximum_marks + 1e-9:
            raise ValueError("marks_obtained cannot exceed maximum_marks.")
        return self


class EvaluationReport(BaseModel):
    subject: str
    chapter: str
    topic: str
    marks_obtained: float = Field(ge=0)
    maximum_marks: float = Field(gt=0)
    conceptual_understanding: str
    correct_points: list[str]
    missing_points: list[str]
    incorrect_points: list[str]
    teacher_feedback: str
    suggestions: list[str]
    syllabus_references: list[SyllabusReference]
    ocr_confidence_warning: bool
    answers: list[AnswerEvaluation]
    model_source: str = "heuristic"


def parse_evaluation(response: str, max_marks: float = 5) -> dict:
    """Parse + validate raw LLM text into the normalised payload."""
    try:
        return normalize_payload(extract_json_object(response), max_marks)
    except ValueError as error:
        raise EvaluationOutputError(str(error)) from error


def _reference(passage: SyllabusPassage) -> SyllabusReference:
    return SyllabusReference(chapter=passage.chapter, topic=passage.topic, page=passage.page_number, source_pdf=passage.source_pdf)


def _norm_chapter(text: str) -> str:
    cleaned = (text or "").replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-")
    return " ".join(cleaned.replace("?", " ").replace("-", " ").casefold().split())


def _chapters_match(requested: str, retrieved: str) -> bool:
    req, got = _norm_chapter(requested), _norm_chapter(retrieved)
    if not req or not got:
        return True
    if req == got or req in got or got in req:
        return True
    req_terms = {t for t in content_terms(req) if not t.isdigit()}
    got_terms = {t for t in content_terms(got) if not t.isdigit()}
    return bool(req_terms and got_terms and (req_terms <= got_terms or got_terms <= req_terms))


_MATH_UNIT_TERMS = {
    "kg", "kgs", "gram", "grams", "gm", "gms", "kilogram", "kilograms",
    "litre", "litres", "liter", "liters", "ml", "millilitre", "millilitres", "milliliter", "milliliters",
    "km", "cm", "mm", "metre", "metres", "meter", "meters",
}


def _passage_relevant(question: str, passage: SyllabusPassage, chapter_mismatch: bool, subject: str = "", requested_chapter: str = "") -> bool:
    q_terms = {t for t in content_terms(question) if not t.isdigit()}
    p_text_terms = set(content_terms(f"{passage.topic} {passage.text}"))
    p_all_terms = p_text_terms | set(content_terms(passage.chapter))
    if chapter_mismatch:
        if subject == "maths" and requested_chapter.strip():
            req_terms = {t for t in content_terms(requested_chapter) if not t.isdigit()}
            if req_terms and not (req_terms & p_all_terms):
                return False
        overlap = q_terms & p_text_terms
        return len(overlap) >= 2 and passage.similarity >= 0.35
    if subject == "maths":
        q_units = q_terms & _MATH_UNIT_TERMS
        if q_units and not (q_units & p_text_terms) and len(q_terms & p_text_terms) < 2:
            return False
        if "fraction" in passage.chapter.casefold() and not (
            re.search(r"\b(?:fraction|numerator|denominator|half|quarter|third|equivalent)\b", question or "", re.I)
            or (re.search(r"\d+\s*/\s*\d+", question or "") and expected_result(question or "") is None)
        ):
            if len(q_terms & p_text_terms) < 2:
                return False
    if q_terms and (q_terms & p_all_terms):
        return True
    return passage.similarity >= 0.45


def _aggregate_report(subject: str, chapter: str, answers: list[AnswerEvaluation], model_source: str) -> EvaluationReport:
    if not answers:
        raise ValueError("At least one answer is required for evaluation.")
    references = {}
    for answer in answers:
        for reference in answer.syllabus_references:
            references[(reference.source_pdf, reference.page, reference.chapter, reference.topic)] = reference
    single = len(answers) == 1
    return EvaluationReport(
        subject=subject,
        chapter=chapter or (answers[0].syllabus_references[0].chapter if answers[0].syllabus_references else ""),
        topic=answers[0].topic,
        marks_obtained=sum(a.marks_obtained for a in answers),
        maximum_marks=sum(a.maximum_marks for a in answers),
        conceptual_understanding=answers[0].conceptual_understanding if single else "Multiple answers evaluated individually",
        correct_points=[p for a in answers for p in a.correct_points],
        missing_points=[p for a in answers for p in a.missing_points],
        incorrect_points=[p for a in answers for p in a.incorrect_points],
        teacher_feedback=answers[0].teacher_feedback
        if single
        else "\n".join(
            f"Question {a.question_number or i + 1} ({a.marks_obtained:g}/{a.maximum_marks:g}): {a.teacher_feedback}"
            for i, a in enumerate(answers)
        ),
        suggestions=[p for a in answers for p in a.suggestions],
        syllabus_references=list(references.values()),
        ocr_confidence_warning=any(a.ocr_confidence_warning for a in answers),
        answers=answers,
        model_source=model_source,
    )


class AnswerEvaluator:
    def __init__(
        self,
        backend: Optional[str] = None,
        syllabus_retriever: Optional[SyllabusRetriever] = None,
        llm=None,
        encoder: Optional[Encoder] = None,
        manager: Optional[ModelManager] = None,
    ):
        self.backend = (backend or os.getenv("GRADER_BACKEND", "auto")).lower()
        if self.backend not in {"auto", "llm", "heuristic"}:
            raise ValueError("GRADER_BACKEND must be one of: auto, llm, heuristic.")
        self.syllabus_retriever = syllabus_retriever or SyllabusRetriever(encoder=encoder)
        self.manager = manager or ModelManager()
        self._injected = llm  # any object with generate(messages, max_new_tokens) - used by tests and notebooks
        self._heuristic: Optional[HeuristicGrader] = None
        self._family_errors: dict[str, tuple[float, str]] = {}

    # ------------------------------------------------------------------ introspection
    def models(self) -> list[dict]:
        rows = [{"id": "auto", "label": "Automatic (best available)", "available": True, "status": "ready"}]
        rows += self.manager.status()
        rows.append({"id": "rule_based", "label": "Rule-based (offline baseline)", "available": True, "status": "ready"})
        for row in rows:
            error = self._family_errors.get(row["id"])
            if error:
                row["last_error"] = error[1]
        return rows

    def default_choice(self) -> str:
        if self.backend == "heuristic":
            return "rule_based"
        if self._injected is not None:
            return "injected"
        preferred = os.getenv("DEFAULT_MODEL_FAMILY")
        order = ([preferred] if preferred in FAMILIES else []) + [f for f in FAMILIES if f != preferred]
        for family in order:
            error = self._family_errors.get(family)
            recent_error = error and time.time() - error[0] < LLM_RETRY_AFTER_SECONDS
            if resolve(family).available and not recent_error:
                return family
        return "rule_based"

    @property
    def model_source(self) -> str:
        choice = self.default_choice()
        return choice if choice in {"rule_based", "injected"} else self._source_label(choice)

    def describe(self) -> dict:
        return {
            "requested_backend": self.backend,
            "active_grader": self.model_source if self.default_choice() != "rule_based" else "heuristic",
            "default_model": self.default_choice(),
            "models": self.models(),
            "llm_error": next((msg for _, msg in self._family_errors.values()), None),
        }

    def _source_label(self, family: str) -> str:
        spec = resolve(family)
        if spec.gguf_path:
            return f"{family}:{spec.base_model}+merged-GGUF"
        return f"{family}:{spec.base_model}{'+adapter' if spec.adapter_dir else ''}"

    # ------------------------------------------------------------------ internals
    def _heuristic_grader(self) -> HeuristicGrader:
        if self._heuristic is None:
            self._heuristic = HeuristicGrader(self.syllabus_retriever.encoder)
        return self._heuristic

    def _choose(self, model: Optional[str]) -> str:
        choice = (model or "auto").lower().replace("-", "_")
        if choice in {"heuristic", "rule", "rulebased"}:
            choice = "rule_based"
        if choice not in MODEL_CHOICES and choice != "injected":
            raise ValueError(f"Unknown model '{model}'. Choose one of: {', '.join(MODEL_CHOICES)}.")
        if choice == "auto":
            return self.default_choice()
        if choice in FAMILIES and self.backend == "heuristic":
            raise ModelUnavailableError("LLM grading is disabled (GRADER_BACKEND=heuristic).")
        return choice

    def _generate(self, choice: str, messages: list, max_new_tokens: int) -> str:
        if choice == "injected":
            return self._injected.generate(messages, max_new_tokens)
        return self.manager.generate(choice, messages, max_new_tokens)

    def _llm_payload(self, choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme, math_summary=None) -> dict:
        point_attempt_failed = False
        if choice == "meta" and subject != "maths" and scheme and os.getenv("POINT_GRADING", "1") == "1":
            messages = build_point_messages(subject, chapter, question, answer, passages, warning, scheme, max_marks=max_marks)
            budget = min(320, 80 + 65 * len(scheme))
            raw = self._generate(choice, messages, budget)
            try:
                return point_payload(raw, scheme, max_marks, answer, passages)
            except ValueError as error:
                logger.warning("Point grading format rejected (%s); retrying with compact repair prompt", error)
                ids_csv = ", ".join(str(i) for i in range(1, len(scheme) + 1))
                retry_msgs = [
                    {"role": "system", "content": f'Reply ONLY with valid JSON: {{"points":[{{"id":1,"status":"correct|partial|missing"}}]}} containing each ID ({ids_csv}) exactly once.'},
                    {"role": "user", "content": json.dumps({"question": question, "student_answer": answer, "concepts": [{"id": i, "concept": p["point"]} for i, p in enumerate(scheme, 1)]}, ensure_ascii=False)},
                ]
                try:
                    retried = point_payload(self._generate(choice, retry_msgs, min(220, 60 + 50 * len(scheme))), scheme, max_marks, answer, passages)
                    retried["point_retried"] = True
                    return retried
                except ValueError as retry_error:
                    logger.warning("Point grading retry rejected (%s); using original grading prompt", retry_error)
                    point_attempt_failed = True
        template = None
        if choice in FAMILIES:
            spec = resolve(choice)
            template = load_prompt_template(spec.adapter_dir)
        prompt_passages = passages[:2] if (subject == "maths" and math_summary and max_marks <= 2) else passages
        messages = build_messages(subject, chapter, question, answer, prompt_passages, warning, max_marks, qtype, reference, scheme, template, math_summary=math_summary)
        if subject == "maths" and math_summary:
            budget = int(min(260, 140 + 40 * max_marks))
        else:
            budget = int(min(800, 300 + 60 * max_marks))
        text = self._generate(choice, messages, budget)
        try:
            payload = parse_evaluation(text, max_marks)
        except EvaluationOutputError:
            retry = messages + [
                {"role": "assistant", "content": text[:1500]},
                {"role": "user", "content": f"That was not valid. Reply with ONLY the JSON object; marks_obtained must be between 0 and {max_marks:g} in steps of 0.5."},
            ]
            payload = parse_evaluation(self._generate(choice, retry, budget), max_marks)
        if point_attempt_failed:
            payload["point_fallback"] = True
        return payload

    def _grade_payload(self, choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme, scheme_provided, explicit, support=None, math_summary=None):
        """Returns (payload, grader_label, seconds)."""
        started = time.time()
        if choice != "rule_based":
            try:
                payload = self._llm_payload(choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme, math_summary=math_summary)
                self._family_errors.pop(choice, None)
                label = choice if choice != "injected" else "llm"
                return payload, label, round(time.time() - started, 2)
            except (EvaluationOutputError, ModelUnavailableError, RuntimeError, OSError) as error:
                if self.backend == "llm" or (explicit and choice in FAMILIES):
                    raise
                if not isinstance(error, EvaluationOutputError):
                    self._family_errors[choice] = (time.time(), str(error)[:300])
                logger.warning("LLM grading failed (%s); using the offline rubric grader.", error)
                payload = self._heuristic_grader().grade(subject, question, answer, passages[:3], warning, max_marks, scheme if scheme_provided else None, qtype, support)
                return payload, "heuristic_fallback", round(time.time() - started, 2)
        payload = self._heuristic_grader().grade(subject, question, answer, passages[:3], warning, max_marks, scheme if scheme_provided else None, qtype, support)
        return payload, "heuristic", round(time.time() - started, 2)

    @staticmethod
    def _scheme_from_reference(reference: str, max_marks: float) -> list[dict]:
        sentences = split_sentences(reference, min_words=2) or [reference.strip()]
        sentences = sentences[: max(1, min(8, round(max_marks)))]
        each = max_marks / len(sentences)
        return [{"point": s, "marks": each} for s in sentences]

    def _grade_one(self, student_answer, question, subject, chapter, ocr_confidence, model=None, max_marks: float = 5, question_type=None,
                   reference_answer=None, marking_scheme=None, use_rag: bool = True, question_number: Optional[int] = None) -> AnswerEvaluation:
        if max_marks <= 0 or max_marks > 20 or abs(max_marks * 2 - round(max_marks * 2)) > 1e-6:
            raise ValueError("max_marks must be between 0.5 and 20 in steps of 0.5.")
        explicit = (model or "auto").lower() != "auto"
        choice = self._choose(model)
        qtype = question_type or classify_question(question, subject)
        warning = ocr_confidence is not None and ocr_confidence < LOW_OCR_CONFIDENCE
        math_check = assess_math_answer(question, student_answer, max_marks, ocr_warning=warning) if subject == "maths" else None
        retrieved_chapter = ""
        chapter_mismatch = False
        excluded_irrelevant = False
        if use_rag:
            try:
                passages = self.syllabus_retriever.retrieve(
                    subject, chapter, question,
                    top_k=5 if subject == "evs" else (3 if max_marks <= 2 else 4 if max_marks <= 3 else 5),
                )
            except NoEvidenceError:
                if math_check is None:
                    raise
                passages = []
                excluded_irrelevant = True
                chapter_mismatch = bool(chapter.strip())
                retrieved_chapter = "(no matching chapter found)"
            if passages:
                retrieved_chapter = passages[0].chapter
                chapter_mismatch = bool(chapter.strip() and retrieved_chapter and not _chapters_match(chapter, retrieved_chapter))
                is_math_calc = subject == "maths" and (math_check is not None or "=" in student_answer)
                relevant = [] if (chapter_mismatch and is_math_calc) else [
                    p for p in passages if _passage_relevant(question, p, chapter_mismatch, subject=subject, requested_chapter=chapter)
                ]
                if not relevant:
                    excluded_irrelevant = True
                    passages, strength = [], 0.0
                else:
                    passages = relevant
                    strength = self.syllabus_retriever.evidence_strength(passages)
            else:
                strength = 0.0
        else:  # ablation: grade without any retrieved syllabus context (LLMs only)
            if choice == "rule_based":
                raise ValueError("The rule-based grader needs retrieved evidence and cannot run without RAG.")
            passages, strength = [], 1.0
        # broad questions: verify a student's points against the whole identified chapter (CHAPTER_SUPPORT=0 disables, for ablation)
        support = self.syllabus_retriever.chapter_passages(subject, passages[0].chapter) if passages and os.getenv("CHAPTER_SUPPORT", "1") == "1" else []
        references = [_reference(passage) for passage in passages]
        topic = (
            "(unrelated chapter retrieved)"
            if excluded_irrelevant and chapter_mismatch
            else "(no relevant evidence)"
            if excluded_irrelevant
            else passages[0].topic if passages else "(no retrieval)"
        )

        scheme_provided = bool(marking_scheme) or bool(reference_answer)
        if marking_scheme:
            scheme = [{"point": str(p["point"]), "marks": float(p["marks"])} for p in marking_scheme]
            reference = reference_answer or " ".join(p["point"] for p in scheme)
        elif reference_answer:
            scheme, reference = self._scheme_from_reference(reference_answer, max_marks), reference_answer
        elif math_check is not None and math_check.scheme:
            scheme, reference = math_check.scheme, math_check.reference
        elif not use_rag or not passages:
            scheme, reference = decimal_question_scheme(question, max_marks) if subject == "maths" else ([], "")
        else:
            built = build_marking_scheme(question, passages, max_marks, self._heuristic_grader(), self.syllabus_retriever.encoder)
            scheme, reference = built["points"], built["reference_answer"]
            if subject == "maths" and math_check is None and scheme:
                q_terms = {t for t in content_terms(question) if not t.isdigit()}
                # Do not force narrative story sentences (e.g. "He draws horizontal lines...") onto numerical maths questions.
                if not any(len(q_terms & set(content_terms(p["point"]))) >= 2 for p in scheme):
                    scheme, reference = [], ""

        common = dict(
            question=question, question_number=question_number, student_answer=student_answer, question_type=qtype, maximum_marks=max_marks,
            reference_answer=reference, marking_scheme=[SchemePoint(**p) for p in scheme],
            evidence_confidence=round(strength, 3), low_evidence=strength < LOW_EVIDENCE or chapter_mismatch or excluded_irrelevant,
            ocr_confidence_warning=warning, ocr_confidence=ocr_confidence,
        )
        if not student_answer.strip():
            return AnswerEvaluation(
                marks_obtained=0, conceptual_understanding="Not demonstrated", topic=topic,
                justification="No answer text was available, so no marks could be awarded.",
                correct_points=[], missing_points=["No readable answer was recognized."], incorrect_points=[],
                teacher_feedback=(
                    "No readable answer was available to assess. Review the OCR text before treating this as an incorrect response."
                    if warning else "No answer was provided."
                ),
                suggestions=["Write a response that addresses the question."], syllabus_references=references, grader="none", **common,
            )

        payload, grader, seconds = self._grade_payload(
            choice, subject, chapter, question, student_answer, passages, warning, max_marks, qtype, reference, scheme, scheme_provided, explicit, support,
            math_summary=math_check.summary_for_llm if math_check else None,
        )
        if grader not in {"heuristic", "heuristic_fallback"} and subject != "maths" and not payload.get("point_validated"):
            payload = reconcile_scheme_payload(payload, scheme, max_marks)
        reference_ids = [i for i in payload.get("reference_ids", []) if 1 <= i <= len(passages)]
        selected = [references[i - 1] for i in dict.fromkeys(reference_ids)] or references[:1]
        marks = payload["marks_obtained"]
        incorrect = list(payload["incorrect_points"])
        justification = payload.get("justification") or ""

        if grader not in {"heuristic", "heuristic_fallback"}:
            # Consistency rules applied identically to every LLM so Microsoft and Meta follow the same grading criteria.
            if subject == "maths":
                if math_check is not None and not scheme_provided:
                    if math_check.marks >= max_marks and marks < max_marks:
                        ai_note = f" (AI suggested {marks:g}/{max_marks:g}; adjusted by deterministic mathematical verification.)"
                        marks = math_check.marks
                        payload["correct_points"] = list(dict.fromkeys(math_check.correct_points))
                        payload["missing_points"] = []
                        payload["suggestions"] = []
                        incorrect = []
                        payload["teacher_feedback"] = math_check.teacher_feedback
                        justification = math_check.justification + ai_note
                    elif 0 < math_check.marks < max_marks and (marks == 0 or marks > math_check.marks):
                        ai_note = f" (AI suggested {marks:g}/{max_marks:g}; reconciled with deterministic mathematical verification.)"
                        marks = math_check.marks
                        payload["correct_points"] = list(math_check.correct_points)
                        payload["missing_points"] = list(math_check.missing_points)
                        incorrect = list(math_check.incorrect_points)
                        payload["suggestions"] = [f"Verify step: {m}" for m in math_check.missing_points]
                        payload["teacher_feedback"] = math_check.teacher_feedback
                        justification = math_check.justification + ai_note
                    elif math_check.marks == 0 and marks > 0:
                        ai_note = f" (AI suggested {marks:g}/{max_marks:g}; adjusted to 0/{max_marks:g} by deterministic mathematical verification.)"
                        marks = 0.0
                        payload["correct_points"] = list(math_check.correct_points)
                        payload["missing_points"] = list(math_check.missing_points)
                        incorrect = list(dict.fromkeys(math_check.incorrect_points))
                        payload["suggestions"] = [f"Correct the calculation: {err}" for err in incorrect[:2]]
                        payload["teacher_feedback"] = math_check.teacher_feedback
                        justification = math_check.justification + ai_note
                    else:
                        wrong = [c for c in check_arithmetic(student_answer) if not c.correct]
                        for check in wrong[:3]:
                            err = f"Arithmetic error: {check.expression} = {check.actual:g}, not {check.claimed:g}"
                            if err not in incorrect:
                                incorrect.append(err)
                else:
                    wrong = [c for c in check_arithmetic(student_answer) if not c.correct]
                    for check in wrong[:3]:
                        incorrect.append(f"Arithmetic error: {check.expression} = {check.actual:g}, not {check.claimed:g}")
                    if wrong:
                        marks = max(0.0, marks - max(0.5, round_half(max_marks / 5)))
                        justification += " (Deducted for an arithmetic error found by the automatic calculator.)"
            if marks >= max_marks and payload["missing_points"]:
                marks = max_marks - 0.5
                justification += " (Capped below full marks because the model itself listed missing points.)"
        overlap = set(payload["correct_points"]) & set(payload["missing_points"])
        if overlap:
            if marks > 0:
                payload["missing_points"] = [x for x in payload["missing_points"] if x not in overlap]
            else:
                payload["correct_points"] = [x for x in payload["correct_points"] if x not in overlap]
            payload["suggestions"] = [s for s in payload["suggestions"] if not any(item in s for item in overlap)]
        if payload.get("point_fallback"):
            justification += " Structured point grading failed; legacy score is provisional. Teacher review recommended."
            common["low_evidence"] = True
            if overlap:
                payload["teacher_feedback"] = "Conflicting concept classifications removed. Teacher review recommended."
        if subject == "maths" and warning:
            common["low_evidence"] = True
        if "Teacher review recommended" in justification or "require teacher review" in justification:
            common["low_evidence"] = True
        if use_rag and chapter_mismatch and excluded_irrelevant:
            justification += f" Chapter mismatch warning: requested chapter differs from retrieved chapter ({retrieved_chapter}); unrelated syllabus evidence was excluded from grading."
            common["low_evidence"] = True
        elif use_rag and chapter_mismatch:
            justification += f" Chapter mismatch warning: requested chapter differs from retrieved chapter ({retrieved_chapter}); verify the chapter."
            common["low_evidence"] = True
        elif use_rag and excluded_irrelevant:
            justification += f" No relevant syllabus evidence: retrieved chapter ({retrieved_chapter}) did not match the question and was excluded."
            common["low_evidence"] = True
        if use_rag and not scheme and strength < 0.5:
            justification += " No reliable automatic marking scheme; teacher review recommended."
            common["low_evidence"] = True
        if strength < LOW_EVIDENCE and not excluded_irrelevant:
            justification += " Weak syllabus evidence: a teacher should check this mark."
        if warning and "ocr" not in justification.lower():
            justification += " Low OCR confidence: verify recognized text before finalizing marks."
        try:
            return AnswerEvaluation(
                marks_obtained=min(max_marks, max(0.0, round_half(marks))), conceptual_understanding=payload["conceptual_understanding"],
                topic=selected[0].topic if selected else topic, justification=(justification.strip() + f" Final awarded mark: {min(max_marks, max(0.0, round_half(marks))):g}/{max_marks:g}."), correct_points=payload["correct_points"],
                missing_points=payload["missing_points"], incorrect_points=incorrect, teacher_feedback=payload["teacher_feedback"],
                suggestions=payload["suggestions"], syllabus_references=selected, grader=grader, inference_seconds=seconds, **common,
            )
        except ValidationError as error:
            raise EvaluationOutputError("The grader returned invalid structured grading data.") from error

    # ------------------------------------------------------------------ public API
    def evaluate(self, student_answer: str, question: str, subject: str, chapter: str = "", ocr_confidence: Optional[float] = None,
                 model: Optional[str] = None, max_marks: float = 5, question_type: Optional[str] = None,
                 reference_answer: Optional[str] = None, marking_scheme: Optional[list] = None, use_rag: bool = True) -> EvaluationReport:
        subject_key = validate_subject(subject)
        if not question.strip():
            raise ValueError("A question is required for answer evaluation.")
        answer = self._grade_one(student_answer, question, subject_key, chapter, ocr_confidence, model, max_marks, question_type,
                                 reference_answer, marking_scheme, use_rag)
        return _aggregate_report(subject_key, chapter, [answer], self._source_for([answer]))

    def evaluate_many(self, answers: list[dict], subject: str, chapter: str = "", ocr_confidence: Optional[float] = None,
                      model: Optional[str] = None) -> EvaluationReport:
        subject_key = validate_subject(subject)
        if not answers:
            raise ValueError("No question-and-answer pairs were found in the submission.")
        batch_ctx = self.manager.batch() if hasattr(self.manager, "batch") else nullcontext()
        with batch_ctx:
            graded = [
                self._grade_one(
                    item["student_answer"], item["question"], subject_key, chapter, ocr_confidence, model,
                    item.get("max_marks") or 5, item.get("question_type"), item.get("reference_answer"), item.get("marking_scheme"),
                    question_number=item.get("question_number"),
                )
                for item in answers
            ]
        return _aggregate_report(subject_key, chapter, graded, self._source_for(graded))

    def _source_for(self, answers: list[AnswerEvaluation]) -> str:
        graders = {a.grader for a in answers if a.grader != "none"}
        if not graders or graders <= {"heuristic"}:
            return "heuristic"
        if graders <= {"heuristic", "heuristic_fallback"}:
            return "heuristic (LLM fallback)"
        llm = next(iter(graders - {"heuristic", "heuristic_fallback"}))
        base = "llm" if llm == "llm" else self._source_label(llm)
        return base + (" (partly rule-based fallback)" if graders & {"heuristic", "heuristic_fallback"} else "")
