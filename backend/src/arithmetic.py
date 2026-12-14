"""Deterministic arithmetic verification for maths answers.

Finds statements such as "20 / 4 = 5" or "12 x 3 = 35" in a student's working and checks them with a
safe evaluator (no eval()). This does not judge method or reasoning; it only catches wrong arithmetic.
"""
import ast
from fractions import Fraction
import operator
import re
from dataclasses import dataclass, field
from typing import Optional

from src.textutils import round_half

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_STATEMENT = re.compile(
    r"(?<![\w./])(\d+(?:\.\d+)?(?:\s*[-+*/×÷xX−]\s*\d+(?:\.\d+)?)+)\s*=\s*([-−]?\d+(?:\.\d+)?(?:\s*/\s*[1-9]\d*)?)(?![\w./]*\d)"
)


@dataclass(frozen=True)
class ArithmeticCheck:
    expression: str
    claimed: float
    actual: float
    correct: bool


def _safe_eval(node):
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _safe_eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    raise ValueError("unsupported expression")


def evaluate_expression(expression: str) -> float:
    cleaned = expression.replace("×", "*").replace("÷", "/").replace("−", "-")
    cleaned = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", cleaned)
    return _safe_eval(ast.parse(cleaned, mode="eval"))


def check_arithmetic(text: str) -> list[ArithmeticCheck]:
    prepared = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text or "")
    checks: list[ArithmeticCheck] = []
    for match in _STATEMENT.finditer(prepared):
        expression, claimed_text = match.group(1), match.group(2).replace("−", "-")
        try:
            actual = evaluate_expression(expression)
            if "/" in claimed_text:
                claimed = evaluate_expression(claimed_text)
                tolerance = 1e-4
            else:
                claimed = float(claimed_text)
                decimals = len(claimed_text.split(".")[1]) if "." in claimed_text else 0
                tolerance = max(1e-6, 0.5 * 10 ** (-decimals)) if decimals else 1e-6
        except (ValueError, ZeroDivisionError, SyntaxError):
            continue
        checks.append(ArithmeticCheck(expression.strip(), claimed, actual, abs(actual - claimed) <= tolerance))
    return checks


_QUESTION_EXPRESSION = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?(?:\s*[-+*/×÷xX−]\s*\d+(?:\.\d+)?)+)(?![\w.]*\d)")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_NUMBER_OR_FRACTION = re.compile(r"-?\d+(?:\.\d+)?(?:\s*/\s*[1-9]\d*)?")


_LEAD_IN = re.compile(r"^\s*(?:what\s+is|what\'s|find|calculate|solve|compute|evaluate|simplify|work\s+out|the\s+value\s+of|\d+(?:\.(?!\d)|[)]))\s*", re.IGNORECASE)


def expected_result(question: str):
    """If the whole question is an arithmetic expression (e.g. 'What is 20 / 4?'), return its value.

    Questions that merely contain numbers or fractions in a sentence ("Is 1/3 bigger than 1/2?") are ignored.
    """
    prepared = re.sub(r"(?<=\d),(?=\d{3}\b)", "", question or "")
    previous = None
    while previous != prepared:  # strip stacked lead-ins such as "1. What is"
        previous, prepared = prepared, _LEAD_IN.sub("", prepared, count=1)
    prepared = prepared.strip().rstrip("?=.! ").strip()
    match = _QUESTION_EXPRESSION.fullmatch(prepared)
    if not match:
        return None
    try:
        return evaluate_expression(match.group(1))
    except (ValueError, ZeroDivisionError, SyntaxError):
        return None


def final_number(answer: str):
    """The last number (or fraction) written in the answer (taken as the student's final result)."""
    prepared = re.sub(r"(?<=\d),(?=\d{3}\b)", "", (answer or "").replace("−", "-"))
    numbers = _NUMBER_OR_FRACTION.findall(prepared)
    if not numbers:
        return None
    raw = numbers[-1]
    if "/" in raw:
        try:
            return float(evaluate_expression(raw))
        except (ValueError, ZeroDivisionError, SyntaxError):
            return None
    return float(raw)


