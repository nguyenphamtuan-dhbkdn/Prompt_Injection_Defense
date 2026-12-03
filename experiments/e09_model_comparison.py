"""E09: frozen test comparison, shortcut diagnostics and validation-only operating points."""

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
import yaml
from extended_common import scientific_metadata, subset, write_csv
from extended_plotting import confusion, grouped_lines, read_csv
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_recall_curve, roc_curve
from sklearn.pipeline import Pipeline
from threadpoolctl import threadpool_limits
from train_models import CPU_CONFIG, CPU_KINDS, ENCODERS, KINDS, threshold, training_plan

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus, text_hash
from pidefense.eval.comparison import bootstrap_comparison, calibration, summary
from pidefense.models.checkpoint import load_checkpoint, save_checkpoint, verify_checkpoint
from pidefense.models.diagnostics import train_length
from pidefense.models.extended import train_sparse
from pidefense.models.neural import NeuralDetector, torch_backend
from pidefense.provenance import sha256, split_digest, write_metadata
from pidefense.rng import SimRNG

DetectorValue = Any


def score_batch(detector: DetectorValue, texts: list[str]) -> list[float]:
    """Use a batched implementation when available, preserving the Detector contract."""
    return (
        detector.score_batch(texts)
        if hasattr(detector, "score_batch")
        else [detector.predict(text)[1] for text in texts]
    )


def model_size(directory: Path, detector: DetectorValue) -> dict[str, Any]:
    """Count serialized weight bytes and estimator coefficients; RF nodes are a separate proxy."""
    result: dict[str, Any] = {
        "model_bytes": sum(
            p.stat().st_size
            for p in directory.rglob("*")
            if p.is_file() and p.name != "metadata.json"
        )
    }
    if isinstance(detector, NeuralDetector):
        result["parameters"] = sum(p.numel() for p in detector.model.parameters())
    else:
        estimator = detector.pipeline.named_steps["classifier"]
        if hasattr(estimator, "coef_"):
            result["parameters"] = int(estimator.coef_.size + estimator.intercept_.size)
        elif hasattr(estimator, "estimators_"):
            result["tree_nodes"] = sum(tree.tree_.node_count for tree in estimator.estimators_)
    return result


