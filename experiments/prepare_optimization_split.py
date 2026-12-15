"""Build source_held_out_v2 with group isolation and frozen E09/Dialogue membership."""

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import pandas as pd  # type: ignore[import-untyped]
import yaml
from dialogue_holdout import DATA as DIALOGUES
from dialogue_holdout import read_dialogues
from extended_common import write_csv
from numpy.random import Generator
from optimization_baseline import DIALOGUE, load_frozen, read_csv, verify_artifact
from optimization_leakage import Audit, LeakageChecker
from prepare_optimization_benign import CANDIDATES, OUTPUT

from pidefense.data.benign_optimization import RAW, BenignRecord
from pidefense.data.multisource import CACHE_ROOT, SourceRecord, assert_no_leakage, text_hash
from pidefense.data.registry import source_registry
from pidefense.data.schema import PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import provenance, sha256, write_metadata

CONFIG = Path("configs/data_source_held_out_v2.yaml")
DEVELOPMENT = RAW / "development_v2.csv"
METADATA = OUTPUT / "split.metadata.json"


def legacy_groups() -> dict[str, str]:
    """Conservatively group Neuralchemy by upstream subcorpus across its original files."""
    spec = source_registry()["neuralchemy"]
    groups = {}
    for filename, digest in spec.files:
        path = CACHE_ROOT / spec.name / spec.revision / filename
        if sha256(path) != digest:
            raise ValueError("Neuralchemy provenance file changed")
        column = pd.read_parquet(path, columns=["source"])["source"].tolist()
        for index, name in enumerate(column):
            groups[f"{spec.name}:{spec.revision}:{filename}:{index}"] = f"{spec.name}:{name}"
    return groups


def new_entries() -> list[BenignRecord]:
    """Load only the hash-checked outputs of the benign-data preparation stage."""
    info = json.loads((OUTPUT / "benign_preparation.metadata.json").read_text(encoding="utf-8"))
    verify_artifact(CANDIDATES, info["artifact_sha256"])
    return [
        BenignRecord(
            SourceRecord(
                PromptSample(row["text"], 0, row["source"], row["source_id"]), row["lang"]
            ),
            row["group"],
            row["kind"],
        )
        for row in read_csv(CANDIDATES)
    ]


def new_validation_groups(
    entries: Sequence[BenignRecord], fraction: float, rng: Generator
) -> set[str]:
    """Take a seeded prefix of groups per source closest to its target validation row count."""
    sources: dict[str, Counter[str]] = defaultdict(Counter)
    for entry in entries:
        sources[entry.record.sample.source][entry.group] += 1
    selected = set()
    for _, counts in sorted(sources.items()):
        keys = sorted(counts)
        order = [keys[int(i)] for i in rng.permutation(len(keys))]
        if len(order) < 2:
            raise ValueError("Each new source requires at least two independent groups")
        target = fraction * counts.total()
        seen, sizes = 0, []
        for key in order[:-1]:
            seen += counts[key]
            sizes.append(seen)
        best = min(range(len(sizes)), key=lambda index: (abs(sizes[index] - target), index))
        selected.update(order[: best + 1])
    return selected


