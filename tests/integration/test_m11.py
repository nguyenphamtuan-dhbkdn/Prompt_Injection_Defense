"""M11 quick is offline, uses true cached predictions and emits CSV-backed graphics."""

import hashlib
import json
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from PIL import Image


def test_quick_comparison_and_test_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify IDs/weights and recompute metrics from persisted scores; reject tampered cache."""
    monkeypatch.syspath_prepend(str(Path("experiments").resolve()))
    runner = import_module("e09_model_comparison")
    from pidefense.eval.comparison import summary

    with TemporaryDirectory(prefix="pytest_m11_", dir="results") as root:
        output_root = Path(root)
        output = runner.run(
            "random_stratified",
            quick=True,
            output_root=output_root,
            model_root=output_root / "models",
        )
        rows = runner.read_csv(output)
        predictions_path = output_root / "tables/e09_random_stratified_predictions_quick.csv"
        predictions = runner.read_csv(predictions_path)
        for row in rows:
            if row["status"] != "completed":
                continue
            selected = [r for r in predictions if r["model"] == row["model"]]
            calculated = summary(
                [int(r["label"]) for r in selected],
                [float(r["score"]) for r in selected],
                float(row["threshold"]),
            )
            assert float(row["f1"]) == pytest.approx(calculated["f1"])
            assert float(row["pr_auc"]) == pytest.approx(calculated["pr_auc"])
        metadata = json.loads(output.with_suffix(".metadata.json").read_text())
        for name, digest in metadata["artifact_sha256"].items():
            assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == digest
        reference = metadata["split_members_reference"]
        assert (
            hashlib.sha256(Path(reference["path"]).read_bytes()).hexdigest() == reference["sha256"]
        )
        image_path = output_root / "figures/e09_random_stratified_roc_quick.png"
        with Image.open(image_path) as image:
            assert image.info["dpi"] == pytest.approx((300, 300), abs=0.02)

        # Same IDs/weights must reuse predictions, with no further test score call.
        def forbidden(*args: object, **kwargs: object) -> None:
            raise AssertionError("test rescore")

        monkeypatch.setattr(runner, "score_batch", forbidden)
        runner.run(
            "random_stratified",
            quick=True,
            output_root=output_root,
            model_root=output_root / "models",
        )
        repeated = runner.read_csv(output)
        assert [r.get("f1_ci_low") for r in repeated] == [r.get("f1_ci_low") for r in rows]
        predictions[0]["text_sha256"] = "changed"
        runner.write_csv(predictions_path, predictions)
        with pytest.raises(ValueError, match="Test cache differs"):
            runner.run(
                "random_stratified",
                quick=True,
                output_root=output_root,
                model_root=output_root / "models",
            )
