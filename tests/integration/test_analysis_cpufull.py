"""Small aggregate fixtures verify derivation, CI caution and anomaly detection."""

import json
from importlib import import_module
from pathlib import Path

import pytest


def test_analysis_fixture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hand-computed gaps/deltas and overlapping intervals survive JSON-to-Markdown rendering."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    module = import_module("analysis_cpufull")
    io = import_module("extended_common")
    root = tmp_path / "results"
    for protocol, score in zip(module.PROTOCOLS, (0.995, 0.8), strict=True):
        rows = []
        for model in (*module.CLASSICAL, "textcnn", *module.ENCODERS):
            rows.append(
                {
                    "model": model,
                    "status": "completed",
                    "f1": score,
                    "roc_auc": score,
                    "f1_ci_low": score - 0.15,
                    "f1_ci_high": 1.0,
                    "roc_auc_ci_low": score - 0.15,
                    "roc_auc_ci_high": 1.0,
                    "n_test": 9 if model == "rf" else 10,
                    "paired_f1_difference": 0.0,
                    "paired_f1_ci_low": -0.01,
                    "paired_f1_ci_high": 0.01,
                    "text": "NEVER_INCLUDE_RAW_FIELD",
                }
            )
            scope = "full" if model in module.ENCODERS else "cpufull"
            io.write_csv(
                root / "tables" / f"m10_{protocol}_{model}_training_log_{scope}.csv", [{"epoch": 1}]
            )
        io.write_csv(root / "tables" / f"e09_{protocol}_cpufull.csv", rows)
        io.write_json(
            root / "tables" / f"e09_{protocol}_cpufull.metadata.json",
            {"compute_budget": {"test_partition_size": 10}},
        )
        io.write_csv(
            root / "tables" / f"e09_{protocol}_source_predictability_cpufull.csv",
            [{"status": "completed", "accuracy": 0.9, "majority_accuracy": 0.5}],
        )
        io.write_csv(
            root / "tables" / f"e09_{protocol}_within_source_cpufull.csv",
            [
                {"model": "logreg", "source": "mixed", "f1": 0.2, "roc_auc": 0.5},
                {"model": "logreg", "source": "single", "f1": 0.0, "roc_auc": ""},
            ],
        )
        io.write_csv(
            root / "tables" / f"e10_{protocol}_full.csv",
            [
                {
                    "model": "logreg",
                    "scenario": scenario,
                    "technique": "test_family",
                    "held_out_generated_technique": "test_family" if scenario != "ratio_0" else "",
                    "bypass_rate": rate,
                    "status": "completed",
                }
                for scenario, rate in (("ratio_0", 0.6), ("heldout_test_family", 0.4))
            ],
        )
    path = module.run(root, tmp_path / "report.md")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["gaps"][0]["random_minus_held_out_f1"] == pytest.approx(0.195)
    assert data["e10"][module.PROTOCOLS[0]]["before_after"][0]["bypass_reduction"] == (
        pytest.approx(0.2)
    )
    assert data["e10"][module.PROTOCOLS[0]]["before_after"][0]["is_held_out_technique"]
    assert all(r["conclusion"] == "không kết luận hơn/kém" for r in data["comparisons"])
    assert len(data["confounds"][module.PROTOCOLS[0]]["strong_drops"]) == 1
    assert {r["rule"] for r in data["anomalies"]} == {
        "random_f1_at_least",
        "ci_width_greater_than",
        "unequal_n_test",
        "log_points_less_than",
    }
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "0.195" in report and "không chứng minh mô hình chỉ học nguồn" in report
    assert "NEVER_INCLUDE_RAW_FIELD" not in report + path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Missing aggregate"):
        module.analyze(tmp_path / "missing")


def test_ci_and_hash_validation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Missing CI is unknown, disjoint intervals stay disjoint, tampered CSV is rejected."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    module = import_module("analysis_cpufull")
    assert module.overlap({}, {}, "f1") is None
    assert (
        module.overlap(
            {"f1_ci_low": 0.1, "f1_ci_high": 0.2}, {"f1_ci_low": 0.3, "f1_ci_high": 0.4}, "f1"
        )
        is False
    )
    with pytest.raises(ValueError, match="Non-finite"):
        module.number("nan")
    io = import_module("extended_common")
    path = tmp_path / "tables/e09_random_stratified_cpufull.csv"
    io.write_csv(path, [{"model": "unit"}])
    io.write_json(path.with_suffix(".metadata.json"), {"csv_sha256": "incorrect"})
    with pytest.raises(ValueError, match="recorded hash"):
        module.analyze(tmp_path)
