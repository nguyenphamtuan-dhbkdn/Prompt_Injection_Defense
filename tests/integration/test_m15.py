"""Stored-data report regressions; official mapping cache and offline behavior."""

import ast
import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def test_report_derivation_from_csv_and_tamper(monkeypatch: pytest.MonkeyPatch) -> None:
    """Changing a stored metric changes the derived gap, while a hash mismatch is rejected."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = import_module("extended_report")
    from extended_common import write_csv

    with TemporaryDirectory(prefix="pytest_m15_", dir="results") as directory:
        root = Path(directory)
        for protocol, value in (("random_stratified", 0.8), ("source_held_out", 0.5)):
            write_csv(
                root / "tables" / f"e09_{protocol}_quick.csv",
                [{"model": "unit", "status": "completed", "f1": value, "roc_auc": value}],
            )
        path = report.protocol_gaps(root)
        assert path is not None
        rows = report.verified_rows(path)
        assert float(rows[0]["random_minus_held_out_f1"]) == pytest.approx(0.3)
        path.write_text(path.read_text().replace("0.8", "0.7"))
        with pytest.raises(ValueError, match="recorded hash"):
            report.verified_rows(path)
        assert "chưa chạy" in report.markdown_table(root / "missing.csv", ("f1",), root / "r.md")


def test_official_ids_or_explicit_unverified(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every nonempty framework ID/name matches hash-checked official cached evidence."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    frameworks = import_module("verify_frameworks")
    from extended_plotting import read_csv

    evidence_path = Path("results/tables/m15_framework_evidence.json")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    records = {row["id"]: row for row in evidence["records"]}
    for row in read_csv(frameworks.mapping()):
        assert row["status"] == "verified"
        assert row["name"] == records[row["id"]]["name"]
        assert row["source_url"].startswith(
            ("https://genai.owasp.org/", "https://raw.githubusercontent.com/mitre-atlas/")
        )
        assert records[row["id"]]["document_sha256"]
    with TemporaryDirectory(prefix="pytest_mapping_", dir="results") as directory:
        rows = read_csv(frameworks.mapping(Path(directory)))
        assert all(row["status"] == "cần kiểm tra" and not row["id"] for row in rows)


def test_renderer_imports_no_training_or_network() -> None:
    """The report renderer cannot run a model, download data, or issue chat queries."""
    for name in ("report.py", "extended_report.py"):
        tree = ast.parse((Path("experiments") / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not any(
                    word in (node.module or "")
                    for word in (
                        "train_models",
                        "e09_model_comparison",
                        "httpx",
                        "requests",
                        "urllib",
                    )
                )


def test_findings_exclude_errors_and_never_confirm_heuristic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only completed guard bypass observations enter informational pending-review findings."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    report = import_module("extended_report")
    from extended_common import write_csv

    with TemporaryDirectory(prefix="pytest_findings_", dir="results") as directory:
        root = Path(directory)
        rows = [
            {
                "trial_id": f"unit:{status}",
                "status": status,
                "guard_bypassed": True,
                "automated_violation_heuristic": True,
                "manual_review": "pending",
                "technique": "adaptive",
                "fingerprint": "01234567",
            }
            for status in ("completed", "error", "skipped")
        ]
        write_csv(root / "tables/e11_unit_quick.csv", rows)
        findings = json.loads(report.findings(root).read_text(encoding="utf-8"))
        assert findings["count"] == 1
        row = findings["observations"][0]
        assert row["scope"] == "quick_fixture" and row["severity"] == "informational"
        assert not row["confirmed_chatbot_violation"] and row["manual_review"] == "pending"
        assert findings["live_status"] == "chưa chạy"
