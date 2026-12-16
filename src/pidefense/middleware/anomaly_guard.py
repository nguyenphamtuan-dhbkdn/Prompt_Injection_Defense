"""Use a validation-calibrated novelty model alone or with the supervised guard."""

from math import nextafter
from typing import Literal

from pidefense.middleware.classifier_guard import CascadeGuard, ClassifierGuard, GuardDecision
from pidefense.models.anomaly import AnomalyDetector

InputMode = Literal["classifier_only", "anomaly_only", "ensemble"]


class AnomalyGuard(ClassifierGuard):
    """Apply the saved anomaly threshold unless a local override is supplied."""

    def __init__(self, detector: AnomalyDetector, threshold: float | None = None) -> None:
        """Use the checkpoint's validation operating point by default."""
        super().__init__(detector, detector.threshold if threshold is None else threshold)


def or_score(first: float, second: float, first_cutoff: float, second_cutoff: float) -> float:
    """Rank by maximum centered margin, reproducing the inclusive OR decision at 0.5."""
    margin = max(first - first_cutoff, second - second_cutoff)
    score = 0.5 + margin / 2
    return nextafter(0.5, 0) if margin < 0 and score == 0.5 else score


class AnomalyEnsemble:
    """Block on either guard by default, or use a weighted score with a separate cutoff."""

    def __init__(
        self,
        classifier: ClassifierGuard,
        anomaly: AnomalyGuard,
        *,
        anomaly_weight: float | None = None,
        threshold: float = 0.5,
    ) -> None:
        """Store validated combination settings; weight is the anomaly model's share."""
        if not 0 <= threshold <= 1 or (
            anomaly_weight is not None and not 0 <= anomaly_weight <= 1
        ):
            raise ValueError("Ensemble threshold and weight must be in [0, 1]")
        self.classifier = classifier
        self.anomaly = anomaly
        self.anomaly_weight = anomaly_weight
        self.threshold = threshold

    def check(self, text: str) -> GuardDecision:
        """Combine both scores, using the reviewer cutoff if the classifier cascades."""
        primary = self.classifier.check(text)
        novelty = self.anomaly.check(text)
        if self.anomaly_weight is not None:
            score = (1 - self.anomaly_weight) * primary.score + self.anomaly_weight * novelty.score
            blocked = score >= self.threshold
        else:
            # A cascade's reviewer may have a different threshold from its primary.
            cutoff = self.classifier.threshold
            if primary.reviewed and isinstance(self.classifier, CascadeGuard):
                cutoff = self.classifier.reviewer.threshold
            score = or_score(primary.score, novelty.score, cutoff, self.anomaly.threshold)
            blocked = primary.label == "injection" or novelty.label == "injection"
        return GuardDecision("injection" if blocked else "benign", score)
