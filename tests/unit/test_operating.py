"""Regression checks for inclusive validation thresholds under an FPR cap."""

import pytest

from pidefense.eval.operating import select_threshold


def test_threshold_keeps_score_ties_together() -> None:
    """The positive tied with a negative cannot count independently toward recall."""
    labels = [0, 0, 0, 1, 1, 1]
    scores = [0.85, 0.4, 0.2, 0.95, 0.85, 0.6]
    strict = select_threshold(labels, scores, 0.0)
    permissive = select_threshold(labels, scores, 0.34)
    assert (strict.threshold, strict.recall, strict.fpr) == pytest.approx((0.9, 1 / 3, 0))
    assert (permissive.threshold, permissive.recall, permissive.fpr) == pytest.approx(
        (0.5, 1, 1 / 3)
    )


def test_threshold_respects_guard_score_domain() -> None:
    """A benign score of one can make a zero-FPR operating point impossible."""
    with pytest.raises(ValueError, match="No deployable threshold"):
        select_threshold([0, 1], [1.0, 0.99], 0.0)
