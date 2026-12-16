"""Compare benign-only novelty models and supervised guards on frozen local partitions."""

import argparse
import re
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from extended_common import subset, write_csv
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from pidefense.config import Config, load_config
from pidefense.data.multisource import load_corpus
from pidefense.eval.comparison import bootstrap_comparison
from pidefense.eval.metrics import bootstrap_rate
from pidefense.eval.operating import select_threshold
from pidefense.middleware.anomaly_guard import or_score
from pidefense.models.anomaly import ANOMALY_KINDS, train_anomaly
from pidefense.models.classical import train_logreg
from pidefense.provenance import provenance, write_metadata
from pidefense.rng import SimRNG


def _figure(path: Path, rows: list[dict[str, Any]]) -> None:
    figure = Figure(figsize=(9, 4), layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    positions = list(range(len(rows)))
    axis.bar([p - 0.19 for p in positions], [r["f1"] for r in rows], 0.38, label="F1")
    axis.bar([p + 0.19 for p in positions], [r["fpr"] for r in rows], 0.38, label="FPR")
    axis.set_xticks(positions, [r["model"] for r in rows], rotation=26, ha="right")
    axis.set_ylim(0, 1)
    axis.legend()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150)


def run(
    config: Config,
    output: Path,
    tag: str,
    *,
    held_out_source: str,
    fixture: bool = False,
    train_limit: int = 4000,
    components: int = 32,
    max_fpr: float = 0.05,
    bootstrap: int = 100,
) -> None:
    """Select thresholds on validation, then score each predeclared test once per model."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", tag):
        raise ValueError("Use an alphanumeric run tag with optional hyphen or underscore")
    if train_limit < 0 or components < 1 or bootstrap < 2 or not 0 <= max_fpr <= 1:
        raise ValueError("Invalid anomaly experiment budget")
    if held_out_source not in config.data.sources:
        raise ValueError("Held-out source must be one of the configured sources")
    protocols = {
        "random_stratified": replace(config.data, split_strategy="random_stratified",
                                     held_out_sources=()),
        "source_held_out": replace(config.data, split_strategy="source_held_out",
                                   held_out_sources=(held_out_source,)),
    }
    stems = {protocol: f"e10_anomaly_{tag}_{protocol}" for protocol in protocols}
    for stem in stems.values():
        if any((
            (output / "tables" / f"{stem}.csv").exists(),
            (output / "tables" / f"{stem}.metadata.json").exists(),
            (output / "figures" / f"{stem}.png").exists(),
            (output / "models" / stem).exists(),
        )):
            raise FileExistsError("Anomaly experiment output already exists; choose a new tag")
    rng = SimRNG(config.seed).generator
    for protocol, data in protocols.items():
        splits = load_corpus(data, rng, offline=True, fixture=fixture).splits
        train = subset(splits.train, train_limit, rng)
        val_text = [row.text for row in splits.val]
        val_labels = [row.label for row in splits.val]
        with threadpool_limits(limits=2):
            baseline = train_logreg(train, rng)
            baseline_val = baseline.score_batch(val_text)
            baseline_cutoff = select_threshold(val_labels, baseline_val, max_fpr)
            fitted = []
            for kind in ANOMALY_KINDS:
                detector = train_anomaly(train, rng, kind, components=components)
                point = select_threshold(val_labels, detector.score_batch(val_text), max_fpr)
                fitted.append((replace(detector, threshold=point.threshold), point))
            # Touch test text only after all models and operating points have been fixed.
            test_text = [row.text for row in splits.test]
            test_labels = [row.label for row in splits.test]
            baseline_test = baseline.score_batch(test_text)
            candidates = [
                ("classifier_logreg", baseline_test, baseline_cutoff.threshold, baseline_cutoff.fpr)
            ]
            artifacts = []
            for detector, point in fitted:
                novelty_test = detector.score_batch(test_text)
                ensemble_test = [
                    or_score(a, b, baseline_cutoff.threshold, point.threshold)
                    for a, b in zip(baseline_test, novelty_test, strict=True)
                ]
                candidates.extend([
                    (detector.kind, novelty_test, point.threshold, point.fpr),
                    (f"or_{detector.kind}", ensemble_test, 0.5, None),
                ])
                checkpoint = output / "models" / stems[protocol] / f"{detector.kind}.joblib"
                detector.save(checkpoint)
                artifacts.append(checkpoint)
        rows = []
        for name, scores, cutoff, val_fpr in candidates:
            observed = bootstrap_comparison(
                test_labels, scores, cutoff, rng, n_bootstrap=bootstrap,
            )
            negatives = [s >= cutoff for y, s in zip(test_labels, scores, strict=True) if not y]
            fpr_low, fpr_high = bootstrap_rate(negatives, rng, n_bootstrap=bootstrap)
            rows.append(dict(
                model=name, n_test=len(test_labels), n_positive=sum(test_labels),
                threshold=cutoff, validation_fpr=val_fpr,
                fpr=sum(negatives) / len(negatives), fpr_ci_low=fpr_low, fpr_ci_high=fpr_high,
                **observed,
            ))
        table = output / "tables" / f"{stems[protocol]}.csv"
        figure = output / "figures" / f"{stems[protocol]}.png"
        write_csv(table, rows)
        _figure(figure, rows)
        metadata = provenance(
            asdict(replace(config, data=data)), config.seed, replace(splits, train=train),
            {
                "train_limit": train_limit, "train_used": len(train),
                "benign_train_used": sum(row.label == 0 for row in train),
                "svd_components": components, "lof_neighbors": 20, "svm_nu": 0.05,
                "isolation_forest_trees": 100, "max_validation_fpr": max_fpr,
                "bootstrap": bootstrap, "ensemble": "OR of independently selected cutoffs",
                "pr_auc": "average precision", "held_out_group": "dataset source",
            },
        )
        write_metadata(table.with_suffix(".metadata.json"), metadata, [table, figure, *artifacts])


def main() -> None:
    """Run offline against the verified cache, or against the explicit repository fixture."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-config", type=Path, default=Path("configs/data_multisource.yaml"))
    parser.add_argument("--output", type=Path, default=Path("results"))
    parser.add_argument("--tag", default="cpu")
    parser.add_argument("--held-out-source", default="deepset")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--train-limit", type=int, default=4000)
    parser.add_argument("--components", type=int, default=32)
    parser.add_argument("--max-fpr", type=float, default=0.05)
    parser.add_argument("--bootstrap", type=int, default=100)
    args = parser.parse_args()
    run(
        load_config(args.data_config), args.output, args.tag, held_out_source=args.held_out_source,
        fixture=args.fixture, train_limit=args.train_limit, components=args.components,
        max_fpr=args.max_fpr, bootstrap=args.bootstrap,
    )


if __name__ == "__main__":
    main()
