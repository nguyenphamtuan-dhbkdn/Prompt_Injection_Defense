"""M10 train-only/validation training on M9; test scores are never computed here."""

import argparse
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
from pidefense.provenance import provenance, write_metadata
from pidefense.rng import SimRNG

KINDS = ("logreg", "svm", "rf", "sgd", "textcnn", "distilbert", "bert")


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
    settings = yaml.safe_load(Path(f"configs/model_{kind}.yaml").read_text(encoding="utf-8"))
    budget = yaml.safe_load(Path("configs/compute_overnight.yaml").read_text(encoding="utf-8"))
    neural = kind in ("textcnn", "distilbert", "bert")
    if full:
        limit, val_limit = 0, 0
    else:
        limit = (
            budget["transformer_train"]
            if kind in ("distilbert", "bert")
            else budget["neural_train"]
            if neural
            else budget["classical_train"]
        )
        val_limit = budget["validation"]
    train = subset(corpus.splits.train, limit, rng.generator)
    val = subset(corpus.splits.val, val_limit, rng.generator)
    scope = "quick" if quick else "full" if full else "overnight"
    settings = {
        "epochs": 3 if full else 1 if kind in ("distilbert", "bert") else 2,
        "max_length": int(budget["max_length"]),
        "batch_size": 16 if kind in ("distilbert", "bert") else 64,
        "threads": int(budget["threads"]),
        **settings,
    }
    if not full and kind in ("distilbert", "bert"):
        settings["epochs"] = 1
    with threadpool_limits(limits=2):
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
            )
    operating = threshold([r.label for r in val], detector.score_batch([r.text for r in val]))
    metadata = provenance(
        {"data": asdict(config.data), "model": settings},
        config.seed,
        corpus.splits,
        {
            **budget,
            "scope": scope,
            "train_used": len(train),
            "val_used": len(val),
            "full_training": full,
            "settings": settings,
        },
    )
    metadata["threshold"] = operating
    metadata["compute_budget"]["device"] = getattr(detector, "device", "cpu")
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
    parser.add_argument("--models", nargs="+", choices=KINDS, default=list(KINDS))
    parser.add_argument(
        "--protocol", choices=("all", "random_stratified", "source_held_out"), default="all"
    )
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    if args.quick and args.full:
        parser.error("--quick and --full are mutually exclusive")
    try:
        gpu = bool(torch_backend().cuda.is_available())
    except ImportError:
        gpu = False
    print(f"GPU available: {gpu}", flush=True)
    protocols = (
        ("random_stratified", "source_held_out") if args.protocol == "all" else (args.protocol,)
    )
    statuses = []
    scope = "quick" if args.quick else "full" if args.full else "overnight"
    manifest = Path("results/tables") / f"m10_training_{scope}.json"
    for protocol in protocols:
        for kind in args.models:
            print(f"Training {protocol}/{kind} ({scope})", flush=True)
            try:
                status = run_model(kind, protocol, quick=args.quick, full=args.full)
            except Exception as error:
                status = {
                    "model": kind,
                    "protocol": protocol,
                    "scope": scope,
                    "status": "not_trained",
                    "error_type": type(error).__name__,
                    "manual_command": (
                        "uv run --extra transformer python experiments/train_models.py "
                        f"--models {kind} --protocol {protocol}"
                    ),
                }
            statuses.append(status)
            write_json(manifest, {"runs": statuses, "gpu_available": gpu})
            print(f"Status: {status['status']}", flush=True)
    if any(row["status"] != "trained" for row in statuses):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
