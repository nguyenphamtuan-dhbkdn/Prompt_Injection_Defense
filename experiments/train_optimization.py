"""Fit weighted PI-DEFENSE models using the audited v2 development artifact only."""

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from importlib import import_module
from pathlib import Path
from typing import Any, cast

import numpy as np
import yaml
from extended_common import write_csv
from numpy.random import Generator
from numpy.typing import NDArray
from optimization_baseline import MODELS, read_csv, verify_artifact
from prepare_optimization_benign import OUTPUT
from prepare_optimization_split import DEVELOPMENT, METADATA
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from pidefense.data.multisource import SourceRecord
from pidefense.data.schema import Label, PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.models.checkpoint import save_checkpoint, verify_checkpoint
from pidefense.models.extended import SparseDetector, train_sparse
from pidefense.models.neural import NeuralDetector, TorchValue, torch_backend, train_neural
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.rng import SimRNG

CONFIG = Path("configs/optimization_training.yaml")
MODELS_DIR = OUTPUT / "models"
SCORES_DIR = OUTPUT / "validation"
ENCODERS = ("bert", "distilbert")


def development() -> tuple[dict[str, Any], list[SourceRecord], list[SourceRecord]]:
    """Verify the v2 artifact before exposing train and validation to model code."""
    info = json.loads(METADATA.read_text(encoding="utf-8"))
    verify_artifact(DEVELOPMENT, info["artifact_sha256"])
    groups: dict[str, list[SourceRecord]] = {"train": [], "val": []}
    for row in read_csv(DEVELOPMENT):
        label = cast(Label, int(row["label"]))
        sample = PromptSample(row["text"], label, row["source"], row["source_id"])
        groups[row["split"]].append(SourceRecord(sample, row["lang"]))
    if any({record.sample.label for record in part} != {0, 1} for part in groups.values()):
        raise ValueError("Both development partitions require both labels")
    return info, groups["train"], groups["val"]


def encoder_budget(rows: Sequence[SourceRecord], limit: int, rng: Generator) -> list[SourceRecord]:
    """Keep all new benign examples and a seeded per-label sample of legacy training rows."""
    legacy_sources = {"neuralchemy", "dolly"}
    selected = [row for row in rows if row.sample.source not in legacy_sources]
    for label in (0, 1):
        candidates = [
            row for row in rows if row.sample.source in legacy_sources and row.sample.label == label
        ]
        selected.extend(candidates[int(i)] for i in rng.permutation(len(candidates))[:limit])
    return selected


def extract_features(
    detector: NeuralDetector, rows: Sequence[SourceRecord], *, layer: TorchValue = None
) -> NDArray[np.float32]:
    """Capture the input of the actual final linear layer with encoder dropout disabled."""
    torch = torch_backend()
    batch_size = detector.settings["batch_size"]
    order = sorted(range(len(rows)), key=lambda i: len(rows[i].sample.text))
    linear = detector.model.classifier if layer is None else layer
    width = linear.in_features
    matrix = np.empty((len(rows), width), dtype=np.float32)
    activations: list[NDArray[np.float32]] = []

    def capture(_module: object, inputs: tuple[Any, ...]) -> None:
        activations.append(cast(NDArray[np.float32], inputs[0].float().cpu().numpy()))

    detector.model.eval()
    hook = linear.register_forward_pre_hook(capture)
    try:
        with torch.inference_mode():
            for start in range(0, len(rows), batch_size):
                indices = order[start : start + batch_size]
                detector.logits(detector.encode([rows[i].sample.text for i in indices]))
                matrix[indices] = activations.pop()
    finally:
        hook.remove()
    return matrix


def train_head(
    kind: str,
    settings: dict[str, Any],
    rows: Sequence[SourceRecord],
    validation: Sequence[SourceRecord],
    rng: Generator,
) -> tuple[NeuralDetector, list[float], dict[str, Any]]:
    """Fit class-balanced L2 logistic regression on frozen, pinned base encoder features."""
    torch = torch_backend()
    try:
        hf = import_module("transformers")
    except ImportError:
        raise ImportError("Install the pinned transformer extra to fit encoder heads") from None
    seed = int(rng.integers(0, 2**31 - 1))
    kwargs = {
        "revision": settings["revision"],
        "local_files_only": True,
        "cache_dir": "data/raw/transformer_cache",
    }
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed)
        tokenizer = hf.AutoTokenizer.from_pretrained(settings["model_id"], **kwargs)
        model = hf.AutoModelForSequenceClassification.from_pretrained(
            settings["model_id"],
            **kwargs,
            num_labels=2,
            attn_implementation="eager",
            use_safetensors=True,
        )
    detector = NeuralDetector(model, settings, seed, tokenizer=tokenizer)
    previous_threads = torch.get_num_threads()
    torch.set_num_threads(settings["threads"])
    try:
        print(f"{kind}: extracting {len(rows)} train rows", flush=True)
        x = extract_features(detector, rows)
        estimator = LogisticRegression(
            C=settings["l2_c"],
            max_iter=1000,
            solver="lbfgs",
            class_weight="balanced",
            random_state=seed,
        )
        estimator.fit(x, [row.sample.label for row in rows])
        with torch.no_grad():
            model.classifier.weight[0].zero_()
            model.classifier.bias[0].zero_()
            model.classifier.weight[1].copy_(torch.from_numpy(estimator.coef_[0]))
            model.classifier.bias[1].fill_(float(estimator.intercept_[0]))
        print(f"{kind}: extracting {len(validation)} validation rows", flush=True)
        v = extract_features(detector, validation)
        with torch.inference_mode():
            scores = torch.softmax(model.classifier(torch.from_numpy(v)), dim=1)[:, 1].tolist()
        sample = min(32, len(validation))
        direct = detector.score_batch([row.sample.text for row in validation[:sample]])
        if not np.allclose(scores[:sample], direct, atol=2e-6, rtol=1e-6):
            raise ValueError("Fitted head scores differ from the normal detector interface")
        return detector, scores, {"iterations": int(estimator.n_iter_[0]), "estimator_seed": seed}
    finally:
        torch.set_num_threads(previous_threads)


