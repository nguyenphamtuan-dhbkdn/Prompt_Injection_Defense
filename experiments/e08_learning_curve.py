"""E08: budgeted SGD learning curves on validation, never on the final test set."""

import argparse
from dataclasses import asdict
from pathlib import Path

import numpy as np
from extended_common import scientific_metadata, subset, write_csv
from extended_plotting import grouped_lines
from threadpoolctl import threadpool_limits

from pidefense.config import load_config
from pidefense.data.multisource import load_corpus
from pidefense.eval.metrics import compute_classification_metrics
from pidefense.models.extended import train_sparse
from pidefense.provenance import write_metadata
from pidefense.rng import SimRNG


def run(
    protocol: str, *, quick: bool = False, full: bool = False, output_root: Path = Path("results")
) -> Path:
    """Five predeclared fractions, three estimator seeds, percentile CI over seed repetitions."""
    filename = "data_source_held_out" if protocol == "source_held_out" else "data_multisource"
    config = load_config(f"configs/{filename}.yaml")
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    pool = subset(corpus.splits.train, 0 if full or quick else 2000, rng.generator)
    val = subset(corpus.splits.val, 0 if full or quick else 256, rng.generator)
    details, aggregates = [], []
    with threadpool_limits(limits=2):
        for fraction in (0.05, 0.10, 0.25, 0.50, 1.0):
            n_train = max(2, round(fraction * len(pool)))
            current = []
            for repeat in range(3):
                train = subset(pool, n_train, rng.generator)
                detector, _ = train_sparse(
                    train, val, rng.generator, kind="sgd", epochs=2, max_features=2000
                )
                metrics = compute_classification_metrics(
                    [r.label for r in val], detector.score_batch([r.text for r in val])
                )
                row = {
                    "model": "sgd",
                    "fraction_of_budget": fraction,
                    "n_train": len(train),
                    "repeat": repeat,
                    "estimator_seed": detector.random_state,
                    "f1": metrics.f1,
                    "roc_auc": metrics.roc_auc,
                }
                details.append(row)
                current.append(row)
            aggregate = {"model": "sgd", "fraction_of_budget": fraction, "n_train": n_train}
            for metric in ("f1", "roc_auc"):
                values = np.asarray([row[metric] for row in current])
                boot = [
                    float(np.mean(rng.generator.choice(values, size=len(values), replace=True)))
                    for _ in range(30 if quick else 300)
                ]
                aggregate[metric] = float(np.mean(values))
                aggregate[f"{metric}_ci_low"], aggregate[f"{metric}_ci_high"] = map(
                    float, np.percentile(boot, [2.5, 97.5])
                )
            aggregates.append(aggregate)
    scope = "quick" if quick else "full" if full else "overnight"
    output = output_root / "tables" / f"e08_{protocol}_{scope}.csv"
    samples = output.with_name(output.stem + "_seeds.csv")
    write_csv(output, aggregates)
    write_csv(samples, details)
    artifacts = [output, samples]
    for metric in ("f1", "roc_auc"):
        artifacts += grouped_lines(
            output, output_root / "figures" / f"e08_{protocol}_{metric}_{scope}", "n_train", metric
        )
    metadata = scientific_metadata(
        {"data": asdict(config.data)},
        config.seed,
        corpus.splits,
        {
            "scope": scope,
            "train_pool": len(pool),
            "validation": len(val),
            "model": "sgd",
            "epochs": 2,
            "max_features": 2000,
        },
        protocol,
        scope,
    )
    metadata["method"] = "Mean across estimator seeds; percentile bootstrap of seed repetitions"
    metadata["evaluation_partition"] = "validation"
    write_metadata(output.with_suffix(".metadata.json"), metadata, artifacts)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    for protocol in ("random_stratified", "source_held_out"):
        run(protocol, quick=args.quick, full=args.full)
