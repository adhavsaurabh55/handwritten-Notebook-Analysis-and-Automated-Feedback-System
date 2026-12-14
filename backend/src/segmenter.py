"""Line-aware question/answer segmentation with conservative OCR label recovery."""
import re
from typing import Dict, List, Union

# Explicit labels can occur on a new line or inline in typed text.
_NUMBERED = re.compile(r'(?<!\w)(?:question\s*|q\s*\.?\s*)(\d+(?:\s*\([a-z]\))?)\s*[:.)-]?\s*', re.I)
_LINE_LABEL = re.compile(r'^\s*(?:(?:question|q)\s*[:.)-]|(\d+)(?:\.(?!\d)|\s*[): -]))\s*', re.I)
_QUESTION_START = re.compile(
    r'^(?:what|why|how|when|where|who|which|whose|define|explain|describe|list|name|calculate|find|write|state|give|convert(?:ing)?|change|express|solve|compute|evaluate|simplify|add(?:ed)?|sub[s]?tract|multiply|divide|compare|if)\b',
    re.I,
)
_WORD_PROBLEM_LEAD = re.compile(
    r'^(?:["\'#*•\-(\s]*)(?:[a-z]{1,4}\s+)?(?:[gq9]\s*[1-9]\s*[.:)\-]?\s+|(?:[a-z0-9]{1,3}[.\-\s]+)?a\s+\w+\s+(?:has|have|contains?|holds?|weighs?|costs?|had|was|is)\b)',
    re.I,
)
_CONTAINER_PROBLEM = re.compile(r'\b(?:bag|tank|box|bottle|bucket|jar|jug)[\s\-]+contains?\b', re.I)
_UNIT_LINE_START = re.compile(r'^\s*\d+(?:\.\d+)?[.\s]*(?:kg|k9|g|gm|gms|ml|l|lit|litr\w*|cm|km|m|rs)\b', re.I)
# Recover short damaged labels only before a recognizable question starter.
_OCR_PREFIX = re.compile(r'^\s*([a-z0-9#*•"\'|~(.\-]{1,6})\s*[.,;:)\-]?\s+(.+)$', re.I)
_OCR_Q_PREFIX = re.compile(
    r'^\s*(?:[.,;:#*•"\'|~(\-]+\s*)*(?:[Il|]{1,2}[.,\s]*)?(?:(?:[qg90]|10)\s*([1-9lLiIzZbBsS])|([1-9])\s*[qg])\s*[.:)\-\s]+(.+)$',
    re.I,
)
_OCR_DIGIT_MAP = {'l': '1', 'i': '1', 'z': '2', 'b': '3', 's': '5'}
_STOP_PREFIXES = {
    'and', 'the', 'for', 'but', 'you', 'can', 'are', 'was', 'not', 'see', 'has', 'had',
    'she', 'him', 'her', 'its', 'our', 'one', 'two', 'we', 'he', 'it', 'to', 'in', 'on',
    'of', 'at', 'by', 'is', 'my', 'so', 'do', 'as', 'or', 'if', 'no', 'an', 'i',
}
_HEADER_NOISE = re.compile(r'^\s*(?:student\s+notebook|answer\s+sheet)\b', re.I)
_ANSWER = re.compile(r'(?<!\w)(?:answer|ans)\s*[:.)-]\s*|(?<!\w)a\s*[:.)-]\s*', re.I)
_LINE_ANSWER = re.compile(
    r'^\s*(?:["\'#*•\-|(\s]*)*(?:[Il|][.\s]+)?(?:(?:answers?|answer[is]?|answerly|ainsur\w*|ansult|ans)\b|(?:janau\w*|hanau\w*|flansw\w*|lansw\w*|lanswer|hansu\w*|hansw\w*|tanov\w*|anquet\w*|anyway)\s*(?=[^A-Za-z\n]*[\d="?]|[:.\-\u2013\u2014]))\s*[:.)\-–—?!" ]*',
    re.I,
)
_EQUATION_ANSWER_LINE = re.compile(r'^\s*[A-Za-z][A-Za-z.\s]{1,15}[:.!]\s*.*=', re.I)
_MARKS = re.compile(r'^\s*(\(\s*\d{1,2}(?:\.5)?\s*(?:marks?|m)?\s*\)|\[\s*\d{1,2}(?:\.5)?\s*(?:marks?|m)?\s*\])', re.I)


