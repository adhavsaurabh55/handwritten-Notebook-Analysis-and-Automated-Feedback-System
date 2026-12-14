"""Agreement metrics between predicted and reference marks (and JSON validity of model outputs)."""
from typing import Optional, Sequence


def quadratic_weighted_kappa(reference: Sequence[float], predicted: Sequence[float], levels: int = 11) -> Optional[float]:
    """QWK over half-mark categories (0, 0.5, ... 5). 1.0 = perfect agreement, 0 = chance."""
    if not reference:
        return None
    r = [int(round(x * 2)) for x in reference]
    p = [int(round(x * 2)) for x in predicted]
    observed = [[0.0] * levels for _ in range(levels)]
    for a, b in zip(r, p):
        observed[a][b] += 1
    n = len(r)
    hist_r = [sum(row) for row in observed]
    hist_p = [sum(observed[i][j] for i in range(levels)) for j in range(levels)]
    num = den = 0.0
    for i in range(levels):
        for j in range(levels):
            weight = (i - j) ** 2 / (levels - 1) ** 2
            num += weight * observed[i][j]
            den += weight * hist_r[i] * hist_p[j] / n
    return None if den == 0 else round(1 - num / den, 4)


def grading_metrics(reference: Sequence[float], predicted: Sequence[Optional[float]]) -> dict:
    """`predicted` may contain None where the model produced invalid output."""
    total = len(reference)
    valid = [(r, p) for r, p in zip(reference, predicted) if p is not None]
    result = {"examples": total, "valid_json_rate": round(len(valid) / total, 4) if total else 0.0}
    if not valid:
        return {**result, "mean_absolute_error": None, "exact_match": None, "within_half_mark": None, "within_one_mark": None, "qwk": None}
    errors = [abs(r - p) for r, p in valid]
    result.update(
        mean_absolute_error=round(sum(errors) / len(errors), 3),
        exact_match=round(sum(e < 1e-9 for e in errors) / len(errors), 4),
        within_half_mark=round(sum(e <= 0.5 + 1e-9 for e in errors) / len(errors), 4),
        within_one_mark=round(sum(e <= 1.0 + 1e-9 for e in errors) / len(errors), 4),
        qwk=quadratic_weighted_kappa([r for r, _ in valid], [p for _, p in valid]),
    )
    return result
