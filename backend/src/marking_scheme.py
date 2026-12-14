"""Expected answer + marking scheme, derived from the retrieved syllabus passages (never invented).

A scheme is a list of {"point": <sentence from the syllabus>, "marks": <float>}. The points are the clauses of the
retrieved chapter text most related to the question, so the reference answer is always traceable to a chapter page.
A teacher can override it by supplying their own reference answer / scheme.
"""
import re
from typing import Optional

from src.arithmetic import expected_result
from src.clauses import IMPERATIVE, is_reference_clause
from src.textutils import content_terms, round_half

_POEM_SKIP = re.compile(
    r"\d|\.{2,}|_|•|\?|\b(?:teacher|learners?|assessment|textbook|activity|activities|worksheet|tick|boxes|note|page|chapter|unit|grade|"
    r"let us (?:do|think|speak|write|play|recite)|note to (?:the )?teacher|revisit)\b",
    re.I,
)

QUESTION_TYPES = ("very_short", "short", "medium", "long", "numerical")
DEFAULT_MARKS = {"very_short": 1, "short": 2, "medium": 3, "long": 5, "numerical": 2}
_LONG = re.compile(r"\b(explain|describe|discuss|why|how|write (?:a|about|in)|in detail|compare|differentiate|importance|advantages|"
                   r"what do you (?:learn|understand)|in your own words|elaborate)\b", re.I)
_MEDIUM = re.compile(r"\b(give reasons?|give (?:two|three|some) |list|name (?:two|three)|state (?:two|three)|mention|what happens|"
                     r"examples?|differences?|steps)\b", re.I)
_VERY_SHORT = re.compile(r"^\W*(?:\d+[.)]\s*)?(who|whom|where|when|which|how many|how much|name the|fill|true or false|what is the name|"
                         r"what colou?r|what is the (?:capital|sum|value))\b", re.I)
_NUMERICAL = re.compile(r"\b(calculate|solve|find the (?:value|sum|difference|product|area|perimeter)|simplify|evaluate|how many .* in all|"
                        r"add|subtract|multiply|divide)\b", re.I)


def classify_question(question: str, subject: str = "") -> str:
    q = question or ""
    if subject == "maths" and (expected_result(q) is not None or _NUMERICAL.search(q) or re.search(r"\d\s*[-+x×÷*/]\s*\d", q)):
        return "numerical"
    if _LONG.search(q):
        return "long"
    if _VERY_SHORT.match(q):
        return "very_short"
    if _MEDIUM.search(q):
        return "medium"
    return "short"


def default_marks(question_type: str) -> int:
    return DEFAULT_MARKS.get(question_type, 2)


def points_for(max_marks: float) -> int:
    return int(max(1, min(8, round(max_marks))))


def build_marking_scheme(question: str, passages: list, max_marks: float, grader, encoder) -> dict:
    """Select evidence without forcing one independent concept per mark."""
    all_sentences = grader._evidence_sentences(passages)
    evidence = [item for item in all_sentences if is_reference_clause(item.sentence)]
    if not evidence:
        # Poems and dialogue-heavy chapters may be filtered by strict prose heuristics; allow clean non-exercise verses/lines.
        evidence = [
            item for item in all_sentences
            if not IMPERATIVE.match(item.sentence.strip())
            and not _POEM_SKIP.search(item.sentence)
            and 5 <= len(item.sentence.split()) <= 45
        ]
    if not evidence:
        return {"points": [], "reference_answer": ""}
    causal = bool(re.search(r"\b(?:why|reason)\b|what\s+(?:i['’]d|did)\b", question, re.I))
    motive = bool(re.search(r"\b(?:want|wish|leave|desire|hope)\w*\b", question, re.I))
    query = question
    if causal and motive:
        query += " reason motivation desire purpose"
    vectors = encoder.encode([item.sentence for item in evidence])
    similarity = vectors @ encoder.encode([query])[0]
    intent = re.compile(r"\b(?:because|so that|in order to|want(?:s|ed)?|wish(?:es|ed)?|desir(?:e|ed)|hop(?:e|ed)|long(?:s|ed)? to)\b", re.I)
    candidates = list(range(len(evidence)))
    if causal and motive:
        # A story event is not automatically a reason. Prefer explicit motivation clauses.
        candidates = [i for i in candidates if intent.search(evidence[i].sentence)]
        if not candidates:
            return {"points": [], "reference_answer": ""}
    q_terms = set(content_terms(question))
    scores = {
        i: float(similarity[i]) + 0.08 * (len(q_terms & evidence[i].terms) / max(1, len(q_terms))) - 0.02 * (evidence[i].passage_index - 1)
        for i in candidates
    }
    order = sorted(candidates, key=scores.get, reverse=True)
    if not order or float(similarity[order[0]]) < max(0.04, getattr(encoder, "min_similarity", 0.04)):
        return {"points": [], "reference_answer": ""}
    # A singular non-enumerated <=2-mark question (e.g. why/what/where/how) should not be artificially split into 2 textbook sentences.
    enumerated = re.search(r"\b(?:two|three|four|five|[2-5])\s+(?:\w+\s+){0,2}(?:reasons|points|examples|facts|things|ways|steps|uses)\b", question, re.I)
    if not enumerated and (
        max_marks <= 2
        or (causal and motive)
        or classify_question(question) == "very_short"
    ):
        wanted = 1
    else:
        wanted = points_for(max_marks)
    chosen = []
    for i in order:
        if scores[i] < scores[order[0]] - 0.15 or float(similarity[i]) < max(0.04, getattr(encoder, "min_similarity", 0.04)):
            continue
        terms = evidence[i].terms
        if any(len(terms & evidence[j].terms) / max(1, len(terms | evidence[j].terms)) >= 0.5 for j in chosen):
            continue
        chosen.append(i)
        if len(chosen) >= wanted:
            break
    chosen.sort(key=lambda i: (evidence[i].passage_index, i))
    if not chosen:
        return {"points": [], "reference_answer": ""}
    points = [{"point": evidence[i].sentence, "marks": max_marks / len(chosen)} for i in chosen]
    return {"points": points, "reference_answer": " ".join(p["point"] for p in points)}