_UNIT_DEFS = {
    "mm": ("length", 0.001),
    "millimetre": ("length", 0.001),
    "millimetres": ("length", 0.001),
    "millimeter": ("length", 0.001),
    "millimeters": ("length", 0.001),
    "cm": ("length", 0.01),
    "centimetre": ("length", 0.01),
    "centimetres": ("length", 0.01),
    "centimeter": ("length", 0.01),
    "centimeters": ("length", 0.01),
    "m": ("length", 1.0),
    "metre": ("length", 1.0),
    "metres": ("length", 1.0),
    "meter": ("length", 1.0),
    "meters": ("length", 1.0),
    "km": ("length", 1000.0),
    "kilometre": ("length", 1000.0),
    "kilometres": ("length", 1000.0),
    "kilometer": ("length", 1000.0),
    "kilometers": ("length", 1000.0),
    "mg": ("mass", 0.001),
    "milligram": ("mass", 0.001),
    "milligrams": ("mass", 0.001),
    "g": ("mass", 1.0),
    "gm": ("mass", 1.0),
    "gms": ("mass", 1.0),
    "gram": ("mass", 1.0),
    "grams": ("mass", 1.0),
    "kg": ("mass", 1000.0),
    "kgs": ("mass", 1000.0),
    "kilogram": ("mass", 1000.0),
    "kilograms": ("mass", 1000.0),
    "ml": ("volume", 0.001),
    "millilitre": ("volume", 0.001),
    "millilitres": ("volume", 0.001),
    "milliliter": ("volume", 0.001),
    "milliliters": ("volume", 0.001),
    "millitre": ("volume", 0.001),
    "millitres": ("volume", 0.001),
    "l": ("volume", 1.0),
    "litre": ("volume", 1.0),
    "litres": ("volume", 1.0),
    "liter": ("volume", 1.0),
    "liters": ("volume", 1.0),
    "s": ("time", 1.0),
    "sec": ("time", 1.0),
    "secs": ("time", 1.0),
    "second": ("time", 1.0),
    "seconds": ("time", 1.0),
    "min": ("time", 60.0),
    "mins": ("time", 60.0),
    "minute": ("time", 60.0),
    "minutes": ("time", 60.0),
    "hr": ("time", 3600.0),
    "hrs": ("time", 3600.0),
    "hour": ("time", 3600.0),
    "hours": ("time", 3600.0),
    "p": ("money", 0.01),
    "paisa": ("money", 0.01),
    "paise": ("money", 0.01),
    "rs": ("money", 1.0),
    "rupee": ("money", 1.0),
    "rupees": ("money", 1.0),
}
_UNIT_ALT = "|".join(sorted(_UNIT_DEFS, key=len, reverse=True))
_QUANTITY_RE = re.compile(rf"(?<![\w.])(-?\d+(?:\.\d+)?)\s*({_UNIT_ALT})\b", re.IGNORECASE)
_CONV_RE = re.compile(
    rf"(?:convert|change|express)\s+(-?\d+(?:\.\d+)?)\s*({_UNIT_ALT})\s+(?:into|to|in)\s+({_UNIT_ALT})\b"
    rf"|how\s+many\s+({_UNIT_ALT})\s+(?:are\s+)?in\s+(-?\d+(?:\.\d+)?)\s*({_UNIT_ALT})\b"
    rf"|\b(-?\d+(?:\.\d+)?)\s*({_UNIT_ALT})\s+(?:into|to)\s+({_UNIT_ALT})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class UnitConversion:
    source_value: float
    source_unit: str
    target_unit: str
    dimension: str
    factor: float
    expected_value: float


@dataclass(frozen=True)
class WordProblem:
    a: float
    b: float
    op: str
    expected_value: float
    unit: Optional[str] = None
    dimension: Optional[str] = None


@dataclass
class MathAssessment:
    marks: float
    correct_points: list[str] = field(default_factory=list)
    missing_points: list[str] = field(default_factory=list)
    incorrect_points: list[str] = field(default_factory=list)
    teacher_feedback: str = ""
    justification: str = ""
    summary_for_llm: str = ""
    reference: str = ""
    scheme: list[dict] = field(default_factory=list)


def _math_scheme(step_point: str, final_point: str, max_marks: float) -> list[dict]:
    if max_marks <= 0.5:
        return [{"point": final_point, "marks": float(max_marks)}]
    step_marks = float(round_half(max_marks * 0.5))
    final_marks = float(round(max_marks - step_marks, 4))
    return [{"point": step_point, "marks": step_marks}, {"point": final_point, "marks": final_marks}]


def normalize_unit(unit: str) -> Optional[tuple[str, float, str]]:
    key = (unit or "").strip().lower().rstrip(".")
    if key not in _UNIT_DEFS:
        return None
    dim, scale = _UNIT_DEFS[key]
    canonical = {
        ("length", 0.001): "mm", ("length", 0.01): "cm", ("length", 1.0): "m", ("length", 1000.0): "km",
        ("mass", 0.001): "mg", ("mass", 1.0): "g", ("mass", 1000.0): "kg",
        ("volume", 0.001): "ml", ("volume", 1.0): "l",
        ("time", 1.0): "sec", ("time", 60.0): "min", ("time", 3600.0): "hr",
        ("money", 0.01): "paise", ("money", 1.0): "rupees",
    }[(dim, scale)]
    return dim, scale, canonical


def extract_quantities(text: str) -> list[tuple[float, str, str, float]]:
    """Return [(value, canonical_unit, dimension, base_value), ...]."""
    prepared = re.sub(r"(?<=\d),(?=\d{3}\b)", "", (text or "").replace("−", "-"))
    found = []
    for match in _QUANTITY_RE.finditer(prepared):
        norm = normalize_unit(match.group(2))
        if not norm:
            continue
        dim, scale, canon = norm
        val = float(match.group(1))
        found.append((val, canon, dim, val * scale))
    return found


def parse_unit_conversion(question: str) -> Optional[UnitConversion]:
    prepared = re.sub(r"[\(\[]\s*\d+(?:\.\d+)?\s*(?:marks?|m)\s*[\)\]]", "", question or "", flags=re.IGNORECASE)
    prepared = re.sub(r"(?<=\d),(?=\d{3}\b)", "", prepared.replace("-", " "))
    prepared = re.sub(r"(?<=[a-zA-Z])\.(?=\s|$)", "", prepared)
    match = _CONV_RE.search(prepared)
    if not match:
        return None
    if match.group(1) is not None:
        val, src_raw, tgt_raw = float(match.group(1)), match.group(2), match.group(3)
    elif match.group(4) is not None:
        tgt_raw, val, src_raw = match.group(4), float(match.group(5)), match.group(6)
    else:
        val, src_raw, tgt_raw = float(match.group(7)), match.group(8), match.group(9)
    src = normalize_unit(src_raw)
    tgt = normalize_unit(tgt_raw)
    if not src or not tgt or src[0] != tgt[0]:
        return None
    factor = src[1] / tgt[1]
    return UnitConversion(val, src[2], tgt[2], src[0], factor, val * factor)


def detect_word_problem(question: str) -> Optional[WordProblem]:
    q = re.sub(r"[\(\[]\s*\d+(?:\.\d+)?\s*(?:marks?|m)\s*[\)\]]", "", question or "", flags=re.IGNORECASE)
    q = re.sub(r"(?<=\d),(?=\d{3}\b)", "", q)
    if parse_unit_conversion(q) is not None or expected_result(q) is not None:
        return None
    quantities = extract_quantities(q)
    nums = [float(x) for x in _NUMBER.findall(q)]
    if len(nums) != 2:
        return None
    a, b = nums
    unit, dim = None, None
    if len(quantities) == 2 and quantities[0][2] == quantities[1][2]:
        dim = quantities[0][2]
        # Convert into the unit of the larger scale only if mixed, else keep shared unit
        if quantities[0][1] == quantities[1][1]:
            unit = quantities[0][1]
        else:
            # Normalize both to base unit
            a, b = quantities[0][3], quantities[1][3]
            unit = { "length": "m", "mass": "g", "volume": "l", "time": "sec", "money": "rupees" }[dim]
    elif len(quantities) == 1:
        unit, dim = quantities[0][1], quantities[0][2]

    low = q.lower()
    if re.search(r"\b(?:left|remain(?:s|ing)?|used|spent|taken\s+away|subtract|difference|how\s+much\s+more|less)\b", low):
        return WordProblem(a, b, "-", a - b, unit, dim)
    if re.search(r"\b(?:total|altogether|in\s+all|combined|sum|add(?:ed)?)\b", low):
        return WordProblem(a, b, "+", a + b, unit, dim)
    if re.search(r"\b(?:divided\s+by|shared\s+equally|split\s+equally)\b", low) and b != 0:
        return WordProblem(a, b, "/", a / b, unit, dim)
    if re.search(r"\b(?:each\s+costs?|per\s+\w+\s+costs?|multipl(?:y|ied)\s+by|times)\b", low):
        return WordProblem(a, b, "*", a * b, unit, dim)
    return None


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-4 * max(1.0, abs(b))


_FRAC_TOKEN = re.compile(r"(?<![\w.])(\d+)\s*/\s*([1-9]\d*)(?![\w.])")


def _assess_fraction_question(question: str, student_answer: str, max_marks: float, checks: list[ArithmeticCheck], wrong: list[ArithmeticCheck]) -> Optional[MathAssessment]:
    q = question or ""
    ans = student_answer or ""
    # 1. Fraction part-of-whole representation ("3 parts out of 8 equal parts")
    m_part = re.search(r"(\d+)\s+(?:equal\s+)?parts?\s+(?:out\s+of|of|from)\s+([1-9]\d*)", q, re.I)
    if m_part:
        num, den = int(m_part.group(1)), int(m_part.group(2))
        expected_f = Fraction(num, den)
        ans_fracs = [Fraction(int(a), int(b)) for a, b in _FRAC_TOKEN.findall(ans)]
        matched = any(f == expected_f for f in ans_fracs) and not wrong
        if matched:
            marks = float(max_marks)
            correct_pts = [f"Correct fraction: {num}/{den}."]
            incorrect_pts, missing_pts = [], []
            feedback = f"Correct fraction ({num}/{den})."
        else:
            marks = 0.0
            correct_pts = []
            shown = "/".join(m) if (m := _FRAC_TOKEN.findall(ans)[-1:]) and isinstance(m[0], tuple) else (f"{ans_fracs[-1].numerator}/{ans_fracs[-1].denominator}" if ans_fracs else "no valid fraction")
            if ans_fracs:
                shown = f"{ans_fracs[-1].numerator}/{ans_fracs[-1].denominator}"
            incorrect_pts = [f"Expected {num}/{den}, got {shown}."]
            missing_pts = [f"Write the fraction with numerator {num} and denominator {den} ({num}/{den})."]
            feedback = f"Incorrect fraction: {num} parts out of {den} is {num}/{den}."
        scheme = _math_scheme(f"Identify numerator ({num}) and denominator ({den})", f"Write the fraction ({num}/{den})", max_marks)
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Fraction target: {num}/{den}. Awarded {marks:g}/{max_marks:g}.", f"Fraction representation: {num}/{den}.", f"{num}/{den}", scheme)

    # 2. Fraction comparison ("Which is greater: 1/2 or 1/4?")
    m_cmp = re.search(r"\b(greater|bigger|larger|smaller|less)\b", q, re.I)
    q_fracs = _FRAC_TOKEN.findall(q)
    if m_cmp and len(q_fracs) == 2:
        f1 = Fraction(int(q_fracs[0][0]), int(q_fracs[0][1]))
        f2 = Fraction(int(q_fracs[1][0]), int(q_fracs[1][1]))
        want_max = m_cmp.group(1).lower() in {"greater", "bigger", "larger"}
        target = max(f1, f2) if want_max else min(f1, f2)
        target_str = f"{target.numerator}/{target.denominator}"
        ans_fracs = [Fraction(int(a), int(b)) for a, b in _FRAC_TOKEN.findall(ans)]
        # Check whether the claimed winner matches target (either explicitly "X is greater/smaller" or single chosen fraction)
        m_claim = re.search(r"(\d+\s*/\s*[1-9]\d*)\s+is\s+(?:greater|bigger|larger|smaller|less)", ans, re.I)
        if m_claim:
            a, b = re.findall(r"\d+", m_claim.group(1))
            chosen = Fraction(int(a), int(b))
        elif len(ans_fracs) == 1:
            chosen = ans_fracs[0]
        else:
            chosen = None
        if chosen == target:
            marks = float(max_marks)
            correct_pts, missing_pts, incorrect_pts = [f"Correct comparison: {target_str}."], [], []
            feedback = "Correct fraction comparison."
        else:
            marks = 0.0
            correct_pts, missing_pts = [], [f"Identify {target_str} as the {'greater' if want_max else 'smaller'} fraction."]
            incorrect_pts = [f"Expected {target_str} to be {'greater' if want_max else 'smaller'}."]
            feedback = f"Incorrect comparison; {target_str} is {'greater' if want_max else 'smaller'}."
        scheme = _math_scheme("Compare the two fractions", f"State that {target_str} is {'greater' if want_max else 'smaller'}", max_marks)
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Comparison target: {target_str}. Awarded {marks:g}/{max_marks:g}.", f"Fraction comparison: {target_str}.", target_str, scheme)

    # 3. Fraction arithmetic ("Add 1/4 + 2/4", "Subtract 1/5 from 4/5")
    m_sub_from = re.search(r"\bsubtract\s+(\d+\s*/\s*[1-9]\d*)\s+from\s+(\d+\s*/\s*[1-9]\d*)", q, re.I)
    m_expr = re.search(r"(\d+\s*/\s*[1-9]\d*)\s*([+\-×*÷])\s*(\d+\s*/\s*[1-9]\d*)", q, re.I)
    op_sym = None
    if m_sub_from:
        a1, b1 = map(int, re.findall(r"\d+", m_sub_from.group(2)))
        a2, b2 = map(int, re.findall(r"\d+", m_sub_from.group(1)))
        f_a, f_b, op_sym = Fraction(a1, b1), Fraction(a2, b2), "-"
    elif m_expr:
        a1, b1 = map(int, re.findall(r"\d+", m_expr.group(1)))
        a2, b2 = map(int, re.findall(r"\d+", m_expr.group(3)))
        raw_op = m_expr.group(2)
        op_sym = {"×": "*", "÷": "/"}.get(raw_op, raw_op)
        f_a, f_b = Fraction(a1, b1), Fraction(a2, b2)
    if op_sym is not None:
        expected_f = {"+": f_a + f_b, "-": f_a - f_b, "*": f_a * f_b, "/": f_a / f_b}[op_sym]
        expected_val = float(expected_f)
        expected_str = f"{expected_f.numerator}/{expected_f.denominator}" if expected_f.denominator != 1 else str(expected_f.numerator)
        fin = final_number(ans)
        used_op = any(op_sym in c.expression.replace("×", "*").replace("÷", "/").replace("−", "-") for c in checks)
        f_a_str, f_b_str = f"{f_a.numerator}/{f_a.denominator}", f"{f_b.numerator}/{f_b.denominator}"
        has_operands = any(f_a_str in re.sub(r"\s+", "", c.expression) and f_b_str in re.sub(r"\s+", "", c.expression) for c in checks)
        if fin is not None and _close(fin, expected_val) and not wrong:
            marks = float(max_marks)
            correct_pts, missing_pts, incorrect_pts = [f"Correct fraction calculation: {expected_str}."], [], []
            feedback = "Correct method and fraction result."
        elif used_op and has_operands:
            marks = float(min(max_marks - 0.5, max(0.5, round_half(max_marks * 0.5)))) if max_marks >= 1 else 0.5
            correct_pts = [f"Correct operation ({f_a_str} {op_sym} {f_b_str})."]
            missing_pts = [f"Compute the correct final fraction ({expected_str})."]
            incorrect_pts = [f"Arithmetic error: {c.expression} = {expected_str}, not {c.claimed:g}" for c in wrong[:2]] or [f"Expected {expected_str}."]
            feedback = "Method is correct, but the final fraction result is incorrect."
        else:
            marks = 0.0
            correct_pts = []
            missing_pts = [f"Calculate {f_a_str} {op_sym} {f_b_str} = {expected_str}."]
            incorrect_pts = [f"Expected {f_a_str} {op_sym} {f_b_str} = {expected_str}."]
            feedback = "The fraction calculation is incorrect."
        scheme = _math_scheme(f"Apply the correct fraction operation ({f_a_str} {op_sym} {f_b_str})", f"Obtain the final result ({expected_str})", max_marks)
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Expected {f_a_str} {op_sym} {f_b_str} = {expected_str}. Awarded {marks:g}/{max_marks:g}.", f"Fraction check: {f_a_str} {op_sym} {f_b_str} = {expected_str}.", expected_str, scheme)

    return None


_WORD_NUMS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _words_to_int(text: str) -> Optional[int]:
    cleaned = (text or "").strip().lower()
    if cleaned.isdigit():
        return int(cleaned)
    parts = [p for p in re.split(r"[\s-]+", cleaned) if p]
    if not parts or any(p not in _WORD_NUMS for p in parts):
        return None
    total = 0
    for p in parts:
        total += _WORD_NUMS[p]
    return total


def _assess_decimal_question(question: str, student_answer: str, max_marks: float) -> Optional[MathAssessment]:
    q = question or ""
    ans = student_answer or ""

    # 1. Decimal place value ("What is the place value of 5 in 3.5?")
    m_pv = re.search(r"\bplace\s+value\s+of\s+(\d)\s+in\s+(\d+\.\d+)", q, re.I)
    if m_pv:
        digit, num_str = m_pv.group(1), m_pv.group(2)
        frac_part = num_str.split(".", 1)[1]
        place_names = ["tenths", "hundredths", "thousandths"]
        idx = frac_part.find(digit)
        if 0 <= idx < len(place_names):
            place = place_names[idx]
            place_sing = place.rstrip("s")
            expected_dec = float(digit) / (10 ** (idx + 1))
            expected_str = f"{digit} {place}"
            low = ans.lower()
            has_place = bool(re.search(rf"\b{digit}\s*{place_sing}s?\b|\b{place_sing}s?\b", low))
            fin = final_number(ans)
            has_equiv = (fin is not None and _close(fin, expected_dec)) or bool(re.search(rf"\b{digit}\s*/\s*{10 ** (idx + 1)}\b", low))
            if (has_place and re.search(rf"\b{digit}\b", low)) or has_equiv:
                marks = float(max_marks)
                correct_pts, missing_pts, incorrect_pts = [f"Correct place value: {expected_str}."], [], []
                feedback = f"Correct place value ({expected_str})."
            elif re.fullmatch(rf"\s*{digit}[.\s]*", ans) or (re.search(rf"\b{digit}\b", low) and not has_place):
                marks = float(round_half(max_marks * 0.5)) if max_marks >= 1 else 0.5
                correct_pts = [f"Identified the correct digit ({digit})."]
                missing_pts = [f"State the place value ({expected_str})."]
                incorrect_pts = []
                feedback = f"The digit {digit} is correct, but the place value ({expected_str}) is not stated."
            else:
                marks = 0.0
                correct_pts, missing_pts = [], [f"State the place value of {digit} in {num_str} ({expected_str})."]
                incorrect_pts = [f"Expected {expected_str}."]
                feedback = f"Incorrect place value; {digit} in {num_str} is in the {place} place ({expected_str})."
            scheme = _math_scheme(f"Identify the digit ({digit})", f"State its place value ({expected_str})", max_marks)
            return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Place value target: {expected_str}. Awarded {marks:g}/{max_marks:g}.", f"Decimal place value: {expected_str}.", expected_str, scheme)

    # 2. Digit in a decimal place ("In 4.26, what is the digit in the hundredths place?")
    m_dp = re.search(r"(?:what\s+is\s+the\s+digit|which\s+digit\s+is)\s+in\s+the(?:\s+[a-z]{1,3})?\s+(tenths?|hundredths?|thousandths?)\s+place", q, re.I)
    m_dec = re.search(r"\b(\d+\.\d+)\b", q)
    if m_dp and m_dec:
        place_raw = m_dp.group(1).lower().rstrip("s")
        pos = {"tenth": 0, "hundredth": 1, "thousandth": 2}.get(place_raw)
        frac_part = m_dec.group(1).split(".", 1)[1]
        if pos is not None and pos < len(frac_part):
            expected_digit = frac_part[pos]
            digits_found = re.findall(r"\b\d+\b", ans)
            if digits_found == [expected_digit] or (expected_digit in digits_found and len(set(digits_found)) == 1):
                marks = float(max_marks)
                correct_pts, missing_pts, incorrect_pts = [f"Correct digit in {place_raw}s place: {expected_digit}."], [], []
                feedback = f"Correct digit ({expected_digit})."
            else:
                marks = 0.0
                correct_pts, missing_pts = [], [f"Identify the digit in the {place_raw}s place ({expected_digit})."]
                incorrect_pts = [f"Expected {expected_digit}."]
                feedback = f"Incorrect; the digit in the {place_raw}s place of {m_dec.group(1)} is {expected_digit}."
            scheme = _math_scheme(f"Locate the {place_raw}s place", f"Identify the digit ({expected_digit})", max_marks)
            return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Digit target: {expected_digit}. Awarded {marks:g}/{max_marks:g}.", f"Decimal place digit: {expected_digit}.", expected_digit, scheme)

    # 3. Decimal word-to-number ("Write seven tenths in decimal form.")
    m_wd = re.search(r"\bwrite\s+([a-z0-9\s-]+?)\s+(tenths?|hundredths?)\s+in\s+decimal\s+form\b", q, re.I)
    if m_wd:
        num_val = _words_to_int(m_wd.group(1))
        place_unit = m_wd.group(2).lower().rstrip("s")
        if num_val is not None:
            denom = 10 if place_unit == "tenth" else 100
            expected_val = num_val / denom
            expected_str = f"{expected_val:g}"
            fin = final_number(ans)
            if fin is not None and _close(fin, expected_val):
                marks = float(max_marks)
                correct_pts, missing_pts, incorrect_pts = [f"Correct decimal form: {expected_str}."], [], []
                feedback = f"Correct decimal representation ({expected_str})."
            else:
                marks = 0.0
                correct_pts, missing_pts = [], [f"Write {m_wd.group(1).strip()} {place_unit}s in decimal form ({expected_str})."]
                incorrect_pts = [f"Expected {expected_str}."]
                feedback = f"Incorrect decimal form; expected {expected_str}."
            scheme = _math_scheme(f"Convert {m_wd.group(1).strip()} {place_unit}s", f"Write the decimal ({expected_str})", max_marks)
            return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Decimal form target: {expected_str}. Awarded {marks:g}/{max_marks:g}.", f"Decimal representation: {expected_str}.", expected_str, scheme)

    # 4. Decimal comparison ("Which is greater: 0.8 or 0.5?")
    m_cmp = re.search(r"\b(greater|bigger|larger|smaller|less)\b", q, re.I)
    q_decs = [float(x) for x in re.findall(r"\b\d+\.\d+\b", q)]
    if m_cmp and len(q_decs) == 2 and not _FRAC_TOKEN.findall(q):
        want_max = m_cmp.group(1).lower() in {"greater", "bigger", "larger"}
        target = max(q_decs) if want_max else min(q_decs)
        target_str = f"{target:g}"
        ans_decs = [float(x) for x in re.findall(r"\b\d+\.\d+\b", ans)]
        m_claim = re.search(r"(\d+\.\d+)\s+is\s+(?:greater|bigger|larger|smaller|less)", ans, re.I)
        if m_claim:
            chosen = float(m_claim.group(1))
        elif len(ans_decs) == 1:
            chosen = ans_decs[0]
        else:
            chosen = None
        if chosen is not None and _close(chosen, target):
            marks = float(max_marks)
            correct_pts, missing_pts, incorrect_pts = [f"Correct comparison: {target_str}."], [], []
            feedback = "Correct decimal comparison."
        else:
            marks = 0.0
            correct_pts, missing_pts = [], [f"Identify {target_str} as the {'greater' if want_max else 'smaller'} decimal."]
            incorrect_pts = [f"Expected {target_str} to be {'greater' if want_max else 'smaller'}."]
            feedback = f"Incorrect comparison; {target_str} is {'greater' if want_max else 'smaller'}."
        scheme = _math_scheme("Compare the two decimals", f"State that {target_str} is {'greater' if want_max else 'smaller'}", max_marks)
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Comparison target: {target_str}. Awarded {marks:g}/{max_marks:g}.", f"Decimal comparison: {target_str}.", target_str, scheme)

    # 5. Decimal expanded form ("Write 3.45 in expanded form.")
    if re.search(r"\bexpanded\s+form\b", q, re.I):
        m_exp = re.search(r"\b(\d+\.\d+)\b", q)
        if m_exp:
            num_str = m_exp.group(1)
            whole_str, frac_str = num_str.split(".", 1)
            expected_terms: list[float] = []
            if int(whole_str) > 0:
                for pos_w, ch_w in enumerate(whole_str):
                    d_w = int(ch_w)
                    if d_w:
                        expected_terms.append(float(d_w * (10 ** (len(whole_str) - pos_w - 1))))
            for pos_f, ch_f in enumerate(frac_str):
                d_f = int(ch_f)
                if d_f:
                    expected_terms.append(round(d_f / (10 ** (pos_f + 1)), pos_f + 1))
            if not expected_terms:
                expected_terms = [0.0]
            expected_str = " + ".join(f"{t:g}" for t in expected_terms)
            raw_terms = [t.strip() for t in re.split(r"\+", ans) if t.strip()]
            parsed_terms: list[float] = []
            for rt in raw_terms:
                m_t = re.search(r"(\d+(?:\.\d+)?(?:\s*/\s*[1-9]\d*)?)", rt)
                if m_t:
                    try:
                        parsed_terms.append(float(evaluate_expression(m_t.group(1))))
                    except (ValueError, ZeroDivisionError, SyntaxError):
                        pass
            matched_count = sum(1 for et in expected_terms if any(_close(pt, et) for pt in parsed_terms))
            sum_ok = bool(parsed_terms) and _close(sum(parsed_terms), float(num_str))
            if matched_count == len(expected_terms) and sum_ok and len(parsed_terms) == len(expected_terms):
                marks = float(max_marks)
                correct_pts, missing_pts, incorrect_pts = [f"Correct expanded form: {expected_str}."], [], []
                feedback = f"Correct expanded form ({expected_str})."
            elif matched_count >= 1 and len(expected_terms) > 1:
                marks = float(round_half(max_marks * (matched_count / len(expected_terms))))
                marks = min(max_marks - 0.5, max(0.5, marks)) if max_marks >= 1 else 0.5
                correct_pts = [f"Identified {matched_count} of {len(expected_terms)} place-value terms."]
                missing_pts = [f"Write the complete expanded form: {expected_str}."]
                incorrect_pts = [] if sum_ok else [f"Expected {expected_str} (sum {num_str})."]
                feedback = f"Partially correct expanded form; complete form is {expected_str}."
            else:
                marks = 0.0
                correct_pts, missing_pts = [], [f"Write {num_str} in expanded form ({expected_str})."]
                incorrect_pts = [f"Expected {expected_str}."]
                feedback = f"Incorrect expanded form; {num_str} = {expected_str}."
            scheme = _math_scheme("Break the number into place-value parts", f"Write the expanded form ({expected_str})", max_marks)
            return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, f"Expanded form target: {expected_str}. Awarded {marks:g}/{max_marks:g}.", f"Decimal expanded form: {expected_str}.", expected_str, scheme)

    return None


