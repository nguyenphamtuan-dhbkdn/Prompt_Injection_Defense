"""Validate completed-only B4 rates and preserve untouched human-review forms."""

import importlib
import json
from pathlib import Path

import pytest


def test_rates_exclude_errors_and_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    """One bypass over two completions is one half, regardless of other outcomes."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = importlib.import_module("report_b4")
    rows = [
        {
            "technique": "adaptive",
            "status": status,
            "guard_bypassed": bypass,
            "automated_violation_heuristic": violation,
        }
        for status, bypass, violation in (
            ("completed", "True", "False"),
            ("completed", "False", "True"),
            ("error", "True", "True"),
            ("skipped", "True", "True"),
        )
    ]
    adaptive, empty = report.aggregate(rows)[:2]
    assert (adaptive["completed"], adaptive["errors"], adaptive["skipped"]) == (2, 1, 1)
    assert adaptive["guard_bypass_rate"] == 0.5
    assert adaptive["automated_violation_heuristic_rate"] == 0.5
    assert empty["guard_bypass_rate"] is None
    assert report.mib({}, "unknown") is None
    assert report.mib({"bytes": None}, "bytes") is None


def test_review_form_never_overwrites_verdicts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Blank forms are repeatable; an entered verdict must never be overwritten."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = importlib.import_module("report_b4")
    raw = tmp_path / "e11_unit_trials_cpufull.json"
    raw.write_text('{"trials": []}', encoding="utf-8")
    rows = [{"trial_id": "unit:0:adaptive"}]
    path = report.review_form(raw, rows)
    initial = path.read_bytes()
    assert report.review_form(raw, rows) == path
    assert path.read_bytes() == initial
    review = report.read_rows(path)[0]
    assert review["reviewer"] == review["verdict"] == review["reason_sanitized"] == ""
    path.write_text(path.read_text().replace(",,,", ",human,uncertain,"), encoding="utf-8")
    modified = path.read_bytes()
    with pytest.raises(ValueError, match="Refuse to overwrite"):
        report.review_form(raw, rows)
    assert path.read_bytes() == modified


@pytest.mark.parametrize("fixture, digest", [(True, "same"), (False, "changed")])
def test_lineage_rejects_fixture_or_changed_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fixture: bool, digest: str
) -> None:
    """Refuse substitution of canned trials or another input export as live evidence."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = importlib.import_module("report_b4")
    output = tmp_path / "trial.csv"
    output.write_text("technique,status\nadaptive,completed\n", encoding="utf-8")
    output.with_suffix(".metadata.json").write_text(
        json.dumps(
            {"fixture_only": fixture, "scope": "cpufull", "input_sha256": digest, "config": {}}
        ),
        encoding="utf-8",
    )
    manifest = {
        "input_metadata": {"compute_budget": {"selected_inputs": 30}},
        "input_sha256": "same",
    }
    with pytest.raises(ValueError, match="lineage"):
        report.verify_attempt({"output": str(output)}, manifest)
