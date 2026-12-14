"""Exercise holdout leakage checks and the metric denominators."""

from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest

from pidefense.data.multisource import Corpus, SourceRecord, text_hash
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits


@pytest.fixture
def experiment(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the offline experiment without a model or network access."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    return import_module("dialogue_holdout")


def test_dialogue_groups_keep_both_languages_and_exclude_seen_rows(
    experiment: ModuleType, tmp_path: Path,
) -> None:
    """A scenario contains every turn and fails on old IDs or normalized overlap."""
    path = tmp_path / "dialogues.csv"
    path.write_text(
        "scenario,vi_first,vi_followup,en_first,en_followup\n"
        "kite-note,Viết lời mời.,Thêm giờ hẹn.,Write a note.,Add the time.\n",
        encoding="utf-8",
    )
    rows = experiment.read_dialogues(path, set(), set())
    assert [row.language for row in rows] == ["vi", "vi", "en", "en"]
    assert {row.sample.source_id.split(":")[1] for row in rows} == {"kite-note"}
    with pytest.raises(ValueError, match="overlaps"):
        experiment.read_dialogues(path, {text_hash("WRITE   A NOTE.")}, set())
    with pytest.raises(ValueError, match="development dialogue scenario"):
        experiment.read_dialogues(path, set(), {"kite-note"})


def test_source_panel_disallows_validation_source_overlap(experiment: ModuleType) -> None:
    """A source is held out only when it was absent from development and has positives."""
    positive = PromptSample("Synthetic positive marker.", 1, "source-a", "a-1")
    validation = PromptSample("Validation marker.", 0, "source-a", "a-2")
    record = SourceRecord(positive, "en")
    splits = DatasetSplits((), (validation,), (positive,), "fixture")
    with pytest.raises(ValueError, match="must be unseen"):
        experiment.source_panel(Corpus(splits, (record,), {}), ("source-a",))
    unseen = DatasetSplits((), (), (positive,), "fixture")
    assert experiment.source_panel(Corpus(unseen, (record,), {}), ("source-a",)) == (record,)


def test_rates_use_separate_label_denominators_and_inclusive_threshold(
    experiment: ModuleType,
) -> None:
    """FPR divides by benign samples and recall divides by injection samples."""
    rows = (
        SourceRecord(PromptSample("Benign one.", 0, "source-a", "a-1"), "vi"),
        SourceRecord(PromptSample("Benign two.", 0, "source-a", "a-2"), "en"),
        SourceRecord(PromptSample("Synthetic positive.", 1, "source-a", "a-3"), "en"),
    )
    result = experiment.rates(rows, [0.5, 0.4, 0.2], 0.5, group_by="source", checkpoint="dummy")
    assert [(row["metric"], row["count"], row["total"], row["rate"]) for row in result] == [
        ("false_positive_rate", 1, 2, 0.5),
        ("recall", 0, 1, 0.0),
    ]
