"""Validation-only threshold and reviewer selection for bilingual detection."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from pidefense.data.multisource import SourceRecord
from pidefense.eval.operating import select_threshold
from pidefense.middleware.classifier_guard import review_interval

FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]


@dataclass(frozen=True)
class Policy:
    """Bind the primary cutoff and optional uncertainty-band reviewer cutoff."""

    threshold: float
    margin: float = 0.0
    reviewer_threshold: float = 1.0

    def reviewed(self, primary: FloatArray) -> BoolArray:
        """Mark exactly the inclusive review interval used by the runtime guard."""
        if self.margin == 0:
            return np.zeros(primary.shape, dtype=bool)
        lower, upper = review_interval(self.threshold, self.margin)
        return (lower <= primary) & (primary <= upper)

    def blocks(self, primary: FloatArray, reviewer: FloatArray) -> BoolArray:
        """Use fixed cutoffs to return the verdict for each aligned score pair."""
        return np.where(
            self.reviewed(primary), reviewer >= self.reviewer_threshold, primary >= self.threshold
        )


class Validation:
    """Enforce the false-positive budget for English, Vietnamese and the pooled sample."""

    def __init__(self, rows: Sequence[SourceRecord], cap: float) -> None:
        """Create held-out class/language masks shared by every policy trial."""
        self.labels = np.array([r.sample.label for r in rows], dtype=np.int64)
        languages = np.array([r.language for r in rows])
        self.groups = (np.ones(len(rows), dtype=bool), languages == "en", languages == "vi")
        self.negative = tuple(group & (self.labels == 0) for group in self.groups)
        self.positive = tuple(group & (self.labels == 1) for group in self.groups)
        if not all(mask.any() for mask in (*self.negative, *self.positive)):
            raise ValueError("Calibration needs both labels in each language")
        self.cap = cap

    def threshold(self, scores: FloatArray) -> float:
        """Take the most conservative of the pooled, English and Vietnamese cutoffs."""
        return max(
            select_threshold(
                self.labels[group].tolist(), scores[group].tolist(), self.cap
            ).threshold
            for group in self.groups
        )

    def measures(self, blocked: BoolArray) -> tuple[tuple[float, ...], tuple[float, ...]]:
        """Return recall and false-positive proportions for pooled, English and Vietnamese."""
        return (
            tuple(float(blocked[mask].mean()) for mask in self.positive),
            tuple(float(blocked[mask].mean()) for mask in self.negative),
        )

    def rank(
        self, policy: Policy, primary: FloatArray, reviewer: FloatArray
    ) -> tuple[float, float, float, float]:
        """Prefer the lower language recall, then pooled recall, lower FPR and fewer reviews."""
        recall, fpr = self.measures(policy.blocks(primary, reviewer))
        if max(fpr) > self.cap:
            return (float("inf"),) * 4
        return -min(recall[1:]), -recall[0], max(fpr), float(policy.reviewed(primary).mean())

    def cascade(
        self, primary: FloatArray, reviewer: FloatArray, cutoff: float, margins: Sequence[float]
    ) -> Policy | None:
        """Search observed reviewer score plateaus inside candidate review bands."""
        best: Policy | None = None
        best_rank = (float("inf"),) * 4
        for margin in margins:
            routed = Policy(cutoff, margin).reviewed(primary)
            if not routed.any():
                continue
            for threshold in np.unique(np.append(reviewer[routed], 1.0)):
                candidate = Policy(cutoff, margin, float(threshold))
                rank = self.rank(candidate, primary, reviewer)
                if rank < best_rank:
                    best, best_rank = candidate, rank
        return best