def score_rows(records: Sequence[SourceRecord], scores: Sequence[float]) -> list[dict[str, Any]]:
    """Write auditable scores with no text, preserving manifest order."""
    return [
        {
            "label": row.sample.label,
            "score": score,
            "source": row.sample.source,
            "lang": row.language,
            "source_id": row.sample.source_id,
        }
        for row, score in zip(records, scores, strict=True)
    ]


def run(kind: str) -> None:
    """Train or verify a complete cached model and persist its validation-only point scores."""
    split, train, validation = development()
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    if (
        config["seed"] != split["seed"]
        or config["protocol"] != split["config"]["protocol"]
        or config["class_weight"] != "balanced"
    ):
        raise ValueError("Training configuration does not match the v2 development artifact")
    rng = SimRNG(config["seed"])
    directory = MODELS_DIR / kind
    path = SCORES_DIR / f"{kind}_scores.csv"
    if (directory / "metadata.json").exists() and path.with_suffix(".metadata.json").exists():
        verified = verify_checkpoint(directory, expected_split=split["split_digest"])
        score_meta = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
        if verified["training_config_sha256"] != sha256(CONFIG) or score_meta[
            "checkpoint_metadata_sha256"
        ] != sha256(directory / "metadata.json"):
            raise ValueError("Existing training artifact differs from the requested configuration")
        verify_artifact(path, score_meta["artifact_sha256"])
        print(f"{kind}: verified existing checkpoint and validation scores", flush=True)
        return
    settings = {
        "kind": kind,
        "max_length": config["max_length"],
        "threads": config["threads"],
        "class_weight": config["class_weight"],
    }
    details: dict[str, Any] = {}
    history: list[dict[str, float | int]] = []
    detector: NeuralDetector | SparseDetector
    with threadpool_limits(limits=config["threads"]):
        if kind in ENCODERS:
            path_model = Path(f"configs/model_{kind}.yaml")
            settings.update(yaml.safe_load(path_model.read_text(encoding="utf-8")))
            settings.update(config["encoders"])
            settings["method"] = "frozen_encoder_balanced_l2_head"
            train = encoder_budget(train, settings["legacy_cap_per_label"], rng.generator)
            detector, scores, details = train_head(kind, settings, train, validation, rng.generator)
        else:
            settings.update(config[kind])
            samples, val = [row.sample for row in train], [row.sample for row in validation]
            print(f"{kind}: fitting {len(samples)} train rows", flush=True)
            if kind == "textcnn":
                settings.update(balanced_loss=True, log_epochs=True, device="cpu")
                detector, history = train_neural(samples, val, rng.generator, settings)
            else:
                detector, history = train_sparse(
                    samples,
                    val,
                    rng.generator,
                    kind=kind,
                    balance_svm=True,
                    max_features=settings["max_features"],
                )
            scores = detector.score_batch([row.text for row in val])
    data = DatasetSplits(
        tuple(row.sample for row in train),
        tuple(row.sample for row in validation),
        (),
        config["protocol"],
    )
    metadata = provenance({"data": split["config"], "model": settings}, rng.seed, data, details)
    metadata.pop("splits")
    metadata["development_subset_digest"] = metadata["split_digest"]
    metadata["split_digest"] = split["split_digest"]
    metadata["training_config_sha256"] = sha256(CONFIG)
    metadata["development_sha256"] = sha256(DEVELOPMENT)
    metadata["train_label_counts"] = dict(Counter(row.sample.label for row in train))
    metadata["val_label_counts"] = dict(Counter(row.sample.label for row in validation))
    metadata["test_evaluated"] = False
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "settings.yaml").write_text(yaml.safe_dump(settings), encoding="utf-8")
    save_checkpoint(detector, directory, metadata)
    write_csv(path, score_rows(validation, scores))
    artifacts = [path]
    if history:
        log_path = SCORES_DIR / f"{kind}_training_log.csv"
        write_csv(log_path, history)
        artifacts.append(log_path)
    metadata["checkpoint_metadata_sha256"] = sha256(directory / "metadata.json")
    metadata["partition"] = "validation"
    write_metadata(path.with_suffix(".metadata.json"), metadata, artifacts)
    print(f"{kind}: checkpoint and validation scores saved", flush=True)


def main() -> None:
    """Train every family or resume a named family without touching a frozen test set."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("all", *MODELS), default="all")
    choice = parser.parse_args().model
    for kind in ("svm", "textcnn", "distilbert", "bert") if choice == "all" else (choice,):
        run(kind)


if __name__ == "__main__":
    main()