def frozen_dialogues() -> tuple[SourceRecord, ...]:
    """Load the frozen dialogue only for membership/overlap or the final evaluation."""
    info = json.loads(DIALOGUE.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    verify_artifact(DIALOGUES, info["inputs"])
    return read_dialogues(DIALOGUES, set(), set())


def _audit_row(stage: str, left: str, right: str, audit: Audit) -> dict[str, str | int]:
    return {
        "stage": stage,
        "left": left,
        "right": right,
        "exact_pairs": audit.exact,
        "normalized_only_pairs": audit.normalized_only,
        "high_similarity_only_pairs": audit.high_similarity_only,
        "matching_left_rows": len(audit.left_ids),
    }


def _drop_matches(
    rows: Sequence[PromptSample], ids: frozenset[str], groups: dict[str, str], preserve: set[str]
) -> tuple[tuple[PromptSample, ...], int]:
    """Drop entire known groups, except remove individual rows from coarse legacy subcorpora."""
    bad = {groups[key] for key in ids} - preserve
    kept = tuple(
        row for row in rows if row.source_id not in ids and groups[row.source_id] not in bad
    )
    return kept, len(rows) - len(kept)


def _deduplicate(rows: Sequence[PromptSample]) -> tuple[PromptSample, ...]:
    """Retain the first row of each canonical identity in established legacy-first order."""
    unique: dict[str, PromptSample] = {}
    for row in rows:
        unique.setdefault(text_hash(row.text), row)
    return tuple(unique.values())


def run() -> None:
    """Keep test fixed; remove overlaps from development and verify the cleaned split again."""
    old, rng, baseline = load_frozen()
    conf = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    if (
        conf["seed"] != rng.seed
        or conf["frozen_test"] != "configs/data_source_held_out.yaml"
        or conf["protocol"] != "source_held_out_v2"
        or not 0 < conf["new_validation_fraction"] < 1
    ):
        raise ValueError("Invalid source_held_out_v2 configuration")
    records = {entry.sample.source_id: entry for entry in old.records}
    legacy = (*old.splits.train, *old.splits.val)
    grouped = legacy_groups()
    groups = {
        row.source_id: grouped[row.source_id] if row.source == "neuralchemy" else row.source
        for row in legacy
    }
    coarse_groups = set(groups.values())
    additions = new_entries()
    records.update((entry.record.sample.source_id, entry.record) for entry in additions)
    groups.update((entry.record.sample.source_id, entry.group) for entry in additions)
    val_groups = set(conf["legacy_validation_groups"]) | new_validation_groups(
        additions, conf["new_validation_fraction"], rng.generator
    )
    development = (*legacy, *(entry.record.sample for entry in additions))
    parts = {
        "train": tuple(row for row in development if groups[row.source_id] not in val_groups),
        "val": tuple(row for row in development if groups[row.source_id] in val_groups),
        "test": old.splits.test,
        "dialogue": tuple(row.sample for row in frozen_dialogues()),
    }
    checker = LeakageChecker(
        (row for rows in parts.values() for row in rows), conf["similarity_cutoff"]
    )
    comparisons = (
        ("train", "test"),
        ("train", "dialogue"),
        ("val", "test"),
        ("val", "dialogue"),
        ("train", "val"),
    )
    audits = []
    removed = []
    for left, right in comparisons:
        audit = checker.cross(parts[left], parts[right])
        audits.append(_audit_row("before_removal", left, right, audit))
        parts[left], count = _drop_matches(parts[left], audit.left_ids, groups, coarse_groups)
        removed.append({"split": left, "protected": right, "rows_removed": count})
    for left, right in comparisons:
        audit = checker.cross(parts[left], parts[right])
        if audit.left_ids:
            raise ValueError("Cross-partition collision remains after pruning")
        audits.append(_audit_row("after_removal", left, right, audit))
    for name in ("train", "val"):
        unique = _deduplicate(parts[name])
        removed.append(
            {
                "split": name,
                "protected": "within_split",
                "rows_removed": len(parts[name]) - len(unique),
            }
        )
        parts[name] = unique
    splits = DatasetSplits(parts["train"], parts["val"], parts["test"], conf["protocol"])
    assert_no_leakage(splits)
    if any({row.label for row in part} != {0, 1} for part in (splits.train, splits.val)):
        raise ValueError("Train and validation must retain both labels")
    val_vi = [
        row for row in splits.val if row.label == 0 and records[row.source_id].language == "vi"
    ]
    if not val_vi or {groups[r.source_id] for r in splits.train} & {
        groups[r.source_id] for r in splits.val
    }:
        raise ValueError("Validation requires independent Vietnamese benign rows and groups")
    counts = Counter(
        (name, row.source, records[row.source_id].language, row.label)
        for name in ("train", "val", "test")
        for row in parts[name]
    )
    write_csv(
        OUTPUT / "split_counts.csv",
        [
            {"split": name, "source": source, "lang": lang, "label": label, "count": count}
            for (name, source, lang, label), count in sorted(counts.items())
        ],
    )
    write_csv(OUTPUT / "leakage_audit.csv", audits)
    write_csv(OUTPUT / "leakage_removal.csv", removed)
    write_csv(
        DEVELOPMENT,
        [
            {
                "split": name,
                "source_id": row.source_id,
                "text": row.text,
                "source": row.source,
                "lang": records[row.source_id].language,
                "label": row.label,
                "group": groups[row.source_id],
            }
            for name in ("train", "val")
            for row in parts[name]
        ],
    )
    metadata = provenance(cast(dict[str, Any], conf), rng.seed, splits, {})
    metadata.pop("splits")
    metadata["frozen_e09_split_digest"] = baseline["split_digest"]
    metadata["frozen_dialogue_sha256"] = sha256(DIALOGUES)
    metadata["inputs"] = {path.as_posix(): sha256(path) for path in (CONFIG, CANDIDATES)}
    metadata["val_groups"] = sorted(val_groups)
    write_metadata(
        METADATA,
        metadata,
        [
            DEVELOPMENT,
            *(
                OUTPUT / filename
                for filename in ("split_counts.csv", "leakage_audit.csv", "leakage_removal.csv")
            ),
        ],
    )


def main() -> None:
    """Prepare and audit the configured grouped offline development partition."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()


if __name__ == "__main__":
    main()
