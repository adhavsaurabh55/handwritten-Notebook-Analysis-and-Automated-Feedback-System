"""Syllabus-grounded answer evaluation: RAG -> marking scheme -> (Microsoft | Meta | rule-based) grader -> validated result.

Both LLM families receive IDENTICAL inputs: the same retrieved passages, expected answer, marking scheme, rubric and
output schema. Only the model that reasons about the answer differs.

GRADER_BACKEND:  auto (default) | llm | heuristic
  auto       use an available fine-tuned LLM family, else the offline rubric grader (also the fallback if an LLM fails)
  llm        LLM only; failures are reported instead of falling back
  heuristic  never use an LLM
`model` per request: auto | microsoft | meta | rule_based. An explicit choice is never silently replaced.
"""
import logging
import os
import time
from typing import Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.arithmetic import check_arithmetic
from src.embeddings import Encoder
from src.grader_prompt import build_messages, extract_json_object, load_prompt_template, normalize_payload, reconcile_scheme_payload
from src.heuristic_grader import HeuristicGrader
from src.llm_grader import ModelManager, ModelUnavailableError
from src.marking_scheme import build_marking_scheme, classify_question
from src.model_registry import FAMILIES, resolve
from src.syllabus import SyllabusPassage, SyllabusRetriever, validate_subject
from src.textutils import round_half, split_sentences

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
        else "\n".join(f"Question {i + 1} ({a.marks_obtained:g}/{a.maximum_marks:g}): {a.teacher_feedback}" for i, a in enumerate(answers)),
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

    def _llm_payload(self, choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme) -> dict:
        template = None
        if choice in FAMILIES:
            spec = resolve(choice)
            template = load_prompt_template(spec.adapter_dir)
        messages = build_messages(subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme, template)
        budget = int(min(800, 300 + 60 * max_marks))
        text = self._generate(choice, messages, budget)
        try:
            return parse_evaluation(text, max_marks)
        except EvaluationOutputError:
            retry = messages + [
                {"role": "assistant", "content": text[:1500]},
                {"role": "user", "content": f"That was not valid. Reply with ONLY the JSON object; marks_obtained must be between 0 and {max_marks:g} in steps of 0.5."},
            ]
            return parse_evaluation(self._generate(choice, retry, budget), max_marks)

    def _grade_payload(self, choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme, scheme_provided, explicit, support=None):
        """Returns (payload, grader_label, seconds)."""
        started = time.time()
        if choice != "rule_based":
            try:
                payload = self._llm_payload(choice, subject, chapter, question, answer, passages, warning, max_marks, qtype, reference, scheme)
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

    def _grade_one(self, student_answer, question, subject, chapter, ocr_confidence, model=None, max_marks=5, question_type=None,
                   reference_answer=None, marking_scheme=None, use_rag: bool = True) -> AnswerEvaluation:
        if max_marks <= 0 or max_marks > 20 or abs(max_marks * 2 - round(max_marks * 2)) > 1e-6:
            raise ValueError("max_marks must be between 0.5 and 20 in steps of 0.5.")
        explicit = (model or "auto").lower() != "auto"
        choice = self._choose(model)
        if use_rag:
            passages = self.syllabus_retriever.retrieve(subject, chapter, question, top_k=3 if max_marks <= 2 else 4 if max_marks <= 3 else 5)
            strength = self.syllabus_retriever.evidence_strength(passages)
        else:  # ablation: grade without any retrieved syllabus context (LLMs only)
            if choice == "rule_based":
                raise ValueError("The rule-based grader needs retrieved evidence and cannot run without RAG.")
            passages, strength = [], 1.0
        # broad questions: verify a student's points against the whole identified chapter (CHAPTER_SUPPORT=0 disables, for ablation)
        support = self.syllabus_retriever.chapter_passages(subject, passages[0].chapter) if passages and os.getenv("CHAPTER_SUPPORT", "1") == "1" else []
        warning = ocr_confidence is not None and ocr_confidence < LOW_OCR_CONFIDENCE
        references = [_reference(passage) for passage in passages]
        topic = passages[0].topic if passages else "(no retrieval)"
        qtype = question_type or classify_question(question, subject)

        scheme_provided = bool(marking_scheme) or bool(reference_answer)
        if marking_scheme:
            scheme = [{"point": str(p["point"]), "marks": float(p["marks"])} for p in marking_scheme]
            reference = reference_answer or " ".join(p["point"] for p in scheme)
        elif reference_answer:
            scheme, reference = self._scheme_from_reference(reference_answer, max_marks), reference_answer
        elif not use_rag:
            scheme, reference = [], ""
        else:
            built = build_marking_scheme(question, passages, max_marks, self._heuristic_grader(), self.syllabus_retriever.encoder)
            scheme, reference = built["points"], built["reference_answer"]

        common = dict(
            question=question, student_answer=student_answer, question_type=qtype, maximum_marks=max_marks,
            reference_answer=reference, marking_scheme=[SchemePoint(**p) for p in scheme],
            evidence_confidence=round(strength, 3), low_evidence=strength < LOW_EVIDENCE,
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
            choice, subject, chapter, question, student_answer, passages, warning, max_marks, qtype, reference, scheme, scheme_provided, explicit, support
        )
        if grader not in {"heuristic", "heuristic_fallback"} and subject != "maths":
            payload = reconcile_scheme_payload(payload, scheme, max_marks)
        reference_ids = [i for i in payload.get("reference_ids", []) if 1 <= i <= len(passages)]
        selected = [references[i - 1] for i in dict.fromkeys(reference_ids)] or references[:1]
        marks = payload["marks_obtained"]
        incorrect = list(payload["incorrect_points"])
        justification = payload.get("justification") or ""

        if grader not in {"heuristic", "heuristic_fallback"}:
            # Consistency rules applied identically to every LLM so Microsoft and Meta follow the same grading criteria.
            if subject == "maths":
                wrong = [c for c in check_arithmetic(student_answer) if not c.correct]
                for check in wrong[:3]:
                    incorrect.append(f"Arithmetic error: {check.expression} = {check.actual:g}, not {check.claimed:g}")
                if wrong:
                    marks = max(0.0, marks - max(0.5, round_half(max_marks / 5)))
                    justification += " (Deducted for an arithmetic error found by the automatic calculator.)"
            if marks >= max_marks and payload["missing_points"]:
                marks = max_marks - 0.5
                justification += " (Capped below full marks because the model itself listed missing points.)"
        if "Teacher review recommended" in justification or "require teacher review" in justification:
            common["low_evidence"] = True
        if use_rag and chapter.strip() and passages and chapter.casefold().strip() != passages[0].chapter.casefold().strip():
            justification += f" Requested chapter differs from retrieved chapter ({passages[0].chapter}); verify the chapter."
            common["low_evidence"] = True
        if use_rag and not scheme:
            justification += " No reliable automatic marking scheme; teacher review recommended."
            common["low_evidence"] = True
        if strength < LOW_EVIDENCE:
            justification += " Weak syllabus evidence: a teacher should check this mark."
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
        graded = [
            self._grade_one(
                item["student_answer"], item["question"], subject_key, chapter, ocr_confidence, model,
                item.get("max_marks") or 5, item.get("question_type"), item.get("reference_answer"), item.get("marking_scheme"),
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
