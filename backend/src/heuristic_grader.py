"""Offline rubric grader (no LLM, no GPU, no downloads).

It compares the recognised answer with the retrieved syllabus passages:
  * picks the evidence sentences that matter most for the question ("key ideas"),
  * checks which of them the answer covers (embedding similarity OR content-word recall, so
    paraphrases and different wording are accepted),
  * flags answer sentences the chapter does not support,
  * turns coverage + support into a mark in 0.5 steps and writes teacher-style feedback.

It is a transparent baseline that makes the whole app demonstrable on any laptop. It is NOT calibrated
to a teacher; for maths it can only check relevance and arithmetic consistency, not method.
"""
import os
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

import numpy as np

from src.clauses import IMPERATIVE, is_reference_clause
from src.arithmetic import assess_math_answer, check_arithmetic, expected_result, final_number
from src.embeddings import Encoder
from src.textutils import content_terms, round_half, split_sentences

FACTUAL_START = re.compile(r"^\s*(what|who|whom|where|when|which|name|how many|how much|list|state)\b", re.IGNORECASE)
EXERCISE_START = re.compile(
    r"^\W*(?:\d+[.)]?\s*)?(arrange|fill|write|look at|make a list|note the|tick|match|complete|discuss|think|circle|choose|identify|guess|"
    r"read|underline|draw|colou?r|answer the|let us|new words|apart from|work in|talk to|find out|collect|observe)\b",
    re.IGNORECASE,
)
SEGMENT_COUNTING = os.getenv('COUNT_LIST_ITEMS', '1') == '1'
ENUMERATIVE = re.compile(r"\b(two|three|four|five|2|3|4|5)\s+(?:\w+\s+){0,2}(points?|facts?|sentences?|reasons?|things?|examples?|ideas?)\b", re.IGNORECASE)
LONG_START = re.compile(r"\b(explain|describe|discuss|why|how|write (?:about|a short)|in your own words|compare)\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:i|me|my|mine|we|us|our|ours)\b", re.IGNORECASE)
_NARRATOR_ALIASES = {"child", "boy", "girl", "speaker", "narrator", "poet", "author", "writer"}
_WHO_START = re.compile(r"^\s*(?:who|whom)\b", re.IGNORECASE)


def _edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def _best_ocr_match(term: str, candidates: set[str]) -> str:
    """Deterministically map an OCR-damaged term to a close canonical term when unambiguous."""
    if term in candidates or len(term) < 4:
        return term
    best_term, best_rank = term, (-1, 99, 0.0)
    for cand in sorted(candidates):
        if len(cand) < 4 or cand[0] != term[0]:
            continue
        dist = _edit_distance(term, cand)
        prefix5 = len(term) >= 6 and len(cand) >= 6 and term[:5] == cand[:5]
        if len(term) <= 5:
            if dist > 1:
                continue
        elif not prefix5 and dist > 2 and SequenceMatcher(None, term, cand).ratio() < 0.8:
            continue
        ratio = SequenceMatcher(None, term, cand).ratio()
        rank = (1 if prefix5 else 0, -dist, ratio)
        if rank > best_rank:
            best_term, best_rank = cand, rank
    return best_term


def _align_ocr_terms(terms: set[str], reference_terms: set[str], corrections: Optional[dict[str, str]] = None) -> set[str]:
    aligned = set()
    for term in sorted(terms):
        mapped = _best_ocr_match(term, reference_terms)
        if mapped != term and corrections is not None:
            corrections[term] = mapped
        aligned.add(mapped)
    return aligned


def _clean_for_embedding(text: str) -> str:
    cleaned = re.sub(r'[\s"\'#*&|]+', ' ', text).strip()
    return cleaned or text.strip()


@dataclass
class _Evidence:
    sentence: str
    passage_index: int  # 1-based index into the passages list
    terms: set
    question_similarity: float = 0.0


def _short(text: str, limit: int = 150) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _answer_units(answer: str) -> list[str]:
    """Sentences of the answer; very long unpunctuated OCR lines are cut into ~14-word windows."""
    units: list[str] = []
    for sentence in split_sentences(answer, min_words=1):
        words = sentence.split()
        if len(words) <= 24:
            units.append(sentence)
        else:
            units.extend(" ".join(words[i : i + 14]) for i in range(0, len(words), 14))
    return units or ([answer.strip()] if answer.strip() else [])