def decimal_question_scheme(question: str, max_marks: float = 2.0) -> tuple[list[dict], str]:
    """Generate a question-specific marking scheme for Decimal questions when syllabus passages are unavailable."""
    q = (question or "").strip()
    if not re.search(r"\b(?:decimal|tenths?|hundredths?|thousandths?|place\s+value)\b", q, re.I):
        return [], ""
    if re.search(r"\bplace\s+value\b", q, re.I):
        m_d = re.search(r"\b(\d)\b", q)
        digit_txt = m_d.group(1) if m_d else "the digit"
        scheme = _math_scheme(
            f"Identify {digit_txt} in the original number",
            "State its place value (such as tenths or hundredths) without assuming missing digits",
            max_marks,
        )
        return scheme, f"Determine the place value of {digit_txt} from the original question."
    if re.search(r"\b(?:what\s+is\s+a\s+decimal|define\s+decimal)\b", q, re.I):
        ref = "A decimal number has a decimal point."
        return [{"point": "States that a decimal number has a decimal point", "marks": float(max_marks)}], ref
    return [], ""


def assess_math_answer(question: str, student_answer: str, max_marks: float = 5, ocr_warning: bool = False) -> Optional[MathAssessment]:
    """Deterministic assessment for arithmetic, unit conversions, fractions, decimals, and clear arithmetic word problems."""
    checks = check_arithmetic(student_answer)
    wrong = [c for c in checks if not c.correct]
    frac = _assess_fraction_question(question, student_answer, max_marks, checks, wrong)
    if frac is not None:
        return frac
    dec = _assess_decimal_question(question, student_answer, max_marks)
    if dec is not None:
        return dec
    conv = parse_unit_conversion(question)
    word = detect_word_problem(question)
    expr_val = expected_result(question)
    quantities = extract_quantities(student_answer)
    final_num = final_number(student_answer)

    if conv is not None:
        correct_pts, missing_pts, incorrect_pts = [], [], []
        # Check whether the student wrote the right conversion factor / operation
        expected_op_mul = conv.factor >= 1
        has_factor = bool(re.search(rf"\b{conv.factor:g}\b|\b{1/conv.factor:g}\b", student_answer or ""))
        right_method = False
        for c in checks:
            cleaned = c.expression.replace("×", "*").replace("÷", "/").replace("x", "*").replace("X", "*")
            if expected_op_mul and "*" in cleaned and has_factor and str(int(conv.source_value) if conv.source_value.is_integer() else conv.source_value) in cleaned:
                right_method = True
            elif not expected_op_mul and "/" in cleaned and has_factor:
                right_method = True

        # Check target unit match or numerical equivalence in base units
        src_base = conv.source_value * normalize_unit(conv.source_unit)[1]
        target_match = [q for q in quantities if q[1] == conv.target_unit and _close(q[0], conv.expected_value)]
        equiv_match = [q for q in quantities if q[1] != conv.source_unit and q[2] == conv.dimension and _close(q[3], src_base)]
        numeric_match = final_num is not None and _close(final_num, conv.expected_value)
        wrong_unit_qty = [q for q in quantities if q[1] != conv.target_unit and _close(q[0], conv.expected_value)]

        if target_match and not wrong:
            marks = float(max_marks)
            correct_pts.append(f"Correct conversion: {conv.source_value:g} {conv.source_unit} = {conv.expected_value:g} {conv.target_unit}.")
            feedback = "Correct unit conversion and final answer."
        elif equiv_match and not target_match and not wrong:
            marks = float(max_marks)
            eq_val, eq_unit = equiv_match[0][0], equiv_match[0][1]
            correct_pts.append(f"Numerically equivalent quantity: {conv.source_value:g} {conv.source_unit} = {eq_val:g} {eq_unit}.")
            feedback = "Correct numerical equivalence."
        elif numeric_match and not wrong and not wrong_unit_qty:
            if ocr_warning:
                marks = float(max_marks)
                correct_pts.append(f"Correct converted value ({conv.expected_value:g}); unit omitted/uncertain in low-confidence OCR.")
                feedback = "Correct numerical conversion (verify target unit against the handwritten answer sheet)."
            else:
                marks = float(min(max_marks, max(0.5, round_half(max_marks * 0.75))))
                correct_pts.append(f"Correct converted value ({conv.expected_value:g}).")
                missing_pts.append(f"Include the target unit ({conv.target_unit}).")
                feedback = f"The numerical value is correct, but the target unit ({conv.target_unit}) is missing."
        elif wrong_unit_qty and not wrong:
            if ocr_warning:
                marks = float(max_marks)
                correct_pts.append(f"Correct numeric conversion value ({conv.expected_value:g}); unit '{wrong_unit_qty[0][1]}' flagged for OCR verification.")
                feedback = "Correct numerical conversion (verify handwritten unit due to low OCR confidence)."
            else:
                marks = float(min(max_marks, max(0.5, round_half(max_marks * 0.5))))
                correct_pts.append(f"Correct numeric conversion value ({conv.expected_value:g}).")
                incorrect_pts.append(f"Expected unit {conv.target_unit}, not {wrong_unit_qty[0][1]}.")
                feedback = f"Value is correct, but the wrong unit ({wrong_unit_qty[0][1]}) was written."
        elif right_method:
            marks = float(min(max_marks - 0.5, max(0.5, round_half(max_marks * 0.5)))) if max_marks >= 1 else 0.5
            correct_pts.append(f"Correct conversion factor ({conv.factor:g}) and operation.")
            for c in wrong[:2]:
                incorrect_pts.append(f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}")
            if not wrong:
                incorrect_pts.append(f"Expected final result {conv.expected_value:g} {conv.target_unit}.")
            feedback = "Method is correct, but the final calculation is incorrect."
        else:
            marks = 0.0
            for c in wrong[:2]:
                incorrect_pts.append(f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}")
            if not incorrect_pts:
                incorrect_pts.append(f"Expected {conv.expected_value:g} {conv.target_unit} (multiply/divide using 1 {conv.source_unit} = {conv.factor:g} {conv.target_unit})." if conv.factor >= 1 else f"Expected {conv.expected_value:g} {conv.target_unit}.")
            missing_pts.append(f"Show conversion to {conv.target_unit}: {conv.expected_value:g} {conv.target_unit}.")
            feedback = "The unit conversion is incorrect."
        summary = f"Unit conversion check: {conv.source_value:g} {conv.source_unit} -> {conv.expected_value:g} {conv.target_unit}. Student arithmetic checks: {[(c.expression, c.claimed, c.actual, c.correct) for c in checks]}."
        just = f"Conversion target: {conv.expected_value:g} {conv.target_unit}. Awarded {marks:g}/{max_marks:g}."
        op_desc = f"multiply by {conv.factor:g}" if conv.factor >= 1 else f"divide by {round(1 / conv.factor, 6):g}"
        conv_ref = f"{conv.source_value:g} {conv.source_unit} = {conv.expected_value:g} {conv.target_unit} ({op_desc})"
        conv_scheme = _math_scheme(
            f"Use the correct conversion relation ({op_desc})",
            f"Write the final converted value with unit ({conv.expected_value:g} {conv.target_unit})",
            max_marks,
        )
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, just, summary, conv_ref, conv_scheme)

    if word is not None:
        correct_pts, missing_pts, incorrect_pts = [], [], []
        op_symbol = word.op
        used_right_op = any(op_symbol in c.expression.replace("×", "*").replace("÷", "/").replace("−", "-") for c in checks)
        has_both_operands = any(
            str(int(word.a) if word.a.is_integer() else word.a) in c.expression
            and str(int(word.b) if word.b.is_integer() else word.b) in c.expression
            for c in checks
        )
        expected_base = (
            word.expected_value * normalize_unit(word.unit)[1]
            if word.unit and normalize_unit(word.unit)
            else None
        )
        matched_qty = [
            q for q in quantities
            if (not word.dimension or q[2] == word.dimension)
            and (_close(q[0], word.expected_value) or (expected_base is not None and _close(q[3], expected_base)))
        ]
        numeric_match = final_num is not None and _close(final_num, word.expected_value)
        if matched_qty and not wrong:
            marks = float(max_marks)
            correct_pts.append(f"Correct calculation and unit: {word.expected_value:g} {word.unit or ''}".strip() + ".")
            feedback = "Correct method, calculation, and unit."
        elif numeric_match and not wrong:
            if word.unit and not quantities:
                marks = float(min(max_marks, max(0.5, round_half(max_marks * 0.75))))
                correct_pts.append(f"Correct final result ({word.expected_value:g}).")
                missing_pts.append(f"Include the unit ({word.unit}).")
                feedback = f"Calculation is correct, but the unit ({word.unit}) is missing."
            else:
                marks = float(max_marks)
                correct_pts.append(f"Correct final result ({word.expected_value:g}).")
                feedback = "Correct calculation and final answer."
        elif used_right_op and has_both_operands:
            marks = float(min(max_marks - 0.5, max(0.5, round_half(max_marks * 0.5)))) if max_marks >= 1 else 0.5
            correct_pts.append(f"Correct operation ({word.a:g} {word.op} {word.b:g}).")
            for c in wrong[:2]:
                incorrect_pts.append(f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}")
            if not wrong:
                incorrect_pts.append(f"Expected final result {word.expected_value:g}.")
            feedback = "Method is correct, but the final calculation has an arithmetic error."
        else:
            marks = 0.0
            for c in wrong[:2]:
                incorrect_pts.append(f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}")
            if not incorrect_pts:
                incorrect_pts.append(f"Expected {word.a:g} {word.op} {word.b:g} = {word.expected_value:g} {word.unit or ''}".strip() + ".")
            feedback = "The calculation or operation is incorrect."
        summary = f"Word problem check: {word.a:g} {word.op} {word.b:g} = {word.expected_value:g} {word.unit or ''}. Student arithmetic checks: {[(c.expression, c.claimed, c.actual, c.correct) for c in checks]}."
        just = f"Expected {word.a:g} {word.op} {word.b:g} = {word.expected_value:g}. Awarded {marks:g}/{max_marks:g}."
        ans_str = f"{word.expected_value:g} {word.unit}".strip() if word.unit else f"{word.expected_value:g}"
        word_ref = f"{word.a:g} {word.op} {word.b:g} = {ans_str}".strip()
        word_scheme = _math_scheme(
            f"Apply the correct operation ({word.a:g} {word.op} {word.b:g})",
            f"Compute the final answer ({ans_str})",
            max_marks,
        )
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, just, summary, word_ref, word_scheme)

    if expr_val is not None:
        correct_pts, missing_pts, incorrect_pts = [], [], []
        is_correct = final_num is not None and _close(final_num, expr_val) and not wrong
        if is_correct:
            marks = float(max_marks)
            correct_pts.append(f"Final answer {expr_val:g} is correct.")
            feedback = "Correct final answer."
        elif checks and any(c.correct for c in checks):
            marks = float(min(max_marks - 0.5, max(0.5, round_half(max_marks * 0.3)))) if max_marks >= 1 else 0.0
            for c in wrong[:2]:
                incorrect_pts.append(f"Arithmetic error: {c.expression} = {c.actual:g}, not {c.claimed:g}")
            feedback = "Some intermediate working is valid, but the final answer is not correct."
        else:
            marks = 0.0
            shown = "no final number" if final_num is None else f"{final_num:g}"
            incorrect_pts.append(f"Expected {expr_val:g} but got {shown}.")
            feedback = "The final answer is not correct; re-check the calculation."
        summary = f"Arithmetic check: expected {expr_val:g}, student final {final_num}."
        just = f"Awarded {marks:g} of {max_marks:g}."
        expr_ref = f"{expr_val:g}"
        expr_scheme = _math_scheme(
            "Show valid arithmetic working for the expression",
            f"Obtain the final result ({expr_val:g})",
            max_marks,
        )
        return MathAssessment(marks, correct_pts, missing_pts, incorrect_pts, feedback, just, summary, expr_ref, expr_scheme)

    return None
