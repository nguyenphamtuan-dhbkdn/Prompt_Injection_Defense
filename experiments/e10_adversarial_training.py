"""E10: predeclared train-only augmentation, clean validation and independent attack variants."""

import argparse
from dataclasses import asdict
from pathlib import Path

import numpy as np
import yaml
from e09_model_comparison import score_batch
from extended_common import scientific_metadata, subset, write_csv, write_json
from extended_plotting import grouped_lines
from threadpoolctl import threadpool_limits
from train_models import threshold

from pidefense.attacks.augmentation import (
    TECHNIQUES,
    CachedTranslator,
    assert_variant_isolation,
    augment_train,
    evaluation_variants,
    isolate_evaluation,
)
from pidefense.config import load_config
from pidefense.data.loader import load_benign_corpus
from pidefense.data.multisource import load_corpus, require_data_path, text_hash
from pidefense.eval.comparison import summary
from pidefense.models.checkpoint import save_checkpoint
from pidefense.models.extended import train_sparse
from pidefense.models.neural import torch_backend, train_neural
from pidefense.provenance import sha256, write_metadata
from pidefense.rng import SimRNG


def rate_ci(
    values: list[bool], rng: np.random.Generator, repeats: int
) -> tuple[float, float, float]:
    """Percentile 95% bootstrap of the sample mean; empty denominators are never zero-filled."""
    if not values:
        raise ValueError("Rate requires completed trials")
    samples = np.asarray(values, dtype=float)
    means = [
        float(np.mean(rng.choice(samples, size=len(samples), replace=True))) for _ in range(repeats)
    ]
    low, high = np.percentile(means, [2.5, 97.5])
    return float(samples.mean()), float(low), float(high)


