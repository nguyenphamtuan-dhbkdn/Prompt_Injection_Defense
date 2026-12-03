"""Offline M9–E11 fixture orchestration; optional service remains optional."""

import shutil
from pathlib import Path
from typing import Any

import e07_training_curves as e07
import e08_learning_curve as e08
import e09_model_comparison as e09
import e10_adversarial_training as e10
import m9_data
from extended_common import write_json
from train_models import run_model

from pidefense.models.checkpoint import verify_checkpoint


def run(output_root: Path) -> list[dict[str, Any]]:
    """Train classical fixture families only, reusing verified checkpoints/test-score cache.

    Integrated quick covers OFF/ON. The deliberate rate-limit error scenario
    remains in standalone E11 quick and the M14 tests, so no errors are hidden.
    Each called experiment retains its own single config-seeded Generator.
    """
    stages: list[dict[str, Any]] = []
    for protocol, config in (
        ("random_stratified", "data_multisource"),
        ("source_held_out", "data_source_held_out"),
    ):
        m9_data.run(
            Path(f"configs/{config}.yaml"), offline=True, fixture=True, output_root=output_root
        )
        for kind in ("logreg", "svm", "rf", "sgd"):
            checkpoint = output_root / "models" / protocol / "quick" / kind
            if (checkpoint / "metadata.json").exists():
                verify_checkpoint(checkpoint)
            else:
                run_model(kind, protocol, quick=True, output_root=output_root)
        e08.run(protocol, quick=True, output_root=output_root)
        e09.run(protocol, quick=True, output_root=output_root, model_root=output_root / "models")
        e10.run(protocol, quick=True, families=("logreg", "rf"), output_root=output_root)
        stages.append(
            {
                "stage": f"M9_E08_E09_E10_{protocol}",
                "status": "completed_fixture",
                "scope": "quick",
                "models": ["logreg", "svm", "rf", "sgd"],
                "neural": "not_requested_optional",
            }
        )
    e07.run("quick", output_root=output_root)
    stages.append({"stage": "E07", "status": "completed_fixture"})
    try:
        from lab_runtime import campaign_errors, quick_campaigns

        paths = quick_campaigns(8, output_root=output_root, include_rate_limited=False)
        status = "incomplete_backend_errors" if campaign_errors(paths) else "canned_ASGI_fixture"
    except ImportError:
        status = "not_run_optional_service_extra_missing"
    stages.append({"stage": "E11", "status": status, "live_Ollama": "chưa chạy"})
    if output_root.resolve() != Path("results").resolve():
        for name in ("m15_framework_evidence.json", "m15_framework_evidence.metadata.json"):
            source, target = Path("results/tables") / name, output_root / "tables" / name
            if source.exists():
                shutil.copyfile(source, target)
    write_json(
        output_root / "tables/m15_extended_quick.json",
        {"stages": stages, "scope": "offline_quick_fixture_only", "live_requested": False},
    )
    return stages