_RUNNING_HEAD = re.compile(r"^(?:Let us \w+\s+)?(?:[A-Z][\w’'-]*\s+){0,5}?\d{1,3}\s+(?=[A-Z])")


def _clauses(sentence: str, long_limit: int = 22) -> list[str]:
    """Break very long sentences (poems, run-on lines) into clause groups of roughly 8-20 words."""
    sentence = _RUNNING_HEAD.sub("", sentence.strip())
    if len(sentence.split()) <= long_limit:
        return [sentence]
    groups, current = [], []
    for part in re.split(r"(?<=[,;:])\s+", sentence):
        current.append(part)
        if len(" ".join(current).split()) >= 8:
            groups.append(" ".join(current))
            current = []
    if current:
        if groups and len(" ".join(current).split()) < 4:
            groups[-1] += " " + " ".join(current)
        else:
            groups.append(" ".join(current))
    return groups


def _label(marks: float) -> str:
    if marks >= 4:
        return "Strong"
    if marks >= 3:
        return "Good"
    if marks >= 2:
        return "Developing"
    if marks >= 1:
        return "Limited"
    return "Not demonstrated"


class HeuristicGrader:
    def __init__(self, encoder: Encoder):
        self.encoder = encoder

    def grade(self, subject: str, question: str, answer: str, passages: list, ocr_warning: bool = False,
              max_marks: float = 5, scheme: list = None, question_type: str = None, support_passages: list = None) -> dict:
        if subject == "maths" and not scheme:
            math_result = assess_math_answer(question, answer, max_marks, ocr_warning=ocr_warning)
            if math_result is not None:
                feedback = math_result.teacher_feedback + " (Automatic maths marking checks operations, units, and arithmetic; a teacher should confirm the method.)"
                if ocr_warning:
                    feedback += " The handwriting recognition was uncertain, so please verify the recognised text."
                return {
                    "marks_obtained": math_result.marks,
                    "conceptual_understanding": _label(math_result.marks * 5 / max_marks),
                    "justification": math_result.justification,
                    "correct_points": math_result.correct_points,
                    "missing_points": math_result.missing_points,
                    "incorrect_points": [] if ocr_warning and math_result.marks == 0 else math_result.incorrect_points,
                    "teacher_feedback": feedback,
                    "suggestions": math_result.missing_points or ["Verify steps and units."],
                    "reference_ids": [1] if passages else [],
                }
        if not passages and not scheme:
            return {
                "marks_obtained": 0.0,
                "conceptual_understanding": "Not demonstrated",
                "justification": "No relevant syllabus evidence was found for this question; teacher review recommended.",
                "correct_points": [],
                "missing_points": ["No relevant syllabus evidence was available to assess this answer."],
                "incorrect_points": [],
                "teacher_feedback": "No relevant syllabus evidence matched this question. A teacher should review this answer.",
                "suggestions": ["Verify the selected chapter and syllabus PDFs."],
                "reference_ids": [],
            }
        if scheme:
            return self._grade_with_scheme(subject, question, answer, passages, ocr_warning, max_marks, scheme)
        enumerative = question_type in {"medium", "long"} or bool(ENUMERATIVE.search(question or ""))
        if enumerative and max_marks >= 2 and expected_result(question or "") is None and _answer_units(answer):
            return self._grade_by_counting(subject, question, answer, support_passages or passages, ocr_warning, max_marks)
        units = _answer_units(answer)
        evidence = self._evidence_sentences(passages)
        if not units or not evidence:
            raise ValueError("Not enough text to grade.")

        all_terms = set().union(*(item.terms for item in evidence))
        question_terms = set(content_terms(question))
        ocr_corrections: dict[str, str] = {}
        answer_terms = _align_ocr_terms(set(content_terms(answer)), all_terms | question_terms, ocr_corrections)
        unit_vectors = self.encoder.encode([_clean_for_embedding(u) for u in units])
        evidence_vectors = self.encoder.encode([item.sentence for item in evidence])
        question_vector = self.encoder.encode([question or passages[0].topic])[0]
        for item, similarity in zip(evidence, evidence_vectors @ question_vector):
            item.question_similarity = float(similarity)

        factual = (
            bool(FACTUAL_START.match(question or ""))
            or (max_marks <= 2 and question_type in {"very_short", "short"})
        ) and not LONG_START.search(question or "")
        key_count = 6 if factual else 4
        # Prefer sentences related to the question; ties favour higher-ranked passages.
        ranked = sorted(
            range(len(evidence)),
            key=lambda i: evidence[i].question_similarity - 0.02 * (evidence[i].passage_index - 1),
            reverse=True,
        )
        key_indices = [i for i in ranked if evidence[i].question_similarity > 0.04][:key_count] or ranked[:1]

        threshold = self.encoder.paraphrase_threshold
        similarity_matrix = evidence_vectors @ unit_vectors.T  # evidence x answer-units
        answer_novel = answer_terms - question_terms  # what the student adds beyond restating the question

        def _clause_terms(index: int) -> set:
            terms = set(evidence[index].terms)
            if _WHO_START.match(question or "") and _FIRST_PERSON.search(evidence[index].sentence):
                terms |= _NARRATOR_ALIASES & answer_novel
            return terms

        def coverage_of(index: int) -> float:
            """How well the answer covers one key evidence sentence (0..1)."""
            embed_part = min(float(similarity_matrix[index].max()) / (1.4 * threshold), 1.0)
            novel = _clause_terms(index) - question_terms
            if not novel:
                return embed_part
            novel_part = min(len(novel & answer_terms) / len(novel) / 0.4, 1.0)
            return 0.4 * embed_part + 0.6 * novel_part

        weights = np.array([max(evidence[i].question_similarity, 0.05) ** 2 for i in key_indices])
        covers = np.array([coverage_of(i) for i in key_indices])
        key_terms = set().union(*(_clause_terms(i) for i in key_indices))
        hit_key = len(answer_novel & key_terms) / len(answer_novel) if answer_novel else 0.0

        narrator_terms = set()
        if factual:
            # A "what / who / where" question has one answer-bearing clause, which may share no words with the
            # question itself ("possible places" vs "pockets, chair, window"): search ALL evidence clauses and
            # keep the one that best matches what the student actually wrote.
            def precision(index: int) -> float:
                return len(answer_novel & _clause_terms(index)) / len(answer_novel) if answer_novel else 0.0

            candidates = list(range(len(evidence)))
            scored = [(coverage_of(i) * (0.5 + 0.5 * precision(i)), i) for i in candidates]
            best_score, best_index = max(scored)
            best_precision = precision(best_index)
            hit_key = best_precision
            key_indices = [best_index] + [i for i in key_indices if i != best_index]
            coverage = best_score
            matched_terms = len(answer_novel & _clause_terms(best_index))
            if (best_score >= 0.7 and best_precision >= 0.5) or (best_precision >= 0.8 and matched_terms >= 1):
                covered_idx, missing_idx = [best_index], []
                coverage = max(coverage, 0.9)
                if _WHO_START.match(question or "") and _FIRST_PERSON.search(evidence[best_index].sentence):
                    narrator_terms = _NARRATOR_ALIASES & answer_novel
            else:
                covered_idx, missing_idx = [], [key_indices[0]] if best_precision < 0.3 else []
        else:
            coverage = float((weights * covers).sum() / weights.sum())
            covered_idx = [i for i, c in zip(key_indices, covers) if c >= 0.7]
            missing_idx = [i for i, c in zip(key_indices, covers) if c < 0.45]

        # Support: how many answer sentences are backed by *any* retrieved passage.
        support_terms = all_terms | narrator_terms
        supported, unsupported = 0, []
        for unit, vector in zip(units, unit_vectors):
            unit_terms = _align_ocr_terms(set(content_terms(unit)), support_terms | question_terms) - question_terms
            best = float((evidence_vectors @ vector).max())
            precision = len(unit_terms & support_terms) / len(unit_terms) if unit_terms else 1.0
            if len(unit_terms) < 2 or precision >= 0.6 or best >= 1.2 * threshold:
                supported += 1
            elif subject == "maths" and re.search(r"\d", unit):
                supported += 1
            else:
                unsupported.append(unit)
        support = supported / len(units)

        expected = expected_result(question) if subject == "maths" else None
        checks = check_arithmetic(answer) if subject == "maths" else []
        wrong = [check for check in checks if not check.correct]
        arithmetic_note = None
        if expected is not None:
            final = final_number(answer)
            correct_final = final is not None and abs(final - expected) <= 1e-6 * max(1.0, abs(expected))
            raw = 1.0 if correct_final else 0.3
            arithmetic_note = (correct_final, expected, final)
            unsupported = []
        elif subject == "maths":
            arithmetic = (len(checks) - len(wrong)) / len(checks) if checks else 0.6
            has_working = 1.0 if checks or re.search(r"\d", answer) else 0.0
            raw = 0.5 * coverage + 0.2 * has_working + 0.3 * arithmetic
        else:
            raw = 0.7 * coverage + 0.3 * support

        word_count = len(answer.split())
        if expected is None and answer_novel and hit_key == 0:
            raw = min(raw, 0.25)  # nothing the student added appears in the key evidence
        if expected is None:
            if (coverage < 0.15 and support < 0.5) or (not covered_idx and support == 0.0):
                raw = 0.0  # unrelated or wholly unsupported by the chapter evidence
            elif word_count < 4:
                raw = min(raw, 0.3)
        marks = float(np.clip(round_half(max_marks * raw), 0, max_marks))
        penalty = max(0.5, round_half(max_marks / 5))
        if wrong and expected is None:
            marks = max(0.0, marks - penalty)
        if marks >= 3.5 and not covered_idx and expected is None:  # keep the listed points consistent with the mark
            covered_idx = [key_indices[0]]
            missing_idx = [i for i in missing_idx if i != key_indices[0]]

        return self._payload(
            marks, covered_idx, missing_idx, unsupported, wrong, evidence, ocr_warning, subject,
            brief=word_count < 8 and expected is None, arithmetic_note=arithmetic_note, max_marks=max_marks,
            ocr_corrections=ocr_corrections,
        )

    # ------------------------------------------------------------------
    def _evidence_sentences(self, passages: list) -> list[_Evidence]:
        evidence: list[_Evidence] = []
        seen = set()
        for passage_index, passage in enumerate(passages, start=1):
            for raw_sentence in split_sentences(passage.text, min_words=5):
                # Strip leading numbered/title headers glued onto a full sentence (e.g. "1. Super Senses You dropped..." or "Super Senses You dropped...").
                cleaned_raw = re.sub(r"^\s*\d+\.\s+(?:[A-Z][\w'’\-]*\s+){1,4}(?=[A-Z][a-z]+)", "", raw_sentence)
                cleaned_raw = re.sub(r"^(?:[A-Z][\w'’\-]*\s+){1,3}(?=(?:You|When|If|Some|Many|In|As|An|The|Most|All|Animals|Humans|Dogs|Ants|Birds)\b)", "", cleaned_raw)
                for sentence in _clauses(cleaned_raw):
                    key = sentence.lower()[:80]
                    if (
                        key in seen
                        or sentence.rstrip().endswith("?")
                        or re.match(r"^\s*\d+[.)]\s", sentence)
                        or EXERCISE_START.match(sentence)
                        or IMPERATIVE.match(sentence.strip())
                        or re.search(r"•|\x07|\b(?:note to (?:the )?teacher|let us (?:do|think|speak|write|play))\b", sentence, re.I)
                        or "..." in sentence
                    ):
                        continue  # skip exercise prompts, instructions and duplicates (chunk overlap)
                    seen.add(key)
                    terms = set(content_terms(sentence))
                    if len(terms) >= 3:
                        evidence.append(_Evidence(sentence, passage_index, terms))
        return evidence

    def _payload(self, marks, covered_idx, missing_idx, unsupported, wrong, evidence, ocr_warning, subject, brief=False, arithmetic_note=None, max_marks=5, ocr_corrections=None) -> dict:
        correct_points = [f"Covers the idea: “{_short(evidence[i].sentence)}”" for i in covered_idx[:3]]
        missing_points = [f"Does not mention: “{_short(evidence[i].sentence)}”" for i in missing_idx[:3]]
        incorrect_points = [f"Not supported by the chapter text: “{_short(u, 110)}”" for u in unsupported[:3]]
        for check in wrong[:3]:
            incorrect_points.append(f"Arithmetic error: {check.expression} = {check.actual:g}, not {check.claimed:g}")

        if arithmetic_note is not None:
            is_correct, expected, final = arithmetic_note
            correct_points, missing_points = [], []
            if is_correct:
                correct_points = [f"Final answer {expected:g} is correct."]
            else:
                shown = "no final number" if final is None else f"{final:g}"
                incorrect_points.append(f"Expected {expected:g} but the answer ends with {shown}.")
            feedback = "Correct final answer." if is_correct else "The final answer is not correct; re-check the calculation."
        elif marks == 0:
            feedback = "The answer does not address the question using ideas from the chapter."
        elif marks >= 0.8 * max_marks and not missing_idx and not incorrect_points:
            feedback = "Well done: the answer covers the key ideas from the chapter and stays relevant to the question."
        elif brief and not incorrect_points:
            feedback = "The answer is relevant but very brief. Explain it in a full sentence using details from the chapter."
        else:
            parts = []
            if covered_idx:
                parts.append(f"The answer covers {len(covered_idx)} key idea(s) from the chapter.")
            if missing_idx:
                parts.append("Some important points are missing.")
            if incorrect_points:
                parts.append("Check the statements flagged as unsupported or incorrect.")
            feedback = " ".join(parts) or "The answer is partly relevant; add more detail from the chapter."
        if subject == "maths":
            feedback += " (Automatic maths marking checks relevance and arithmetic only; a teacher should confirm the method.)"
        if ocr_warning:
            incorrect_points = [p for p in incorrect_points if p.startswith("Arithmetic error:") or p.startswith("Expected ")]
            feedback += " The handwriting recognition was uncertain, so please verify the recognised text."

        suggestions = [f"Add: {_short(evidence[i].sentence, 120)}" for i in missing_idx[:2]]
        if not suggestions:
            suggestions = ["Support your answer with one more detail or example from the chapter."]
        if wrong:
            suggestions.append("Re-check each calculation step before writing the final answer.")

        referenced = sorted({evidence[i].passage_index for i in covered_idx + missing_idx}) or [1]
        ocr_note = ""
        if ocr_corrections:
            pairs = ", ".join(f"{src}->{dst}" for src, dst in sorted(ocr_corrections.items()))
            ocr_note = f" OCR term normalization applied ({pairs}); verify against original handwriting."
        return {
            "marks_obtained": marks,
            "conceptual_understanding": _label(marks * 5 / max_marks),
            "justification": f"Awarded {marks:g} of {max_marks:g}: {len(covered_idx)} key idea(s) matched, "
                             f"{len(missing_idx)} missing, {len(incorrect_points)} flagged.{ocr_note}",
            "correct_points": correct_points,
            "missing_points": missing_points,
            "incorrect_points": incorrect_points,
            "teacher_feedback": feedback,
            "suggestions": suggestions,
            "reference_ids": referenced,
        }


    def _grade_with_scheme(self, subject, question, answer, passages, ocr_warning, max_marks, scheme) -> dict:
        """Mark against an explicit scheme: each point earns its marks when the answer covers it (half marks if partly)."""
        units = _answer_units(answer)
        if not units:
            raise ValueError("Not enough text to grade.")
        answer_terms = set(content_terms(answer))
        question_terms = set(content_terms(question))
        unit_vectors = self.encoder.encode(units)
        threshold = self.encoder.paraphrase_threshold
        point_terms = [set(content_terms(item["point"])) for item in scheme]
        point_vectors = self.encoder.encode([item["point"] for item in scheme])
        similarity = point_vectors @ unit_vectors.T

        earned, covered, partial, missing = 0.0, [], [], []
        for i, item in enumerate(scheme):
            novel = point_terms[i] - question_terms or point_terms[i]
            recall = len(novel & answer_terms) / len(novel) if novel else 0.0
            embed = min(float(similarity[i].max()) / (1.4 * threshold), 1.0)
            cover = 0.4 * embed + 0.6 * min(recall / 0.5, 1.0)
            if cover >= 0.7:
                earned += item["marks"]
                covered.append(i)
            elif cover >= 0.45:
                earned += item["marks"] / 2
                partial.append(i)
            else:
                missing.append(i)

        scheme_terms = set().union(*point_terms)
        passage_terms = set().union(*(set(content_terms(p.text)) for p in passages)) if passages else set()
        unsupported = []
        for unit in units:
            terms = set(content_terms(unit)) - question_terms
            if len(terms) >= 3 and not (terms & scheme_terms) and len(terms & passage_terms) / len(terms) < 0.4:
                unsupported.append(unit)
        checks = check_arithmetic(answer) if subject == "maths" else []
        wrong = [c for c in checks if not c.correct]

        marks = earned
        if unsupported:  # irrelevant additions cost a little, never more than they could have earned
            marks -= min(0.5 * len(unsupported), 0.2 * max_marks)
        if wrong:
            marks -= max(0.5, round_half(max_marks / 5))
        marks = float(np.clip(round_half(marks), 0, max_marks))
        if missing or partial:
            marks = min(marks, max_marks - 0.5)  # never full marks for an incomplete answer
        marks = max(marks, 0.0)

        total = len(scheme)
        correct_points = [f"Covers: “{_short(scheme[i]['point'])}” (+{scheme[i]['marks']:g})" for i in covered]
        correct_points += [f"Partly covers: “{_short(scheme[i]['point'])}” (+{scheme[i]['marks'] / 2:g})" for i in partial]
        missing_points = [f"Missing: “{_short(scheme[i]['point'])}” ({scheme[i]['marks']:g} mark(s))" for i in missing]
        incorrect = [f"Not supported by the chapter text: “{_short(u, 110)}”" for u in unsupported[:3]]
        incorrect += [f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}" for c in wrong[:3]]
        if marks == 0:
            feedback = "The answer does not contain the ideas the question asks for."
        elif not missing and not partial and not incorrect:
            feedback = "Well done: the answer contains every point of the marking scheme."
        else:
            feedback = f"The answer earns marks for {len(covered)} of {total} points"
            feedback += f" and partial credit for {len(partial)}." if partial else "."
            if missing:
                feedback += " Important points are missing."
            if incorrect:
                feedback += " Check the flagged statements."
        if ocr_warning:
            feedback += " Handwriting recognition was uncertain, so please verify the recognised text."
        return {
            "marks_obtained": marks,
            "conceptual_understanding": _label(marks * 5 / max_marks),
            "justification": f"{len(covered)} full-credit, {len(partial)} half-credit and {len(missing)} missing point(s) out of {total}; "
                             f"{len(unsupported)} unsupported statement(s); {len(wrong)} arithmetic error(s). Total {marks:g}/{max_marks:g}.",
            "correct_points": correct_points,
            "missing_points": missing_points,
            "incorrect_points": incorrect,
            "teacher_feedback": feedback,
            "suggestions": [f"Add: {_short(scheme[i]['point'], 120)}" for i in (missing + partial)[:3]] or ["Add one more supporting detail."],
            "reference_ids": [1],
        }


    def _grade_by_counting(self, subject, question, answer, passages, ocr_warning, max_marks) -> dict:
        """Open-ended 'state/describe/explain' questions have no single reference: each DISTINCT, syllabus-supported point
        earns its share of the marks (full when its wording is nearly all found in the retrieved chapter text, half when
        only partly), unrelated sentences cost 0.5, and full marks need every expected point."""
        units = _answer_units(answer)
        evidence = self._evidence_sentences(passages)
        if not evidence:
            raise ValueError("Not enough evidence to grade.")
        question_terms = set(content_terms(question))
        evidence_terms = set().union(*(item.terms for item in evidence))
        threshold = self.encoder.paraphrase_threshold
        unit_vectors = self.encoder.encode([_clean_for_embedding(u) for u in units])
        evidence_vectors = self.encoder.encode([item.sentence for item in evidence])
        expected_points = max(1, min(8, round(max_marks)))
        each = max_marks / expected_points

        ocr_corrections: dict[str, str] = {}
        valid, partial, unsupported, seen_terms = [], [], [], []
        for unit, vector in zip(units, unit_vectors):
            terms = _align_ocr_terms(set(content_terms(unit)), evidence_terms | question_terms, ocr_corrections) - question_terms
            if not terms or (len(terms) < 2 and not (terms & evidence_terms)):
                continue  # filler / restating the question without adding supported content
            if any(len(terms & other) / len(terms | other) >= 0.6 for other in seen_terms):
                continue  # the same point repeated
            precision = len(terms & evidence_terms) / len(terms)
            best = int(np.argmax(evidence_vectors @ vector))
            similarity = float((evidence_vectors @ vector)[best])
            seen_terms.append(terms)
            if precision >= 0.8 or (precision >= 0.65 and similarity >= 1.2 * threshold):
                valid.append((unit, best))
                if SEGMENT_COUNTING:
                    # a sentence listing several supported items ("pockets, under his chair and near the window") earns one
                    # point per item, like a teacher crediting each place named; at most 3 per sentence
                    segments = [seg for seg in re.split(r"[,;]|\band\b", unit) if set(content_terms(seg)) - question_terms]
                    extra = [seg for seg in segments[1:4] if (set(content_terms(seg)) - question_terms) & evidence_terms
                             and not any(set(content_terms(seg)) - question_terms <= other for other in seen_terms[:-1])]
                    if len(segments) >= 3:  # only genuine lists (3+ items), not an ordinary clause with one comma
                        valid.extend((seg.strip(), best) for seg in extra[:2])
            elif precision >= 0.5:
                partial.append((unit, best))
            else:
                unsupported.append(unit)

        earned = each * len(valid) + each / 2 * len(partial)
        marks = earned - 0.5 * len(unsupported)
        marks = float(np.clip(round_half(marks), 0, max_marks))
        if len(valid) < expected_points:
            marks = min(marks, max_marks - 0.5)  # never full marks for an incomplete answer
        marks = max(marks, 0.0)

        hints = []
        used = {i for _, i in valid + partial}
        ranked = sorted((i for i in range(len(evidence)) if i not in used),
                        key=lambda i: float(evidence_vectors[i] @ self.encoder.encode([question])[0]), reverse=True)
        hints = [evidence[i].sentence for i in ranked if is_reference_clause(evidence[i].sentence)][:2]  # never hint with exercises/questions
        needed = max(0, expected_points - len(valid) - (len(partial) + 1) // 2)
        correct = [f"Valid point: “{_short(u, 130)}”" for u, _ in valid] + [f"Partly supported: “{_short(u, 130)}”" for u, _ in partial]
        missing = ([f"{needed} more distinct point(s) from the chapter are needed for full marks."] if needed else []) + \
                  [f"Could add: “{_short(h, 120)}”" for h in hints if needed]
        incorrect = [f"Not supported by the chapter text: “{_short(u, 110)}”" for u in unsupported[:3]]
        if marks == 0:
            feedback = "The answer does not contain points from the chapter that answer the question."
        elif marks >= max_marks:
            feedback = "Well done: the answer gives all the expected points, all supported by the chapter."
        else:
            feedback = f"The answer gives {len(valid)} fully supported point(s)" + (f" and {len(partial)} partly supported" if partial else "") + \
                       f" out of the {expected_points} expected."
            if unsupported:
                feedback += " Some statements are not supported by the chapter."
        if ocr_warning:
            feedback += " Handwriting recognition was uncertain, so please verify the recognised text."
        ocr_note = ""
        if ocr_corrections:
            pairs = ", ".join(f"{src}->{dst}" for src, dst in sorted(ocr_corrections.items()))
            ocr_note = f" OCR term normalization applied ({pairs}); verify against original handwriting."
        return {
            "marks_obtained": marks,
            "conceptual_understanding": _label(marks * 5 / max_marks),
            "justification": f"{len(valid)} distinct supported point(s) x {each:g}, {len(partial)} partly supported x {each / 2:g}, "
                             f"{len(unsupported)} unrelated statement(s) x -0.5. Total {marks:g}/{max_marks:g}.{ocr_note}",
            "correct_points": correct, "missing_points": missing, "incorrect_points": incorrect,
            "teacher_feedback": feedback,
            "suggestions": [f"Add: {_short(h, 120)}" for h in hints] if needed else ["Add one more supporting detail."],
            "reference_ids": sorted({evidence[i].passage_index for _, i in valid + partial}) or [1],
        }