def run(
    protocol: str,
    *,
    quick: bool = False,
    full: bool = False,
    checkpoint: Path | None = None,
    checkpoints: tuple[Path, ...] = (),
    cpufull: bool = False,
    output_root: Path = Path("results"),
    model_root: Path = Path("results/models"),
) -> Path:
    """Score one prespecified test sample per model; subsequent runs reuse ID/hash-checked scores.

    Overnight evaluation is capped before observing predictions. Extra classifiers
    use a common training/validation budget; original M10 family budgets differ.
    Source predictability is measured only on validation, not unseen-source test.
    """
    scope = "cpufull" if cpufull else "quick" if quick else "full" if full else "overnight"
    filename = "data_source_held_out" if protocol == "source_held_out" else "data_multisource"
    config = load_config(f"configs/{filename}.yaml")
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    budget = yaml.safe_load(CPU_CONFIG.read_text(encoding="utf-8")) if cpufull else {}
    limit = budget.get("evaluation_limit", 0 if quick or full else 512)
    confidence = budget.get("confidence_level", 0.95)
    if confidence != 0.95:
        raise ValueError("E09 implements only 95% percentile intervals")
    bootstrap = budget.get("bootstrap", 20 if quick else 200)
    evaluation = subset(corpus.splits.test, limit, rng.generator)
    train = subset(corpus.splits.train, 0 if quick or full or cpufull else 1000, rng.generator)
    val = subset(corpus.splits.val, 0 if quick or full or cpufull else 256, rng.generator)
    digest = split_digest(corpus.splits)
    explicit_dirs = {}
    for path in (*checkpoints, *((checkpoint,) if checkpoint else ())):
        explicit = verify_checkpoint(
            path, expected_split=digest, expected_data_config=asdict(config.data)
        )
        kind = explicit["kind"]
        if kind in explicit_dirs or kind not in KINDS:
            raise ValueError("Duplicate or unrecognized explicit checkpoint")
        explicit_dirs[kind] = path
    families = (*CPU_KINDS, *ENCODERS) if cpufull else KINDS
    if cpufull and set(explicit_dirs) != set(ENCODERS):
        raise ValueError("CPU-full comparison requires both explicit full encoder checkpoints")
    tables, figures = output_root / "tables", output_root / "figures"
    output = tables / f"e09_{protocol}_{scope}.csv"
    prediction_path = tables / f"e09_{protocol}_predictions_{scope}.csv"
    cached = read_csv(prediction_path) if prediction_path.exists() else []
    predictions, rows, curve_rows, pr_rows, calib_rows, per_source = [], [], [], [], [], []
    checkpoint_inputs = {}
    base_scores, base_threshold = None, 0.5
    labels, texts = [r.label for r in evaluation], [r.text for r in evaluation]
    try:
        torch = torch_backend()
        original_threads = torch.get_num_threads()
        torch.set_num_threads(2)
    except ImportError:
        torch, original_threads = None, None
    try:
        with threadpool_limits(limits=2):
            for kind in (*families, "length", "word", "char", "combo"):
                directory = explicit_dirs.get(kind, model_root / protocol / scope / kind)
                extra = kind in ("length", "word", "char", "combo")
                if (directory / "metadata.json").exists() and (
                    extra or quick and kind in KINDS[:4]
                ):
                    # Replay the exact fit-time draw count when reusing a cached fit,
                    # so subsequent bootstrap samples do not depend on cache presence.
                    rng.generator.integers(0, 2**31 - 1)
                    if kind == "sgd":
                        for _ in range(2):
                            rng.generator.permutation(len(train))
                if not (directory / "metadata.json").exists() and (
                    extra or quick and kind in KINDS[:4]
                ):
                    if kind == "length":
                        detector = train_length(train, rng.generator)
                    else:
                        vectorizer = {"word": "tfidf_word", "char": "tfidf_char"}.get(
                            kind, "tfidf_combo"
                        )
                        detector, _ = train_sparse(
                            train,
                            val,
                            rng.generator,
                            kind="logreg" if extra else kind,
                            vectorizer=vectorizer,
                            epochs=2,
                            trees=4 if quick else 32,
                        )
                    meta = scientific_metadata(
                        {"data": asdict(config.data), "model": kind},
                        config.seed,
                        corpus.splits,
                        {
                            "scope": scope,
                            "train_used": len(train),
                            "val_used": len(val),
                            "diagnostic": extra,
                        },
                        protocol,
                        scope,
                    )
                    meta["threshold"] = threshold(
                        [r.label for r in val], score_batch(detector, [r.text for r in val])
                    )
                    save_checkpoint(detector, directory, meta)
                if not (directory / "metadata.json").exists():
                    if cpufull:
                        raise ValueError(f"Missing required checkpoint: {kind}")
                    rows.append({"model": kind, "status": "not_trained", "scope": scope})
                    continue
                metadata = verify_checkpoint(
                    directory, expected_split=digest, expected_data_config=asdict(config.data)
                )
                if cpufull and not extra:
                    training_scope = "full" if kind in ENCODERS else scope
                    expected_settings = training_plan(kind, training_scope)[1]
                    if (
                        metadata["kind"] != kind
                        or metadata["config"]["model"] != expected_settings
                        or metadata["compute_budget"]["scope"] != training_scope
                        or metadata["compute_budget"]["train_used"] != len(corpus.splits.train)
                        or metadata["compute_budget"]["val_used"] != len(corpus.splits.val)
                    ):
                        raise ValueError(f"Training budget/settings mismatch: {kind}")
                try:
                    detector = load_checkpoint(directory, trusted=True, expected_split=digest)
                except ImportError:
                    if cpufull:
                        raise
                    rows.append(
                        {"model": kind, "status": "optional_dependency_missing", "scope": scope}
                    )
                    continue
                checkpoint_inputs[str(directory / "metadata.json")] = sha256(
                    directory / "metadata.json"
                )
                weight_hash = hashlib.sha256(
                    json.dumps(metadata["files"], sort_keys=True).encode()
                ).hexdigest()
                previous = [r for r in cached if r["model"] == kind]
                if previous:
                    expected = [
                        (r.source_id, text_hash(r.text, normalized=False), str(r.label))
                        for r in evaluation
                    ]
                    actual = [(r["source_id"], r["text_sha256"], r["label"]) for r in previous]
                    if actual != expected or any(
                        r["weight_manifest_sha256"] != weight_hash for r in previous
                    ):
                        raise ValueError(
                            "Test cache differs from frozen IDs/weights; do not silently rescore"
                        )
                    scores = [float(r["score"]) for r in previous]
                else:
                    scores = score_batch(detector, texts)
                for sample, score in zip(evaluation, scores, strict=True):
                    predictions.append(
                        {
                            "model": kind,
                            "source_id": sample.source_id,
                            "source": sample.source,
                            "label": sample.label,
                            "score": score,
                            "text_sha256": text_hash(sample.text, normalized=False),
                            "weight_manifest_sha256": weight_hash,
                        }
                    )
                finished = {p["model"] for p in predictions}
                write_csv(
                    prediction_path,
                    predictions + [r for r in cached if r["model"] not in finished],
                )
                operating = float(metadata["threshold"])
                metrics = bootstrap_comparison(
                    labels,
                    scores,
                    operating,
                    rng.generator,
                    n_bootstrap=bootstrap,
                    reference_scores=base_scores,
                    reference_threshold=base_threshold,
                )
                if kind == "logreg":
                    base_scores, base_threshold = scores, operating
                # Timing uses validation only and fixed CPU/thread, excluding warmup/loading.
                timing_texts = [r.text for r in val[: (2 if quick else 16)]]
                detector.predict(timing_texts[0])
                timings = []
                for text in timing_texts:
                    started = perf_counter()
                    detector.predict(text)
                    timings.append((perf_counter() - started) * 1000)
                row = {
                    "model": kind,
                    "status": "completed",
                    "scope": scope,
                    "threshold": operating,
                    "n_test": len(evaluation),
                    "training_scope": metadata["compute_budget"]["scope"],
                    "n_train": metadata["compute_budget"].get("train_used"),
                    "n_val": metadata["compute_budget"].get("val_used"),
                    **metrics,
                    "latency_mean_ms": float(np.mean(timings)),
                    "latency_median_ms": float(np.median(timings)),
                    "latency_p95_ms": float(np.percentile(timings, 95)),
                    **model_size(directory, detector),
                }
                rows.append(row)
                fpr, tpr, thresholds = roc_curve(labels, scores)
                curve_rows.extend(
                    {"model": kind, "fpr": float(x), "tpr": float(y), "threshold": float(t)}
                    for x, y, t in zip(fpr, tpr, thresholds, strict=True)
                )
                precision, recall, _ = precision_recall_curve(labels, scores)
                pr_rows.extend(
                    {"model": kind, "recall": float(x), "precision": float(y)}
                    for x, y in zip(recall, precision, strict=True)
                )
                calib_rows.extend({"model": kind, **r} for r in calibration(labels, scores))
                for source in sorted({r.source for r in evaluation}):
                    indices = [i for i, r in enumerate(evaluation) if r.source == source]
                    y = [labels[i] for i in indices]
                    p = [scores[i] for i in indices]
                    per_source.append(
                        {
                            "model": kind,
                            "source": source,
                            "count": len(y),
                            "status": "completed" if set(y) == {0, 1} else "one_class",
                            **(summary(y, p, operating) if set(y) == {0, 1} else {}),
                        }
                    )
                write_csv(output, rows)
            source_model = Pipeline(
                [
                    (
                        "tfidf",
                        TfidfVectorizer(analyzer="char", ngram_range=(3, 5), max_features=2000),
                    ),
                    (
                        "classifier",
                        LogisticRegression(
                            max_iter=1000, random_state=int(rng.generator.integers(0, 2**31 - 1))
                        ),
                    ),
                ]
            )
            if len({r.source for r in train}) > 1:
                source_model.fit([r.text for r in train], [r.source for r in train])
                predicted_source = source_model.predict([r.text for r in val])
                counts = Counter(r.source for r in train)
                majority = counts.most_common(1)[0][0]
                source_diagnostic = [
                    {
                        "evaluation_partition": "validation",
                        "count": len(val),
                        "accuracy": float(
                            accuracy_score([r.source for r in val], predicted_source)
                        ),
                        "majority_accuracy": sum(r.source == majority for r in val) / len(val),
                        "n_sources_train": len(counts),
                        "status": "completed",
                    }
                ]
            else:
                source_diagnostic = [{"status": "insufficient_sources"}]
    finally:
        if torch is not None:
            torch.set_num_threads(original_threads)
    write_csv(output, rows)
    write_csv(prediction_path, predictions)
    artifacts = [output, prediction_path]
    for name, data in (
        ("roc", curve_rows),
        ("pr", pr_rows),
        ("calibration", calib_rows),
        ("within_source", per_source),
        ("source_predictability", source_diagnostic),
    ):
        path = tables / f"e09_{protocol}_{name}_{scope}.csv"
        write_csv(path, data)
        artifacts.append(path)
    for name, x, y in (
        ("roc", "fpr", "tpr"),
        ("pr", "recall", "precision"),
        ("calibration", "mean_score", "positive_fraction"),
    ):
        artifacts += grouped_lines(
            tables / f"e09_{protocol}_{name}_{scope}.csv",
            figures / f"e09_{protocol}_{name}_{scope}",
            x,
            y,
        )
    artifacts += confusion(output, figures / f"e09_{protocol}_confusion_{scope}")
    meta = scientific_metadata(
        {"data": asdict(config.data)},
        config.seed,
        corpus.splits,
        {
            "scope": scope,
            "evaluation_limit": len(evaluation),
            "threads": 2,
            "diagnostic_train": len(train),
            "diagnostic_val": len(val),
            "bootstrap": bootstrap,
            "confidence_level": confidence,
            "test_partition_size": len(corpus.splits.test),
        },
        protocol,
        scope,
    )
    meta["checkpoint_metadata_sha256"] = checkpoint_inputs
    meta["evaluation_ids"] = [r.source_id for r in evaluation]
    meta["test_policy"] = "Frozen IDs/weights cache; no test-based parameter or threshold selection"
    meta["latency_partition"] = "validation; batch=1; warmup excluded; CPU/two threads"
    meta["methods"] = {
        "paired": "stratified paired percentile bootstrap F1 difference vs LR",
        "pr_auc": "average_precision",
        "ece": "ten equal-width bins",
        "source_classifier": "char-TFIDF + LR evaluated on validation only",
    }
    write_metadata(output.with_suffix(".metadata.json"), meta, artifacts)
    print(f"E09 completed: {protocol}/{scope}", flush=True)
    return output


def main() -> None:
    """Compare both protocols or validate an explicitly supplied trusted local checkpoint."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("quick", "full", "cpufull"):
        modes.add_argument(f"--{mode}", action="store_true")
    parser.add_argument("--checkpoint", type=Path, action="append", default=[])
    parser.add_argument(
        "--protocol", choices=("all", "random_stratified", "source_held_out"), default="all"
    )
    args = parser.parse_args()
    protocols = (
        ("random_stratified", "source_held_out") if args.protocol == "all" else (args.protocol,)
    )
    for protocol in protocols:
        run(
            protocol,
            quick=args.quick,
            full=args.full,
            cpufull=args.cpufull,
            checkpoints=tuple(args.checkpoint),
        )


if __name__ == "__main__":
    main()
