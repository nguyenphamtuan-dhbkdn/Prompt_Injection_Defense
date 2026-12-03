"""E10 quick regression recomputes bypass rates from per-variant predictions."""

import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def test_e10_quick_two_families(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two actual classical fits compare predeclared ratios with isolated eval variants."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e10_adversarial_training")
    from extended_plotting import read_csv

    with TemporaryDirectory(prefix="pytest_e10_", dir="results") as directory:
        output = runner.run(
            "random_stratified", quick=True, families=("logreg", "rf"), output_root=Path(directory)
        )
        rows = read_csv(output)
        scores = read_csv(Path(directory) / "tables/e10_random_stratified_variant_scores_quick.csv")
        assert {row["model"] for row in rows} == {"logreg", "rf"}
        assert {row["scenario"] for row in rows} >= {
            "ratio_0",
            "ratio_0.1",
            "ratio_0.25",
            "ratio_0.5",
        }
        for row in rows:
            if row["status"] != "completed":
                assert row["bypass_rate"] == ""
                continue
            selected = [
                r for r in scores if all(r[k] == row[k] for k in ("model", "scenario", "technique"))
            ]
            observed = sum(r["bypassed"] == "True" for r in selected) / len(selected)
            assert float(row["bypass_rate"]) == pytest.approx(observed)
        meta = json.loads(output.with_suffix(".metadata.json").read_text())
        assert meta["evaluation_seed"] == meta["seed"] + 1
        for scenario, members in meta["training_variant_members"].items():
            if scenario.startswith("held_out_"):
                excluded = scenario.removeprefix("held_out_")
                assert all(row["technique"] != excluded for row in members)
