"""M10 train-only/validation training on M9; test scores are never computed here."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from extended_common import subset, write_csv, write_json
from sklearn.metrics import precision_recall_curve
from threadpoolctl import threadpool_limits

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus, text_hash
from pidefense.models.checkpoint import save_checkpoint
from pidefense.models.extended import train_sparse
from pidefense.models.neural import torch_backend, train_neural
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.rng import SimRNG

KINDS = ("logreg", "svm", "rf", "sgd", "textcnn", "distilbert", "bert")


CPU_CONFIG = Path("configs/compute_cpu_full.yaml")
CPU_KINDS = ("logreg", "svm", "rf", "sgd", "sgd_hinge", "textcnn")
ENCODERS = ("distilbert", "bert")


def training_plan(kind: str, scope: str) -> tuple[dict[str, Any], dict[str, Any], int, int]:
    """Resolve the exact row limits and estimator settings shared with the verifier."""
    cpu = scope == "cpufull"
    path = CPU_CONFIG if cpu else Path("configs/compute_overnight.yaml")
    budget = yaml.safe_load(path.read_text(encoding="utf-8"))
    model = (
        {}
        if kind == "sgd_hinge"
        else yaml.safe_load(Path(f"configs/model_{kind}.yaml").read_text(encoding="utf-8"))
    )
    encoder = kind in ENCODERS
    settings = {
        "kind": kind,
        "epochs": 3 if scope == "full" else 2,
        "max_length": budget["max_length"],
        "threads": budget["threads"],
        "batch_size": 16 if encoder else 64,
        **model,
    }
    if cpu:
        settings.update(budget["models"][kind])
        if kind in ("sgd", "sgd_hinge") and settings["loss"] != (
            "hinge" if kind == "sgd_hinge" else "log_loss"
        ):
            raise ValueError("Loss must match the selected SGD family")
        if kind != "textcnn":
            settings["max_features"] = budget["max_features_per_branch"]
    if encoder:
        settings.update(
            epochs=3 if scope == "full" else 1,
            mixed_precision=scope in ("full", "pilot"),
            log_epochs=True,
        )
    if scope in ("pilot", "full"):
        budget = {name: budget[name] for name in ("threads", "max_length")}
    if scope == "pilot":
        return budget, settings, 2000, 256
    if scope == "full":
        return budget, settings, 0, 0
    group = (
        "transformer_train"
        if encoder
        else "neural_train"
        if kind == "textcnn"
        else "classical_train"
    )
    return budget, settings, budget[group], budget["validation"]


def threshold(labels: list[int], scores: list[float]) -> float:
    """Maximize validation F1 in O(n log n); ties choose highest recall then lowest threshold."""
    precision, recall, thresholds = precision_recall_curve(labels, scores)
    f1 = 2 * precision[:-1] * recall[:-1] / np.maximum(precision[:-1] + recall[:-1], 1e-15)
    index = max(range(len(thresholds)), key=lambda i: (f1[i], recall[i], -thresholds[i]))
    return float(thresholds[index])


def run_model(
    kind: str,
    protocol: str,
    *,
    quick: bool = False,
    full: bool = False,
    cpufull: bool = False,
    pilot: bool = False,
    output_root: Path = Path("results"),
) -> dict[str, Any]:
    """Train a configured family with explicit CPU budget; retain true split identities."""
    config_path = (
        "configs/data_source_held_out.yaml"
        if protocol == "source_held_out"
        else "configs/data_multisource.yaml"
    )
    config = load_config(config_path)
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    scope = (
        "cpufull"
        if cpufull
        else "pilot"
        if pilot
        else "quick"
        if quick
        else "full"
        if full
        else "overnight"
    )
    budget, settings, limit, val_limit = training_plan(kind, scope)
    neural = kind in ("textcnn", *ENCODERS)
    train = subset(corpus.splits.train, limit, rng.generator)
    val = subset(corpus.splits.val, val_limit, rng.generator)
    with threadpool_limits(limits=settings["threads"]):
        if neural:
            detector, history = train_neural(train, val, rng.generator, settings)
        else:
            detector, history = train_sparse(
                train,
                val,
                rng.generator,
                kind=kind,
                epochs=int(settings.get("epochs", 4)),
                trees=int(settings.get("trees", 32)),
                n_jobs=int(settings.get("n_jobs", 1)),
                tree_step=settings.get("tree_step"),
                max_features=int(settings.get("max_features", 12000)),
            )
    operating = threshold([r.label for r in val], detector.score_batch([r.text for r in val]))
    metadata = provenance(
        {"data": asdict(config.data), "model": settings},
        config.seed,
        corpus.splits,
        {
            **budget,
            "scope": scope,
            "train_limit": limit,
            "validation_limit": val_limit,
            "train_used": len(train),
            "val_used": len(val),
            "full_training": full or cpufull,
            "settings": settings,
        },
    )
    metadata["threshold"] = operating
    metadata["compute_budget"]["device"] = getattr(detector, "device", "cpu")
    if metadata["compute_budget"]["device"] == "cuda":
        metadata["compute_budget"]["device_name"] = torch_backend().cuda.get_device_name(0)
    metadata["compute_budget"]["mixed_precision_used"] = bool(
        settings.get("mixed_precision", False) and getattr(detector, "device", "cpu") == "cuda"
    )
    metadata["used_train"] = [{"source_id": r.source_id, "hash": text_hash(r.text)} for r in train]
    metadata["used_validation"] = [
        {"source_id": r.source_id, "hash": text_hash(r.text)} for r in val
    ]
    metadata["test_evaluated"] = False
    metadata["estimator_seed"] = detector.random_state
    directory = output_root / "models" / protocol / scope / kind
    save_checkpoint(detector, directory, metadata)
    output = output_root / "tables" / f"m10_{protocol}_{kind}_training_log_{scope}.csv"
    write_csv(output, history)
    metadata["checkpoint_metadata_sha256"] = sha256(directory / "metadata.json")
    write_metadata(output.with_suffix(".metadata.json"), metadata, [output])
    return {
        "model": kind,
        "protocol": protocol,
        "scope": scope,
        "status": "trained",
        "checkpoint": str(directory),
        "training_log": str(output),
    }


def main() -> None:
    """Train requested families; record missing optional models without inventing results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", choices=(*KINDS, "sgd_hinge"), default=None)
    parser.add_argument(
        "--protocol", choices=("all", "random_stratified", "source_held_out"), default="all"
    )
    modes = parser.add_mutually_exclusive_group()
    for mode in ("quick", "full", "cpufull", "pilot"):
        modes.add_argument(f"--{mode}", action="store_true")
    args = parser.parse_args()
    allowed = CPU_KINDS if args.cpufull else ENCODERS if args.pilot else KINDS
    models = args.models or allowed
    if any(kind not in allowed for kind in models):
        parser.error("Model unavailable in the selected scope")
    try:
        gpu = bool(torch_backend().cuda.is_available())
    except ImportError:
        gpu = False
    print(f"GPU available: {gpu}", flush=True)
    protocols = (
        ("random_stratified", "source_held_out") if args.protocol == "all" else (args.protocol,)
    )
    scope = next(
        (s for s in ("cpufull", "pilot", "quick", "full") if getattr(args, s)), "overnight"
    )
    manifest = Path("results/tables") / f"m10_training_{scope}.json"
    statuses = json.loads(manifest.read_text(encoding="utf-8"))["runs"] if manifest.exists() else []
    failed = False
    for protocol in protocols:
        for kind in models:
            print(f"Training {protocol}/{kind} ({scope})", flush=True)
            try:
                status = run_model(
                    kind,
                    protocol,
                    quick=args.quick,
                    full=args.full,
                    cpufull=args.cpufull,
                    pilot=args.pilot,
                )
            except Exception as error:
                failed = True
                status = {
                    "model": kind,
                    "protocol": protocol,
                    "scope": scope,
                    "status": "not_trained",
                    "error_type": type(error).__name__,
                    "manual_command": (
                        "uv run --extra transformer python experiments/train_models.py "
                        f"--models {kind} --protocol {protocol}"
                        + (f" --{scope}" if scope != "overnight" else "")
                    ),
                }
            statuses = [r for r in statuses if (r["protocol"], r["model"]) != (protocol, kind)]
            statuses.append(status)
            write_json(manifest, {"runs": statuses, "gpu_available": gpu})
            print(f"Status: {status['status']}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
