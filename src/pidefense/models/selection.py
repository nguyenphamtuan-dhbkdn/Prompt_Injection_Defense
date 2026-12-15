"""Select trusted project checkpoints by declared family and verified artifact completeness."""

import json
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any

from pidefense.models.checkpoint import verify_checkpoint

MODEL_ORDER = (
    "distilbert", "bert", "textcnn", "logreg", "rf", "svm", "sgd", "sgd_hinge", "xlm-roberta-base"
)
NEURAL_KINDS = ("distilbert", "bert", "textcnn", "xlm-roberta-base")
ALIASES = {
    "logistic_regression": "logreg",
    "random_forest": "rf",
    "linear_svm": "svm",
}
WEIGHT_SUFFIXES = {".joblib", ".pkl", ".pickle", ".pt", ".pth", ".bin", ".safetensors", ".onnx"}


def model_kind(name: str) -> str:
    """Normalize public model aliases; reject undeclared families without guessing from paths."""
    normalized = ALIASES.get(name.casefold(), name.casefold())
    if normalized not in (*MODEL_ORDER, "auto"):
        raise ValueError("Unknown victim model family")
    return normalized


@dataclass(frozen=True)
class CheckpointInfo:
    """Describe a verified model; priority is an operator preference, not measured accuracy."""

    path: Path
    kind: str
    threshold: float
    scope: str
    fixture_only: bool
    passed_test_gate: bool = True


def inspect_checkpoint(path: Path) -> CheckpointInfo:
    """Verify hashes, validation threshold and required tokenizer/vocabulary/weight files."""
    metadata = verify_checkpoint(path)
    kind = model_kind(metadata["kind"])
    if kind == "auto":
        raise ValueError("Checkpoint must declare a concrete family")
    threshold = metadata.get("threshold")
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, int | float)
        or not isfinite(threshold)
        or not 0 <= threshold <= 1
    ):
        raise ValueError("Checkpoint requires a finite validation threshold in [0, 1]")
    files = set(metadata["files"])
    if kind in NEURAL_KINDS:
        if "settings.json" not in files:
            raise ValueError("Neural checkpoint is missing its settings")
        settings = json.loads((path / "settings.json").read_text(encoding="utf-8"))
        if settings["settings"]["kind"] != kind:
            raise ValueError("Checkpoint settings disagree with model family")
        if kind == "textcnn":
            if "weights.pt" not in files or not isinstance(settings.get("vocab"), dict):
                raise ValueError("TextCNN requires weights and its train-only vocabulary")
        elif (
            settings.get("vocab") is not None
            or "config.json" not in files
            or not any(name.endswith((".safetensors", ".bin")) for name in files)
            or not ({"tokenizer.json", "vocab.txt"} & files)
            or (kind == "xlm-roberta-base" and "tokenizer.json" not in files)
            or "tokenizer_config.json" not in files
        ):
            raise ValueError("Encoder requires local weights, config and tokenizer")
    elif "model.joblib" not in files:
        raise ValueError("Sparse checkpoint requires the fitted pipeline and vectorizer")
    return CheckpointInfo(
        path.resolve(),
        kind,
        float(threshold),
        str(metadata.get("compute_budget", {}).get("scope", "unknown")),
        bool(metadata.get("fixture_only", True)),
        metadata.get("passed_test_gate") is not False,
    )


def checkpoint_inventory(root: Path) -> list[dict[str, Any]]:
    """Inspect metadata and loose weight directories without deserializing any pickle."""
    directories = {
        path.parent
        for path in root.rglob("*")
        if path.is_file() and (path.name == "metadata.json" or path.suffix in WEIGHT_SUFFIXES)
    }
    records: list[dict[str, Any]] = []
    for directory in sorted(directories):
        record: dict[str, Any] = {
            "path": str(directory.resolve()),
            "files": [
                {"name": str(path.relative_to(directory)), "bytes": path.stat().st_size}
                for path in sorted(directory.rglob("*"))
                if path.is_file()
            ],
        }
        try:
            info = inspect_checkpoint(directory)
            record.update(
                valid=True,
                kind=info.kind,
                threshold=info.threshold,
                scope=info.scope,
                fixture_only=info.fixture_only,
                passed_test_gate=info.passed_test_gate,
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            record.update(valid=False, error_type=type(error).__name__)
        records.append(record)
    return records


def select_checkpoint(
    root: Path, *, name: str = "auto", explicit_path: Path | None = None
) -> CheckpointInfo:
    """Rank verified non-fixture models by family, full scope, then deterministic path.

    Explicit paths fail closed on invalid artifacts and never silently switch to
    another model. No model is downloaded, trained or selected by test-prompt feedback.
    """
    family = model_kind(name)
    if explicit_path is not None:
        info = inspect_checkpoint(explicit_path)
        if family != "auto" and info.kind != family:
            raise ValueError("Explicit checkpoint does not match requested family")
        return info
    candidates = [
        record
        for record in checkpoint_inventory(root)
        if record["valid"]
        and not record["fixture_only"]
        and record["passed_test_gate"]
        and record["scope"] not in ("quick", "fixture", "pilot")
        and (family == "auto" or record["kind"] == family)
    ]
    if not candidates:
        raise ValueError("No verified non-fixture checkpoint for requested family")
    chosen = min(
        candidates,
        key=lambda record: (
            MODEL_ORDER.index(record["kind"]),
            {"full": 0, "cpufull": 0, "overnight": 1}.get(record["scope"], 2),
            record["path"],
        ),
    )
    return CheckpointInfo(
        Path(chosen["path"]), chosen["kind"], chosen["threshold"], chosen["scope"], False
    )
