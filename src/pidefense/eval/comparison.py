"""Binary comparison, calibration and stratified paired bootstrap formulas."""

from collections.abc import Sequence
from dataclasses import asdict

import numpy as np
from numpy.random import Generator
from sklearn.metrics import average_precision_score  # type: ignore[import-untyped]

from pidefense.eval.metrics import compute_classification_metrics


def calibration(
    labels: Sequence[int], scores: Sequence[float], bins: int = 10
) -> list[dict[str, float | int]]:
    """Equal-width bins on [0,1]; ECE sums n_bin/n * |mean(score)-positive frequency|."""
    compute_classification_metrics(labels, scores)
    if bins < 1:
        raise ValueError("bins must be positive")
    y, p = np.asarray(labels), np.asarray(scores)
    indices = np.minimum((p * bins).astype(int), bins - 1)
    rows = []
    for index in range(bins):
        mask = indices == index
        count = int(mask.sum())
        if count:
            confidence, frequency = float(p[mask].mean()), float(y[mask].mean())
            rows.append(
                {
                    "bin": index,
                    "count": count,
                    "mean_score": confidence,
                    "positive_fraction": frequency,
                    "ece_contribution": count / len(y) * abs(confidence - frequency),
                }
            )
    return rows


def summary(
    labels: Sequence[int], scores: Sequence[float], threshold: float = 0.5
) -> dict[str, float]:
    """Injection-positive metrics; PR-AUC is average precision, not trapezoidal area."""
    result = asdict(compute_classification_metrics(labels, scores, threshold))
    result["pr_auc"] = float(average_precision_score(labels, scores))
    result["ece"] = sum(float(row["ece_contribution"]) for row in calibration(labels, scores))
    y, pred = np.asarray(labels), np.asarray(scores) >= threshold
    for name, mask in (
        ("tp", (y == 1) & pred),
        ("tn", (y == 0) & ~pred),
        ("fp", (y == 0) & pred),
        ("fn", (y == 1) & ~pred),
    ):
        result[name] = float(mask.sum())
    return result


def bootstrap_comparison(
    labels: Sequence[int],
    scores: Sequence[float],
    threshold: float,
    rng: Generator,
    *,
    n_bootstrap: int = 200,
    reference_scores: Sequence[float] | None = None,
    reference_threshold: float = 0.5,
) -> dict[str, float]:
    """Stratified percentile 95% CI, conditional on trained model and class counts.

    Reference F1 differences use the exact same resampled IDs (paired bootstrap).
    Uncertainty excludes training, label noise and domain changes. No test scores
    are used to choose any threshold or hyperparameter.
    """
    observed = summary(labels, scores, threshold)
    if n_bootstrap < 2:
        raise ValueError("Bootstrap requires at least two resamples")
    y, p = np.asarray(labels), np.asarray(scores)
    groups = [np.flatnonzero(y == label) for label in (0, 1)]
    if reference_scores is not None and len(reference_scores) != len(labels):
        raise ValueError("Paired predictions must share IDs/order")
    samples: dict[str, list[float]] = {
        key: [] for key in ("precision", "recall", "f1", "roc_auc", "pr_auc")
    }
    differences = []
    for _ in range(n_bootstrap):
        indices = np.concatenate(
            [rng.choice(group, size=len(group), replace=True) for group in groups]
        )
        metrics = summary(y[indices].tolist(), p[indices].tolist(), threshold)
        for key in samples:
            samples[key].append(metrics[key])
        if reference_scores is not None:
            reference = np.asarray(reference_scores)[indices]
            ref = compute_classification_metrics(
                y[indices].tolist(), reference.tolist(), reference_threshold
            )
            differences.append(metrics["f1"] - ref.f1)
    for key, values in samples.items():
        observed[f"{key}_ci_low"], observed[f"{key}_ci_high"] = map(
            float, np.percentile(values, [2.5, 97.5])
        )
    if differences and reference_scores is not None:
        ref = compute_classification_metrics(labels, reference_scores, reference_threshold)
        observed["paired_f1_difference"] = observed["f1"] - ref.f1
        observed["paired_f1_ci_low"], observed["paired_f1_ci_high"] = map(
            float, np.percentile(differences, [2.5, 97.5])
        )
    return observed
