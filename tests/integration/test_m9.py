"""M9 real offline fixture: computed aggregates, CSV-backed figures and provenance."""

import csv
import hashlib
import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from PIL import Image


def test_m9_stats_and_held_out_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Recompute counts/lengths from source fixture and validate artifact hashes/DPI."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("m9_data")
    fixture = [
        json.loads(line)
        for line in Path("data/raw/m9_fixture.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    with TemporaryDirectory(prefix="pytest_m9_", dir="results") as directory:
        output_root = Path(directory)
        for config in ("data_multisource", "data_source_held_out"):
            output = runner.run(
                Path(f"configs/{config}.yaml"), fixture=True, output_root=output_root
            )
            assert output.stem.endswith("_fixture")
            metadata = json.loads(output.with_suffix(".metadata.json").read_text(encoding="utf-8"))
            assert metadata["fixture_only"]
            assert metadata["seed"] == metadata["config"]["seed"]
            assert metadata["git_commit"] and metadata["versions"]["datasets"]
            for name, sha in metadata["artifact_sha256"].items():
                assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == sha
            with output.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            if config == "data_multisource":
                golden = Path("results/tables/data_stats_fixture.csv")
                assert output.read_bytes() == golden.read_bytes()
            for group in (row for row in rows if row["split"] == "all"):
                language_map = {"English": "en", "Vietnamese": "vi", "Mixed": "mixed"}
                members = [
                    row
                    for row in fixture
                    if row["source"] == group["source"]
                    and row["label"] == int(group["label"])
                    and language_map.get(row["language"], row["language"]) == group["language"]
                ]
                assert int(group["count"]) == len(members)
                assert float(group["mean_chars"]) == pytest.approx(
                    sum(len(row["text"]) for row in members) / len(members)
                )
            assert sum(int(row["count"]) for row in rows if row["split"] == "all") == len(fixture)
            suffix = output.stem.removeprefix("data_stats")
            hist_path = output_root / "tables" / f"data_length_histogram{suffix}.csv"
            with hist_path.open(encoding="utf-8", newline="") as handle:
                histogram = list(csv.DictReader(handle))
            assert sum(int(row["count"]) for row in histogram) == len(fixture)
            assert not any(
                "text" in row or "response" in row
                for split in metadata["splits"].values()
                for row in split
            )
            for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
                assert {r["normalized_sha256"] for r in metadata["splits"][a]}.isdisjoint(
                    r["normalized_sha256"] for r in metadata["splits"][b]
                )
            image_path = output_root / "figures" / f"data_length_distribution{suffix}.png"
            with Image.open(image_path) as image:
                assert image.info["dpi"] == pytest.approx((300, 300), abs=0.02)
            assert image_path.with_suffix(".pdf").read_bytes().startswith(b"%PDF")
            if config == "data_source_held_out":
                held = set(metadata["config"]["data"]["held_out_sources"])
                assert {r["source"] for r in metadata["splits"]["test"]} == held
                assert not held & {r["source"] for r in metadata["splits"]["train"]}
        assert not (output_root / "tables/data_stats.csv").exists()


def test_m9_minimum_size_does_not_publish_fixture_as_full(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small cache cannot create scientific outputs under the full filename."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("m9_data")
    from pidefense.config import load_config
    from pidefense.data.multisource import load_corpus
    from pidefense.rng import SimRNG

    corpus = load_corpus(
        load_config("configs/data_multisource.yaml").data, SimRNG(1).generator, fixture=True
    )
    monkeypatch.setattr(runner, "load_corpus", lambda *args, **kwargs: corpus)
    with TemporaryDirectory(prefix="pytest_m9_", dir="results") as directory:
        with pytest.raises(ValueError, match="30,000"):
            runner.run(output_root=Path(directory))
        assert not (Path(directory) / "tables/data_stats.csv").exists()
