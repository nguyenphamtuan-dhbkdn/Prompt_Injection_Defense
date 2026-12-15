"""Integrity-checked local checkpoints; pickle requires explicit trust."""

import json
from pathlib import Path
from typing import Any, cast

import joblib  # type: ignore[import-untyped]

from pidefense.models.diagnostics import LengthDetector
from pidefense.models.extended import SparseDetector
from pidefense.models.neural import NeuralDetector, cnn_network, torch_backend
from pidefense.models.registry import Detector
from pidefense.provenance import sha256


def save_checkpoint(detector: Detector, directory: Path, metadata: dict[str, Any]) -> None:
    """Save weights/settings and a SHA-256 manifest; never include training examples."""
    directory.mkdir(parents=True, exist_ok=True)
    if isinstance(detector, SparseDetector | LengthDetector):
        joblib.dump(detector, directory / "model.joblib")
        kind = detector.kind if isinstance(detector, SparseDetector) else "length"
    elif isinstance(detector, NeuralDetector):
        kind = detector.settings["kind"]
        (directory / "settings.json").write_text(
            json.dumps(
                {
                    "settings": detector.settings,
                    "vocab": detector.vocab,
                    "random_state": detector.random_state,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        if detector.vocab is not None:
            torch_backend().save(detector.model.state_dict(), directory / "weights.pt")
        else:
            detector.model.save_pretrained(str(directory), safe_serialization=True)
            detector.tokenizer.save_pretrained(str(directory))
    else:
        raise ValueError("Unsupported extended checkpoint detector")
    metadata = {
        **metadata,
        "kind": kind,
        "files": {
            p.relative_to(directory).as_posix(): sha256(p)
            for p in directory.rglob("*")
            if p.is_file() and p.name != "metadata.json"
        },
    }
    (directory / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8"
    )


def verify_checkpoint(
    directory: Path,
    *,
    expected_split: str | None = None,
    expected_data_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Require matching weight hashes, split identity and (when supplied) data config."""
    metadata = cast(
        dict[str, Any], json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    )
    if not metadata.get("files"):
        raise ValueError("Checkpoint has no artifact manifest")
    for name, digest in metadata["files"].items():
        path = (directory / name).resolve()
        if (
            not path.is_relative_to(directory.resolve())
            or not path.is_file()
            or sha256(path) != digest
        ):
            raise ValueError("Checkpoint artifact hash mismatch")
    if expected_split is not None and metadata["split_digest"] != expected_split:
        raise ValueError("Checkpoint split mismatch")
    if expected_data_config is not None:
        expected = json.loads(json.dumps(expected_data_config, default=str))
        actual = dict(metadata["config"]["data"])
        for value in (expected, actual):
            if isinstance(value.get("benign_corpus_path"), str):
                value["benign_corpus_path"] = value["benign_corpus_path"].replace("\\", "/")
        if actual != expected:
            raise ValueError("Checkpoint data config mismatch")
    return metadata


def load_checkpoint(
    directory: Path, *, trusted: bool = False, expected_split: str | None = None
) -> Detector:
    """Verify before load; hashes do not make an untrusted pickle safe."""
    metadata = verify_checkpoint(directory, expected_split=expected_split)
    if metadata["kind"] in ("logreg", "svm", "rf", "sgd", "sgd_hinge", "length"):
        if not trusted:
            raise ValueError("Pickle checkpoint requires trusted=True")
        return cast(Detector, joblib.load(directory / "model.joblib"))
    settings = json.loads((directory / "settings.json").read_text(encoding="utf-8"))
    if settings["vocab"] is not None:
        model = cnn_network(len(settings["vocab"]) + 2, settings["settings"])
        model.load_state_dict(
            torch_backend().load(directory / "weights.pt", map_location="cpu", weights_only=True)
        )
        return NeuralDetector(
            model, settings["settings"], settings["random_state"], settings["vocab"]
        )
    try:
        from importlib import import_module

        hf = import_module("transformers")
    except ImportError:
        raise ImportError("Install optional transformer extra") from None
    model = hf.AutoModelForSequenceClassification.from_pretrained(
        str(directory), local_files_only=True, attn_implementation="eager"
    )
    tokenizer = hf.AutoTokenizer.from_pretrained(
        str(directory), local_files_only=True,
        use_fast=settings["settings"].get("use_fast_tokenizer", True),
    )
    return NeuralDetector(
        model, settings["settings"], settings["random_state"], tokenizer=tokenizer
    )
