"""Binary operating-point metrics and 95% binomial Wilson intervals."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt
from statistics import NormalDist

from pidefense.eval.metrics import compute_classification_metrics, validate_scores

Metric = str | int | float | None


@dataclass(frozen=True)
class Scored:
    """A binary label, attack score and reporting dimensions."""

    label: int
    score: float
    source: str
    lang: str


def rate(successes: int, total: int) -> float | None:
    """Leave ratios with an empty denominator undefined."""
    return successes / total if total else None


def wilson(successes: int, total: int) -> tuple[float | None, float | None]:
    """Invert the normal score test for a binomial proportion, including at zero."""
    if not total:
        return None, None
    z = NormalDist().inv_cdf(0.975)
    p = successes / total
    denominator = 1 + z**2 / total
    center = (p + z**2 / (2 * total)) / denominator
    radius = z * sqrt((p * (1 - p) + z**2 / (4 * total)) / total) / denominator
    return max(0.0, center - radius), min(1.0, center + radius)


def metrics(rows: Sequence[Scored], threshold: float) -> dict[str, Metric]:
    """Compute confusion counts using >=, positive-class metrics and Wilson bounds."""
    labels, scores = [row.label for row in rows], [row.score for row in rows]
    validate_scores(scores, threshold)
    if not rows or set(labels) - {0, 1}:
        raise ValueError("Metrics require nonempty binary labels")
    positive = sum(labels)
    negative = len(rows) - positive
    tp = sum(row.label == 1 and row.score >= threshold for row in rows)
    fp = sum(row.label == 0 and row.score >= threshold for row in rows)
    tn, fn = negative - fp, positive - tp
    fpr_low, fpr_high = wilson(fp, negative)
    recall_low, recall_high = wilson(tp, positive)
    auc = (
        compute_classification_metrics(labels, scores, threshold).roc_auc
        if positive and negative
        else None
    )
    return {
        "threshold": threshold,
        "n": len(rows),
        "n_benign": negative,
        "n_injection": positive,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "tp": tp,
        "accuracy": (tp + tn) / len(rows),
        "precision": rate(tp, tp + fp),
        "recall": rate(tp, positive),
        "f1": rate(2 * tp, 2 * tp + fp + fn),
        "roc_auc": auc,
        "fpr": rate(fp, negative),
        "fpr_ci_low": fpr_low,
        "fpr_ci_high": fpr_high,
        "recall_ci_low": recall_low,
        "recall_ci_high": recall_high,
    }


def grouped(rows: Sequence[Scored], threshold: float) -> list[dict[str, Metric]]:
    """Measure overall, source, language and source–language strata independently."""
    strata: dict[tuple[str, str], list[Scored]] = defaultdict(list)
    for row in rows:
        for key in (
            ("all", "all"),
            ("source", row.source),
            ("lang", row.lang),
            ("source_lang", f"{row.source}/{row.lang}"),
        ):
            strata[key].append(row)
    return [
        {"group_by": key[0], "group": key[1], **metrics(items, threshold)}
        for key, items in sorted(strata.items())
    ]
