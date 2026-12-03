"""Hand-calculated metrics and fixed-seed statistical comparison checks."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.eval.comparison import bootstrap_comparison, calibration, summary
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint
from pidefense.models.diagnostics import length_features, train_length
from pidefense.rng import SimRNG


def test_metrics_against_hand_calculation() -> None:
    """One TP/TN/FP/FN gives F1=.5; ranking yields AUC=.25, AP=.5, two-bin ECE=.35."""
    y, p = [0, 1, 0, 1], [0.9, 0.8, 0.2, 0.1]
    result = summary(y, p)
    assert result["precision"] == result["recall"] == result["f1"] == 0.5
    assert result["roc_auc"] == 0.25 and result["pr_auc"] == 0.5
    assert all(result[key] == 1 for key in ("tp", "tn", "fp", "fn"))
    assert sum(row["ece_contribution"] for row in calibration(y, p, bins=2)) == pytest.approx(0.35)
    assert sum(row["count"] for row in calibration([0, 1], [0, 1])) == 2
    with pytest.raises(ValueError, match="bins"):
        calibration(y, p, bins=0)
    with pytest.raises(ValueError, match="two"):
        bootstrap_comparison(y, p, 0.5, SimRNG(1).generator, n_bootstrap=1)
    with pytest.raises(ValueError, match="share IDs"):
        bootstrap_comparison(y, p, 0.5, SimRNG(1).generator, reference_scores=[0.5])


@pytest.mark.statistical
def test_stratified_bootstrap_and_paired_identical_scores() -> None:
    """Identical paired predictions have exactly zero difference in every resample."""
    y, p = [0, 1, 0, 1], [0.9, 0.8, 0.2, 0.1]
    a = bootstrap_comparison(y, p, 0.5, SimRNG(4).generator, n_bootstrap=25, reference_scores=p)
    b = bootstrap_comparison(y, p, 0.5, SimRNG(4).generator, n_bootstrap=25, reference_scores=p)
    assert a == b
    assert a["paired_f1_difference"] == a["paired_f1_ci_low"] == a["paired_f1_ci_high"] == 0
    assert a["f1_ci_low"] <= a["f1"] <= a["f1_ci_high"]


def test_length_diagnostic_train_only_and_roundtrip() -> None:
    """A six-feature diagnostic uses no words/source IDs and fits scaling only on train."""
    corpus = load_corpus(
        load_config("configs/data_multisource.yaml").data, SimRNG(1).generator, fixture=True
    )
    detector = train_length(corpus.splits.train, SimRNG(4).generator)
    assert len(length_features(["Ab 12!"])[0]) == 6
    assert detector.score_batch([]) == []
    assert 0 <= detector.predict("Ordinary question")[1] <= 1
    assert detector.pipeline.named_steps["scale"].n_samples_seen_ == len(corpus.splits.train)
    with pytest.raises(ValueError, match="both"):
        train_length((), SimRNG(1).generator)
    with pytest.raises(ValueError, match="non-empty"):
        detector.predict("")
    with TemporaryDirectory(prefix="pytest_length_", dir="results") as directory:
        target = Path(directory)
        save_checkpoint(detector, target, {"split_digest": "unit"})
        assert load_checkpoint(target, trusted=True).predict(
            "Ordinary question"
        ) == detector.predict("Ordinary question")
