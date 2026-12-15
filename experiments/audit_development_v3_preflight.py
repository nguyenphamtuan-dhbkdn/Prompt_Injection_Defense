"""Measure the v2 starting point for v3 without changing split membership or fitting a detector."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Literal

import numpy as np
from dialogue_holdout import DATA as DIALOGUES
from extended_common import write_csv
from optimization_baseline import BASE_CONFIG, DIALOGUE, E09, load_frozen, read_csv, verify_artifact
from prepare_optimization_split import DEVELOPMENT, METADATA, frozen_dialogues
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]
from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-untyped]
from sklearn.metrics.pairwise import linear_kernel  # type: ignore[import-untyped]

from pidefense.data.benign_optimization import TEMPLATES, authored
from pidefense.data.multisource import SourceRecord
from pidefense.data.schema import Label, PromptSample, text_identity
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import provenance, sha256, write_metadata

TABLES = Path("results/tables")
STATS = TABLES / "data_stats_v3_preflight.csv"
AUDIT = TABLES / "data_leakage_v3_preflight.csv"
MATCHES = TABLES / "data_leakage_pairs_v3_preflight.csv"
CUTOFF = 0.9
BLOCK_ROWS = 128
TARGET_VI_TRAIN_INJECTIONS = 3000
FROZEN_SOURCES = {"deepset", "vi_en"}
COMPARISONS = (
    ("train", "validation"),
    ("train", "test"),
    ("validation", "test"),
    ("train", "dialogue"),
    ("validation", "dialogue"),
    ("test", "dialogue"),
)
MatchKind = Literal["exact", "normalized_only", "tfidf_only"]


def read_development() -> tuple[dict[str, list[SourceRecord]], dict[str, Counter[str]]]:
    """Verify v2 bytes and count authored template membership from the original template IDs."""
    metadata = json.loads(METADATA.read_text(encoding="utf-8"))
    verify_artifact(DEVELOPMENT, metadata["artifact_sha256"])
    parts: dict[str, list[SourceRecord]] = {"train": [], "validation": []}
    split_keys = {"train": "train", "val": "validation"}
    templates = {entry.record.sample.source_id: entry.group for entry in authored()}
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    ids: set[str] = set()
    labels: dict[str, Label] = {"0": 0, "1": 1}
    for row in read_csv(DEVELOPMENT):
        split = split_keys[row["split"]]
        sample = PromptSample(row["text"], labels[row["label"]], row["source"], row["source_id"])
        if sample.source in FROZEN_SOURCES or sample.source_id in ids:
            raise ValueError("Frozen source or repeated source ID in v2 development")
        ids.add(sample.source_id)
        parts[split].append(SourceRecord(sample, row["lang"]))
        if sample.source.startswith("authored_"):
            group = templates.get(sample.source_id)
            if group is None or group != row["group"]:
                raise ValueError("Authored template provenance differs from the template registry")
            groups[group][split] += 1
    return parts, groups


def tfidf(canonical: Sequence[str]) -> csr_matrix:
    """Fit audit-only character trigram TF × (log((1+n)/(1+df)) + 1), with row L2 norm."""
    return TfidfVectorizer(
        analyzer="char", ngram_range=(3, 3), lowercase=False, norm="l2", dtype=np.float64
    ).fit_transform(canonical)


def cross_matches(
    left: range,
    right: range,
    texts: Sequence[str],
    canonical: Sequence[str],
    vectors: csr_matrix,
    cutoff: float = CUTOFF,
) -> Iterator[tuple[int, int, MatchKind, float | None]]:
    """Find literal and normalized pairs, then distinct pairs with L2 dot product > cutoff."""
    right_index: dict[str, list[int]] = defaultdict(list)
    for j in right:
        right_index[canonical[j]].append(j)
    for i in left:
        for j in right_index.get(canonical[i], ()):
            yield i, j, "exact" if texts[i] == texts[j] else "normalized_only", None

    right_vectors = vectors[right.start : right.stop]
    for start in range(left.start, left.stop, BLOCK_ROWS):
        scores = linear_kernel(
            vectors[start : min(start + BLOCK_ROWS, left.stop)], right_vectors, dense_output=False
        ).tocoo()
        selected = scores.data > cutoff
        for i_local, j_local, score in zip(
            scores.row[selected], scores.col[selected], scores.data[selected], strict=True
        ):
            i, j = start + int(i_local), right.start + int(j_local)
            if canonical[i] != canonical[j]:
                yield i, j, "tfidf_only", float(score)


def audit(parts: dict[str, list[SourceRecord]], groups: dict[str, Counter[str]]) -> None:
    """Write cross-split counts and source IDs for every match, without exporting prompt text."""
    samples: list[PromptSample] = []
    ranges = {}
    for split, rows in parts.items():
        start = len(samples)
        samples.extend(row.sample for row in rows)
        ranges[split] = range(start, len(samples))
    texts = [sample.text for sample in samples]
    canonical = [text_identity(prompt) for prompt in texts]
    vectors = tfidf(canonical)
    summary = []
    MATCHES.parent.mkdir(parents=True, exist_ok=True)
    with MATCHES.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("left_split", "right_split", "left_id", "right_id", "kind", "cosine"))
        for left, right in COMPARISONS:
            counts: Counter[MatchKind] = Counter()
            for i, j, kind, score in cross_matches(
                ranges[left], ranges[right], texts, canonical, vectors
            ):
                writer.writerow(
                    (left, right, samples[i].source_id, samples[j].source_id, kind, score)
                )
                counts[kind] += 1
            summary.append(
                {
                    "left_split": left,
                    "right_split": right,
                    "exact_pairs": counts["exact"],
                    "normalized_only_pairs": counts["normalized_only"],
                    "tfidf_only_pairs": counts["tfidf_only"],
                    "shared_authored_template_groups": sum(
                        left in counts and right in counts for counts in groups.values()
                    ),
                }
            )
    write_csv(AUDIT, summary)


def run() -> None:
    """Audit frozen membership and report the v2 inventory against the v3 Vietnamese target."""
    parts, groups = read_development()
    frozen, rng, baseline = load_frozen()
    source_rows = {row.sample.source_id: row for row in frozen.records}
    test = frozen.splits.test
    if {row.source for row in test} != FROZEN_SOURCES:
        raise ValueError("Frozen test contains unexpected sources")
    parts["test"] = [source_rows[sample.source_id] for sample in test]
    counts = Counter(
        (split, r.sample.source, r.language, r.sample.label)
        for split, rows in parts.items()
        for r in rows
    )
    parts["dialogue"] = list(frozen_dialogues())
    audit(parts, groups)
    write_csv(
        STATS,
        [
            {"split": split, "source": source, "lang": lang, "label": label, "count": count}
            for (split, source, lang, label), count in sorted(counts.items())
        ],
    )
    splits = DatasetSplits(
        tuple(r.sample for r in parts["train"]),
        tuple(r.sample for r in parts["validation"]),
        test,
        "development_v2_preflight_for_v3",
    )
    metadata = provenance(
        {
            "status": "v2_preflight_for_v3",
            "audit_ngram_range": [3, 3],
            "audit_tfidf_fit_splits": list(parts),
            "audit_cosine_strictly_greater_than": CUTOFF,
            "target_vi_train_injections": TARGET_VI_TRAIN_INJECTIONS,
            "target_train_injection_fraction": [0.30, 0.50],
        },
        rng.seed,
        splits,
        {"cosine_block_rows": BLOCK_ROWS},
    )
    metadata.pop("splits")
    metadata["versions"]["scipy"] = version("scipy")
    metadata["frozen_e09_split_digest"] = baseline["split_digest"]
    inputs = (
        DEVELOPMENT,
        METADATA,
        BASE_CONFIG,
        E09.with_suffix(".metadata.json"),
        DIALOGUES,
        DIALOGUE.with_suffix(".metadata.json"),
        TEMPLATES,
    )
    metadata["inputs"] = {path.as_posix(): sha256(path) for path in inputs}
    metadata["authored_template_splits"] = dict(sorted(groups.items()))
    vi_benign = sum(
        count
        for (split, _, lang, label), count in counts.items()
        if (split, lang, label) == ("train", "vi", 0)
    )
    metadata["vi_train_balance_at_minimum_target"] = {
        "v2_benign_rows": vi_benign,
        "injection_fraction_at_target": TARGET_VI_TRAIN_INJECTIONS
        / (vi_benign + TARGET_VI_TRAIN_INJECTIONS),
        "additional_benign_rows_for_at_most_half": max(0, TARGET_VI_TRAIN_INJECTIONS - vi_benign),
    }
    write_metadata(STATS.with_suffix(".metadata.json"), metadata, [STATS, AUDIT, MATCHES])


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
