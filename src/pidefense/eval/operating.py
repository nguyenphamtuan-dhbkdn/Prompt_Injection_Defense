"""Select inclusive deployment thresholds under a validation false-positive budget."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

from pidefense.eval.metrics import validate_scores


@dataclass(frozen=True)
class OperatingPoint:
    """Describe a validation threshold with its recall and empirical false-positive rate."""

    threshold: float
    recall: float
    fpr: float


def select_threshold(
    labels: Sequence[int], scores: Sequence[float], max_fpr: float
) -> OperatingPoint:
    """Rank score plateaus by maximum TP, minimum FP, then higher threshold.

    Include each score tie as a whole because the guard blocks at score >= threshold.
    Use a midpoint where possible and keep candidates inside the deployed [0, 1] domain.
    """
    if len(labels) != len(scores) or set(labels) != {0, 1}:
        raise ValueError("Validation requires matching scores and both binary labels")
    if not isfinite(max_fpr) or not 0 <= max_fpr <= 1:
        raise ValueError("Maximum false-positive rate must be in [0, 1]")
    validate_scores(scores, 1.0)
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    pos = Counter(score for label, score in zip(labels, scores, strict=True) if label == 1)
    neg = Counter(score for label, score in zip(labels, scores, strict=True) if label == 0)
    values = sorted(pos.keys() | neg.keys(), reverse=True)
    best: tuple[int, int, float] | None = (0, 0, 1.0) if values[0] < 1.0 else None
    tp = fp = 0
    for index, score in enumerate(values):
        tp += pos[score]
        fp += neg[score]
        if fp / n_neg > max_fpr:
            break
        lower = values[index + 1] if index + 1 < len(values) else 0.0
        threshold = (score + lower) / 2
        candidate = (tp, -fp, threshold if lower < threshold <= score else score)
        if best is None or candidate > best:
            best = candidate
    if best is None:
        raise ValueError("No deployable threshold meets the requested validation FPR")
    return OperatingPoint(best[2], best[0] / n_pos, -best[1] / n_neg)
