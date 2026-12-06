"""Ensure the weight-free attacker bundle can record source provenance without Git."""

import importlib
from pathlib import Path

import pytest


def test_e11_archive_metadata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Use the existing archive marker while retaining hashes of copied runner code."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = importlib.import_module("e11_blackbox_lab")
    monkeypatch.chdir(tmp_path)
    Path(".archive-commit").write_text("a" * 40, encoding="ascii")
    Path("experiments").mkdir()
    for name in ("lab_runtime.py", "export_lab_inputs.py"):
        Path("experiments", name).write_text("# local bundle fixture\n", encoding="utf-8")
    csv_path = Path("input.csv")
    csv_path.write_text("label,text\n", encoding="utf-8")
    metadata = runner.campaign_metadata(
        {"tag": "archive", "url": "http://192.168.56.2:8000"},
        7,
        False,
        8,
        [{"source_id": "fixture", "text": "local evaluation fixture"}],
        csv_path,
        [],
        "cpufull",
        "run",
    )
    assert metadata["git_commit"] == "a" * 40
    assert metadata["git_dirty"] is None
    assert metadata["source_format"] == "git archive"
    assert metadata["source_sha256"]