def _is_noisy_ocr_line(line: str) -> bool:
    """True for garbled non-sentence OCR fragments (e.g. 'a.c.r.a sum. Hi.orf2,')."""
    tokens = line.split()
    if len(tokens) < 2:
        return True
    clean_words = sum(1 for t in tokens if re.fullmatch(r'[A-Za-z]{2,}[,?!.:;)]*', t))
    return clean_words < max(2, len(tokens) // 2)


class QuestionSegmenter:
    def segment_questions_answers(self, text: str) -> List[Dict[str, Union[str, bool]]]:
        text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
        # Preserve line breaks and support the existing inline Q1 ... Q2 format.
        text = _NUMBERED.sub(lambda m: '\nQ' + re.sub(r'\s+', '', m.group(1)) + ': ', text)
        pairs = []
        current = None
        in_answer = False
        pending: List[str] = []

        def finish():
            if current is not None:
                pairs.append({'q_no': current['q_no'],
                              'question': '\n'.join(current['question']).strip(),
                              'answer': '\n'.join(current['answer']).strip(),
                              'numbered': current['numbered']})

        def append_body(body):
            nonlocal in_answer
            if not body:
                return
            if in_answer:
                current['answer'].append(body)
                return
            marker = _LINE_ANSWER.match(body) or _ANSWER.search(body)
            if not marker and _EQUATION_ANSWER_LINE.match(body):
                eq_m = re.match(r'^\s*[A-Za-z][A-Za-z.\s]{1,15}[:.!]\s*', body)
                if eq_m:
                    marker = eq_m
            if marker:
                before = body[:marker.start()].strip()
                if before:
                    current['question'].append(before)
                after = body[marker.end():].strip()
                if after:
                    current['answer'].append(after)
                in_answer = True
            elif '?' in body:
                before, after = body.split('?', 1)
                tag = _MARKS.match(after)
                current['question'].append(before.strip() + '?' + (' ' + tag.group(1) if tag else ''))
                after = (after[tag.end():] if tag else after).strip()
                if after and any(c.isalnum() for c in after):
                    marker = _LINE_ANSWER.match(after) or _ANSWER.match(after)
                    current['answer'].append(after[marker.end():].strip() if marker else after)
                    in_answer = True
                # A following explicit answer label (or plain line) starts the answer.
            elif current['question'] and re.search(r'\?\s*(?:\([^)]*\)|\[[^]]*\])?$', current['question'][-1]):
                current['answer'].append(body)
                in_answer = True
            else:
                current['question'].append(body)

        raw_lines = [raw.strip() for raw in text.splitlines() if raw.strip()]
        has_answer_ahead = [False] * len(raw_lines)
        seen_answer_after = False
        for idx in range(len(raw_lines) - 1, -1, -1):
            has_answer_ahead[idx] = seen_answer_after
            if _LINE_ANSWER.match(raw_lines[idx]) or _EQUATION_ANSWER_LINE.match(raw_lines[idx]):
                seen_answer_after = True
            elif _NUMBERED.match(raw_lines[idx]):
                seen_answer_after = False

        for idx, line in enumerate(raw_lines):
            explicit = _NUMBERED.match(line)
            q_ocr = _OCR_Q_PREFIX.match(line) if not explicit else None
            # Prefer OCR '95'/'Q5' recovery over literal 2-digit question #95 when prior question numbers are single-digit.
            prev_q = int(current['q_no']) if (current is not None and str(current['q_no']).isdigit()) else len(pairs)
            prefer_q_ocr = bool(
                q_ocr and (
                    not re.match(r'^\s*(?:9[1-9]|10[1-9])\b', line)
                    or (prev_q < 10 and (_QUESTION_START.match(q_ocr.group(3)) or '?' in q_ocr.group(3) or has_answer_ahead[idx]))
                )
            )
            label = _LINE_LABEL.match(line) if (not explicit and not prefer_q_ocr) else None
            number, body = None, None
            if explicit:
                number, body = explicit.group(1), line[explicit.end():].strip()
            elif label:
                candidate = line[label.end():].strip()
                # Bare numbered lists or unit quantities ('2 kg is used...') are not question numbers.
                if not _UNIT_LINE_START.match(line) and (not label.group(1) or _QUESTION_START.match(candidate) or '?' in candidate):
                    raw_lbl = label.group(1)
                    if raw_lbl and current is not None and not current['numbered'] and raw_lbl == current['q_no'] and int(raw_lbl) == len(pairs) + 1:
                        number, body = None, candidate
                    else:
                        number, body = raw_lbl, candidate
            elif current is None or in_answer:
                damaged = _OCR_PREFIX.match(line)
                if prefer_q_ocr and (has_answer_ahead[idx] or _QUESTION_START.match(q_ocr.group(3)) or '?' in q_ocr.group(3)):
                    raw_num = (q_ocr.group(1) or q_ocr.group(2)).lower()
                    number = _OCR_DIGIT_MAP.get(raw_num, raw_num)
                    body = q_ocr.group(3).strip()
                elif damaged and _QUESTION_START.match(damaged.group(2)):
                    prefix = damaged.group(1).strip()
                    has_symbol = any(not c.isalnum() for c in prefix)
                    wh_aux = bool(re.match(r'^(?:what|why|how|when|where|who|which)\s+(?:do|does|did|is|are|was|were|can|will|would)\b', damaged.group(2), re.I))
                    # Avoid treating ordinary words like 'and' or 'to' as question labels, unless an interrogative aux clause begins at page start or after an answer.
                    if has_symbol or any(c.isdigit() for c in prefix) or prefix.lower() not in _STOP_PREFIXES or (wh_aux and (current is None or has_answer_ahead[idx])):
                        body = damaged.group(2)
                        digits = re.sub(r'\D', '', prefix)
                        number = digits[-1] if (digits and 1 <= len(digits) <= 2 and int(digits[-1]) > 0) else None
                elif _QUESTION_START.match(line) and ('?' in line or (has_answer_ahead[idx] and not re.match(r'^\s*if\b', line, re.I))):
                    body = line
                elif (current is None or in_answer) and (has_answer_ahead[idx] or '?' in line) and not _LINE_ANSWER.match(line) and (_WORD_PROBLEM_LEAD.match(line) or _CONTAINER_PROBLEM.search(line)):
                    body = line
                elif in_answer and has_answer_ahead[idx] and re.match(r'^\s*(?:of|q|g)\s+([1-9])\s+(.+)$', line, re.I):
                    m_math_q = re.match(r'^\s*(?:of|q|g)\s+([1-9])\s+(.+)$', line, re.I)
                    number, body = m_math_q.group(1), m_math_q.group(2).strip()
                elif current is None and _LINE_ANSWER.match(line) and pending:
                    usable = [p for p in pending if not _HEADER_NOISE.match(p) and not _is_noisy_ocr_line(p)]
                    q_lines = usable[-2:] if usable else pending[-1:]
                    current = {'q_no': str(len(pairs) + 1), 'question': q_lines, 'answer': [], 'numbered': False}
                    in_answer = False
                    pending.clear()
                    append_body(line)
                    continue
            if body is not None:
                finish()
                current = {
                    'q_no': number or str(len(pairs) + 1),
                    'question': [],
                    'answer': [],
                    'numbered': number is not None,
                }
                in_answer = False
                pending.clear()
                append_body(body)
            elif current is not None:
                append_body(line)
            else:
                pending.append(line)
        finish()
        return pairs
