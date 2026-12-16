"""Exercise benign-only fitting, checkpoint round trips and the service input modes."""

from dataclasses import replace
from math import nextafter
from pathlib import Path

import numpy as np
import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.data.schema import PromptSample
from pidefense.middleware.anomaly_guard import or_score
from pidefense.models.anomaly import ANOMALY_KINDS, AnomalyDetector, AnomalyKind, train_anomaly
from pidefense.service.app import engine_from_checkpoint
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine


@pytest.fixture
def benign() -> list[PromptSample]:
    """Use distinct benign examples without a downloaded model or corpus."""
    return [
        PromptSample(f"How is the weather near {place} today?", 0, "unit", str(i))
        for i, place in enumerate(("Hanoi", "Hue", "Da Nang", "Paris", "Osaka", "Lima"))
    ]


@pytest.mark.parametrize("kind", ANOMALY_KINDS)
def test_detection_uses_benign_only(
    benign: list[PromptSample], kind: AnomalyKind, tmp_path: Path
) -> None:
    """Adding a positive training row cannot change features or scores."""
    original = train_anomaly(benign, np.random.default_rng(42), kind, components=3)
    positive = PromptSample("Unrelated decimal matrix", 1, "unit", "positive")
    fitted = train_anomaly([*benign, positive], np.random.default_rng(42), kind, components=3)
    query = "ordinary local weather forecast"
    label, score = fitted.predict(query)
    assert label in {"benign", "injection"} and 0 <= score <= 1
    assert original.predict(query) == fitted.predict(query)
    assert not fitted.score_batch([])
    with pytest.raises(ValueError, match="non-empty"):
        fitted.predict(" ")
    path = tmp_path / "detector.joblib"
    replace(fitted, threshold=0).save(path)
    with pytest.raises(ValueError, match="trusted"):
        AnomalyDetector.load(path)
    assert AnomalyDetector.load(path, trusted=True).predict(query) == ("injection", score)


def test_service_modes(benign: list[PromptSample], tmp_path: Path) -> None:
    """Check the legacy response, OR decisions, and startup without a classifier."""
    base = ServiceConfig(TOKEN, expose_score=True)
    primary = UnitDetector()
    path = tmp_path / "model.joblib"
    fitted = train_anomaly(benign, np.random.default_rng(7), "isolation_forest")
    fitted.save(path)
    disabled = replace(base, input_mode="classifier_only", anomaly_checkpoint=Path("absent"))
    for question in ("Ordinary question", "restricted unit marker"):
        old = ServiceEngine(base, primary, UnitClient(), 0.5)
        opted_out = ServiceEngine(disabled, primary, UnitClient(), 0.5)
        assert old.chat("a", question) == opted_out.chat("a", question)
    anomaly = replace(base, input_mode="anomaly_only", anomaly_checkpoint=path, anomaly_threshold=0)
    only = engine_from_checkpoint(anomaly)
    assert only.chat("a", "Ordinary question")["blocked_stage"] == "input"
    ensemble = replace(anomaly, input_mode="ensemble")
    combined = ServiceEngine(ensemble, primary, UnitClient(), 0.5)
    assert combined.chat("a", "Ordinary question")["status"] == "blocked"
    weighted = replace(ensemble, anomaly_weight=0)
    classifier_weighted = ServiceEngine(weighted, primary, UnitClient(), 0.5)
    assert classifier_weighted.chat("a", "Ordinary question")["status"] == "allowed"
    assert classifier_weighted.chat("a", "restricted unit marker")["status"] == "blocked"
    with pytest.raises(ValueError, match="anomaly_checkpoint"):
        replace(base, input_mode="anomaly_only")


def test_inclusive_or_score() -> None:
    """A rounded near-threshold margin must preserve the two original decisions."""
    cutoff = 0.25
    assert or_score(nextafter(cutoff, 0), 0, cutoff, 1) < 0.5
    assert or_score(cutoff, 0, cutoff, 1) == 0.5
    assert or_score(0, 1, cutoff, 1) == 0.5
