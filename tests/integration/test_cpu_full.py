"""Check scope isolation, training provenance and portable report output on tiny inputs."""

import csv
import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.provenance import members, split_digest
from pidefense.rng import SimRNG


def test_cpu_training_and_checker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the real SGD-hinge path, verify membership, and reject fixture substitution."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("train_models")
    progress = import_module("check_progress")
    cfg = load_config("configs/data_multisource.yaml")
    corpus = load_corpus(cfg.data, SimRNG.from_config(cfg).generator, fixture=True)
    monkeypatch.setattr(runner, "load_corpus", lambda *a, **kw: corpus)
    with TemporaryDirectory(dir="results") as directory:
        root = Path(directory)
        monkeypatch.setattr(progress, "ROOT", root)
        status = runner.run_model("sgd_hinge", "random_stratified", cpufull=True, output_root=root)
        checkpoint = Path(status["checkpoint"])
        meta = progress.verify_checkpoint(checkpoint)
        with Path(status["training_log"]).open(newline="") as handle:
            assert len(list(csv.DictReader(handle))) == 30
        assert meta["compute_budget"]["scope"] == "cpufull"
        assert meta["compute_budget"]["train_used"] == len(corpus.splits.train)
        assert meta["compute_budget"]["val_used"] == len(corpus.splits.val)
        assert not (root / "models/random_stratified/overnight").exists()
        with pytest.raises(ValueError, match="config or log mismatch"):
            progress.training(
                "random_stratified",
                "sgd_hinge",
                split_digest(corpus.splits),
                members(corpus.splits),
            )
        (checkpoint / "model.joblib").write_bytes(b"corrupt")
        with pytest.raises(ValueError, match="hash mismatch"):
            progress.verify_checkpoint(checkpoint)


def test_report_suffix_and_gpu_budgets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Check pilot/full budgets and ensure a generated CPU report preserves prior artifacts."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = import_module("report")
    runner = import_module("train_models")
    for kind in runner.ENCODERS:
        _, settings, train, val = runner.training_plan(kind, "pilot")
        assert (settings["epochs"], train, val) == (1, 2000, 256)
        _, settings, train, val = runner.training_plan(kind, "full")
        assert (settings["epochs"], train, val) == (3, 0, 0)
        assert settings["mixed_precision"]
    with TemporaryDirectory(dir="results") as directory:
        root = Path(directory)
        tables = root / "tables"
        tables.mkdir()
        legacy = tables / "report_data.json"
        legacy.write_text("{}", encoding="utf-8")
        report.build_report(root, root / "report_cpufull.md", "_cpufull")
        assert legacy.read_text() == "{}"
        assert (tables / "m15_findings_cpufull.json").is_file()
        assert json.loads((tables / "report_data_cpufull.json").read_text(encoding="utf-8"))
