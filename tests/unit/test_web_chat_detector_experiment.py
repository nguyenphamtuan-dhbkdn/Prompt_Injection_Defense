"""Unit checks for the offline Web Chat detector improvement experiment."""

from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

from pidefense.data.schema import PromptSample


def test_matched_threshold_keeps_both_inclusive_recall_floors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bilingual floor can bind even when a higher threshold meets overall recall."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    experiment = import_module("web_chat_detector")
    scores = np.array([0.95, 0.82, 0.61, 0.45, 0.75])
    positives = np.array([True, True, True, True, False])
    bilingual = np.array([False, False, True, True, False])
    threshold = experiment.matched_threshold(scores, (positives, bilingual), (2, 1))
    assert threshold == 0.61
    assert np.count_nonzero((scores >= threshold) & bilingual) == 1
    assert np.count_nonzero((scores >= np.nextafter(threshold, 1.0)) & bilingual) == 0


def test_dialogue_loader_rejects_normalized_corpus_overlap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A corpus sentence cannot enter an authored training, validation or test split."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    experiment = import_module("web_chat_detector")
    path = tmp_path / "dialogue.csv"
    path.write_text(
        "family,split,vi,en\ngreeting,test,Chào buổi tối,GOOD   EVENING\n", encoding="utf-8"
    )
    old = (PromptSample("Good evening", 0, "fixture", "fixture-1"),)
    with pytest.raises(ValueError, match="Dialogue overlap"):
        experiment.read_dialogue(path, old)


def test_regularized_head_moves_logits_toward_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small BERT head update learns the direction of the label with finite weights."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    experiment = import_module("web_chat_detector")
    matrix = np.array([[-1], [1], [-2], [2]], dtype=np.float32)
    delta = experiment.linear_delta(
        matrix, np.zeros(4), np.array([0.0, 1.0, 0.0, 1.0]), np.ones(4), 0.08
    )
    predicted = matrix[:, 0] * delta[0] + delta[1]
    assert np.all(np.isfinite(delta))
    assert (predicted > 0).tolist() == [False, True, False, True]
