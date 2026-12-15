"""Export counts and absolute data paths from verified final split artifacts."""

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from extended_common import write_csv
from optimization_baseline import BASE_CONFIG, E09, read_csv, verify_artifact
from prepare_optimization_benign import OUTPUT
from prepare_optimization_split import CONFIG, DEVELOPMENT, METADATA
from select_optimization import FINAL, POLICY
from train_optimization import CONFIG as TRAIN_CONFIG
from train_optimization import ENCODERS, SCORES_DIR, development, encoder_budget

from pidefense.data.multisource import CACHE_ROOT, SourceRecord
from pidefense.data.registry import source_registry
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import sha256, split_digest
from pidefense.rng import SimRNG

DESTINATION = Path("results/tables/data_stats_final.csv")


def counts(rows: Sequence[SourceRecord]) -> Counter[tuple[str, str, int]]:
    """Count joint source, declared language and binary label strata."""
    return Counter((row.sample.source, row.language, row.sample.label) for row in rows)


def run() -> None:
    """Verify identities and reconstruct encoder fit membership without running inference."""
    split, train, validation = development()
    config = split["config"]
    protocol = config["protocol"]
    e09 = json.loads(E09.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    ref = e09["split_members_reference"]
    manifest = Path(ref["path"])
    if e09["split_digest"] != split["frozen_e09_split_digest"] or sha256(manifest) != ref["sha256"]:
        raise ValueError("Frozen E09 provenance differs from source_held_out_v2")
    members = json.loads(manifest.read_text(encoding="utf-8"))["splits"]["test"]
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    final = json.loads((FINAL / "final.metadata.json").read_text(encoding="utf-8"))
    if (
        policy["split_digest"] != final["split_digest"]
        or final["split_digest"] != split["split_digest"]
    ):
        raise ValueError("Final evaluation split digest disagrees with the training split")
    test_scores = FINAL / f"{policy['selected']['model']}_test_scores.csv"
    verify_artifact(test_scores, final["artifact_sha256"])
    test_rows = read_csv(test_scores)
    test_ids = [(row["source_id"], row["source"], int(row["label"])) for row in test_rows]
    if test_ids != [(r["source_id"], r["source"], r["label"]) for r in members]:
        raise ValueError("Test scores do not match the ordered frozen test membership")

    split_counts = OUTPUT / "split_counts.csv"
    verify_artifact(split_counts, split["artifact_sha256"])
    splits = {
        "train": counts(train),
        "validation": counts(validation),
        "test": Counter((row["source"], row["lang"], int(row["label"])) for row in test_rows),
    }
    expected = {
        (partition, *key): count
        for partition, groups in splits.items()
        for key, count in groups.items()
    }
    observed = {
        (
            "validation" if row["split"] == "val" else row["split"],
            row["source"],
            row["lang"],
            int(row["label"]),
        ): int(row["count"])
        for row in read_csv(split_counts)
    }
    if expected != observed:
        raise ValueError("Recomputed counts differ from the audited split table")

    frozen_sources = {source: source_registry()[source] for source, _, _ in splits["test"]}
    rows: list[dict[str, str | int]] = []
    for partition, groups in splits.items():
        for (source, lang, label), count in sorted(groups.items()):
            data = DEVELOPMENT
            membership = DEVELOPMENT
            selector = "split=train" if partition == "train" else "split=val"
            if partition == "test":
                spec = frozen_sources[source]
                data = CACHE_ROOT / spec.name / spec.revision
                membership = manifest
                selector = "splits.test"
            rows.append(
                {
                    "scope": "protocol_split",
                    "models": "all",
                    "protocol": protocol,
                    "seed": split["seed"],
                    "split": partition,
                    "source": source,
                    "lang": lang,
                    "label": label,
                    "count": count,
                    "data_path": str(data.resolve(strict=True)),
                    "membership_path": str(membership.resolve(strict=True)),
                    "selector": selector,
                    "split_code_path": str(
                        Path("experiments/prepare_optimization_split.py").resolve()
                    ),
                    "split_config_path": str(CONFIG.resolve()),
                    "original_test_config_path": str(BASE_CONFIG.resolve()),
                    "fit_config_path": str(TRAIN_CONFIG.resolve()),
                    "evidence_path": str(METADATA.resolve()),
                }
            )

    fits: dict[str, Counter[tuple[str, str, int]]] = {}
    fitted_validation = tuple(row.sample for row in validation)
    for model in ("bert", "distilbert", "textcnn", "svm"):
        evidence = SCORES_DIR / f"{model}_scores.metadata.json"
        fit = json.loads(evidence.read_text(encoding="utf-8"))
        if fit["training_config_sha256"] != sha256(TRAIN_CONFIG):
            raise ValueError(f"Recorded training configuration differs for {model}")
        chosen_train = train
        if model in ENCODERS:
            settings = fit["config"]["model"]
            chosen_train = encoder_budget(
                train, settings["legacy_cap_per_label"], SimRNG(fit["seed"]).generator
            )
        subset = DatasetSplits(
            tuple(row.sample for row in chosen_train), fitted_validation, (), protocol
        )
        if (
            fit["split_digest"] != split["split_digest"]
            or split_digest(subset) != fit["development_subset_digest"]
        ):
            raise ValueError(f"Fit membership digest differs for {model}")
        fits[model] = counts(chosen_train)

    if fits["bert"] != fits["distilbert"] or fits["textcnn"] != fits["svm"]:
        raise ValueError("Models with a shared training scope have different members")
    template = rows[0]
    for (source, lang, label), count in sorted(fits["distilbert"].items()):
        rows.append(
            {
                **template,
                "scope": "encoder_fit_subset",
                "models": "bert|distilbert",
                "source": source,
                "lang": lang,
                "label": label,
                "count": count,
                "selector": "split=train with encoder_budget",
                "evidence_path": str((SCORES_DIR / "distilbert_scores.metadata.json").resolve()),
            }
        )
    write_csv(DESTINATION, rows)


def main() -> None:
    """Write the CSV without recreating the split or scoring either frozen test set."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()


if __name__ == "__main__":
    main()