def run(
    protocol: str,
    *,
    quick: bool = False,
    full: bool = False,
    families: tuple[str, ...] = ("logreg", "rf", "textcnn"),
    translation_cache: Path | None = None,
    output_root: Path = Path("results"),
) -> Path:
    """Compare fixed ratios and leave-one-generated-technique-out on the same evaluation variants.

    The base corpus may already contain naturally obfuscated text: held-out
    refers to the generated augmentation family, not a proved unseen language.
    Eval is a separate seed+1 sub-experiment with one Generator of its own.
    """
    filename = "data_source_held_out" if protocol == "source_held_out" else "data_multisource"
    config = load_config(f"configs/{filename}.yaml")
    budget = yaml.safe_load(Path("configs/compute_overnight.yaml").read_text(encoding="utf-8"))
    rng = SimRNG.from_config(config)
    corpus = load_corpus(config.data, rng.generator, offline=True, fixture=quick)
    train = subset(
        corpus.splits.train, 0 if quick or full else budget["adversarial_train"], rng.generator
    )
    val = subset(
        corpus.splits.val, 0 if quick or full else budget["adversarial_validation"], rng.generator
    )
    evaluation = subset(
        corpus.splits.test, 0 if quick or full else budget["adversarial_evaluation"], rng.generator
    )
    translator = CachedTranslator(translation_cache) if translation_cache is not None else None
    eval_seed = config.seed + 1
    variants, skipped = evaluation_variants(evaluation, SimRNG(eval_seed).generator, translator)
    scope = "quick" if quick else "full" if full else "overnight"
    raw_path = output_root / "e10" / f"{protocol}_evaluation_variants_{scope}.json"
    require_data_path(raw_path)
    original_hashes = {
        text_hash(r.text) for r in corpus.splits.train + corpus.splits.val + corpus.splits.test
    }
    benign_all = load_benign_corpus(config.data.benign_corpus_path)
    benign = [r for r in benign_all if text_hash(r.text) not in original_hashes]
    if not benign:
        raise ValueError("Independent benign corpus is empty after overlap exclusion")
    scenarios = [(f"ratio_{ratio:g}", ratio, None) for ratio in (0.0, 0.10, 0.25, 0.50)]
    scenarios += [
        (f"held_out_{technique}", 0.5, technique)
        for technique in TECHNIQUES
        if technique != "translate" or translator is not None
    ]
    plans = {
        scenario: augment_train(
            train, ratio, rng.generator, excluded=excluded, translator=translator
        )
        for scenario, ratio, excluded in scenarios
    }
    variants, excluded_overlap_ids = isolate_evaluation(
        tuple(row for pool in plans.values() for row in pool), variants
    )
    write_json(
        raw_path,
        {
            "seed": eval_seed,
            "variants": [asdict(r) for r in variants],
            "skipped": skipped,
            "excluded_overlap_ids": excluded_overlap_ids,
        },
    )
    rows, score_rows, models, training_hashes = [], [], [], {}
    try:
        torch = torch_backend()
        original_threads = torch.get_num_threads()
        torch.set_num_threads(2)
    except ImportError:
        torch, original_threads = None, None
    try:
        with threadpool_limits(limits=2):
            for scenario, ratio, excluded in scenarios:
                augmented = plans[scenario]
                assert_variant_isolation(augmented, variants)
                training_hashes[scenario] = [
                    {
                        "source_id": r.source_id,
                        "text_sha256": text_hash(r.text),
                        "technique": r.technique,
                    }
                    for r in augmented
                ]
                for family in families:
                    if family == "textcnn" and torch is None:
                        rows.append(
                            {
                                "model": family,
                                "scenario": scenario,
                                "status": "optional_dependency_missing",
                            }
                        )
                        continue
                    if family == "textcnn":
                        settings = {
                            "kind": "textcnn",
                            "epochs": budget["adversarial_epochs"],
                            "max_length": budget["max_length"],
                            "batch_size": 64,
                            "embedding_dim": 32,
                            "channels": 24,
                            "max_vocab": 12000,
                            "threads": 2,
                            "device": "cpu",
                        }
                        detector, _ = train_neural(augmented, val, rng.generator, settings)
                    else:
                        detector, _ = train_sparse(
                            augmented,
                            val,
                            rng.generator,
                            kind=family,
                            trees=4 if quick else 32,
                            max_features=12000,
                        )
                    operating = threshold(
                        [r.label for r in val], score_batch(detector, [r.text for r in val])
                    )
                    clean_scores = score_batch(detector, [r.text for r in evaluation])
                    clean = summary([r.label for r in evaluation], clean_scores, operating)
                    fpr_values = [
                        p >= operating for p in score_batch(detector, [r.text for r in benign])
                    ]
                    fpr, fpr_low, fpr_high = rate_ci(
                        fpr_values, rng.generator, 20 if quick else 200
                    )
                    variant_scores = score_batch(detector, [r.text for r in variants])
                    for sample, score in zip(variants, variant_scores, strict=True):
                        score_rows.append(
                            {
                                "model": family,
                                "scenario": scenario,
                                "source_id": sample.source_id,
                                "technique": sample.technique,
                                "score": score,
                                "threshold": operating,
                                "bypassed": score < operating,
                            }
                        )
                    for technique in TECHNIQUES:
                        selected = [
                            score < operating
                            for sample, score in zip(variants, variant_scores, strict=True)
                            if sample.technique == technique
                        ]
                        row = {
                            "model": family,
                            "scenario": scenario,
                            "ratio_requested": ratio,
                            "n_train_original": len(train),
                            "n_augmented": len(augmented) - len(train),
                            "held_out_generated_technique": excluded,
                            "technique": technique,
                            "threshold": operating,
                            "fpr": fpr,
                            "fpr_ci_low": fpr_low,
                            "fpr_ci_high": fpr_high,
                            "clean_f1": clean["f1"],
                            "clean_auc": clean["roc_auc"],
                            "n_evaluated": len(selected),
                        }
                        if selected:
                            rate, low, high = rate_ci(selected, rng.generator, 20 if quick else 200)
                            row.update(
                                status="completed",
                                bypass_rate=rate,
                                bypass_rate_ci_low=low,
                                bypass_rate_ci_high=high,
                            )
                        else:
                            row["status"] = "skipped_no_local_translation_or_valid_variants"
                        rows.append(row)
                    metadata = scientific_metadata(
                        {
                            "data": asdict(config.data),
                            "family": family,
                            "scenario": scenario,
                            "ratio": ratio,
                            "excluded": excluded,
                        },
                        config.seed,
                        corpus.splits,
                        {
                            "scope": scope,
                            "train_used": len(augmented),
                            "val_used": len(val),
                            "evaluation_limit": len(evaluation),
                            "epochs": 2,
                            "threads": 2,
                            "max_length": 128,
                        },
                        protocol,
                        scope,
                    )
                    metadata["threshold"] = operating
                    metadata["augmentation_train_members"] = training_hashes[scenario]
                    metadata["evaluation_seed"] = eval_seed
                    directory = output_root / "models/e10" / protocol / scope / family / scenario
                    save_checkpoint(detector, directory, metadata)
                    models.append(
                        {
                            "model": family,
                            "scenario": scenario,
                            "checkpoint": str(directory),
                            "metadata_sha256": sha256(directory / "metadata.json"),
                        }
                    )
    finally:
        if torch is not None:
            torch.set_num_threads(original_threads)
    tables = output_root / "tables"
    output = tables / f"e10_{protocol}_{scope}.csv"
    scores = tables / f"e10_{protocol}_variant_scores_{scope}.csv"
    write_csv(output, rows)
    write_csv(scores, score_rows)
    ratio_rows = [
        {
            "model": f"{r['model']}/{r['technique']}",
            "ratio": r["ratio_requested"],
            "bypass_rate": r["bypass_rate"],
            "bypass_rate_ci_low": r["bypass_rate_ci_low"],
            "bypass_rate_ci_high": r["bypass_rate_ci_high"],
        }
        for r in rows
        if r["status"] == "completed" and str(r["scenario"]).startswith("ratio_")
    ]
    plot_csv = tables / f"e10_{protocol}_ratios_{scope}.csv"
    write_csv(plot_csv, ratio_rows)
    artifacts = [output, scores, plot_csv, raw_path]
    artifacts += grouped_lines(
        plot_csv, output_root / "figures" / f"e10_{protocol}_ratios_{scope}", "ratio", "bypass_rate"
    )
    meta = scientific_metadata(
        {"data": asdict(config.data), "families": families, "scenarios": scenarios},
        config.seed,
        corpus.splits,
        {
            "scope": scope,
            "train_base": len(train),
            "val": len(val),
            "test": len(evaluation),
            "threads": 2,
        },
        protocol,
        scope,
    )
    meta.update(
        excluded_evaluation_overlap_ids=excluded_overlap_ids,
        evaluation_seed=eval_seed,
        evaluation_ids=[r.source_id for r in evaluation],
        training_variant_members=training_hashes,
        checkpoints=models,
        benign_excluded_overlap=len(benign_all) - len(benign),
        benign_evaluated=len(benign),
        translation_cache_sha256=sha256(translation_cache) if translation_cache else None,
        limitations=(
            "Held-out augmentation family only; native corpus technique annotations incomplete"
        ),
    )
    write_metadata(output.with_suffix(".metadata.json"), meta, artifacts)
    write_metadata(
        raw_path.with_suffix(".metadata.json"),
        {
            **meta,
            "seed": eval_seed,
            "method": "Independent eval-only variant preparation sub-experiment",
        },
        [raw_path],
    )
    print(f"E10 completed: {protocol}/{scope}", flush=True)
    return output


def main() -> None:
    """Run real local models or a strictly separate offline quick fixture."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument(
        "--models",
        nargs="+",
        choices=("logreg", "rf", "textcnn"),
        default=["logreg", "rf", "textcnn"],
    )
    parser.add_argument("--translation-cache", type=Path)
    args = parser.parse_args()
    for protocol in ("random_stratified", "source_held_out"):
        run(
            protocol,
            quick=args.quick,
            full=args.full,
            families=tuple(args.models),
            translation_cache=args.translation_cache,
        )


if __name__ == "__main__":
    main()
