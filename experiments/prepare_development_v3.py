"""Build development_v3 from existing rows and recheck it against the frozen panels."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from audit_development_v3_preflight import COMPARISONS, CUTOFF, MATCHES, STATS, cross_matches, tfidf
from development_v3_graph import Components, similar_pairs
from dialogue_holdout import DATA as DIALOGUES
from extended_common import write_csv, write_json
from numpy.random import Generator
from optimization_baseline import BASE_CONFIG, DIALOGUE, E09, load_frozen, read_csv, verify_artifact
from prepare_optimization_split import DEVELOPMENT as V2
from prepare_optimization_split import METADATA as V2_METADATA
from prepare_optimization_split import frozen_dialogues

from pidefense.data.multisource import SourceRecord
from pidefense.data.schema import Label, PromptSample, text_identity
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import provenance, sha256, write_metadata

DEVELOPMENT = V2.with_name("development_v3.csv")
TABLES = Path("results/tables")
DATA_STATS = TABLES / "data_stats_v3.csv"
METADATA = DATA_STATS.with_suffix(".metadata.json")
AUDIT = TABLES / "leakage_v3.csv"
SOURCE_COUNTS = TABLES / "leakage_v3_source_labels.csv"
EXAMPLES = TABLES / "leakage_v3_examples.json"
REMOVALS = TABLES / "leakage_v3_removals.csv"
LABELS: dict[str, Label] = {"0": 0, "1": 1}
SPLIT_NAMES = {"train": "train", "val": "validation"}


def read_record(row: dict[str, str]) -> SourceRecord:
    """Parse a validated source row without rewriting text or changing its declared language."""
    return SourceRecord(
        PromptSample(row["text"], LABELS[row["label"]], row["source"], row["source_id"]),
        row["lang"],
    )


def describe_pairs(
    pairs: Sequence[dict[str, str]], old: dict[str, dict[str, str]], rng: Generator
) -> None:
    """Count ordered source/label strata and sample up to 20 existing example pairs per stratum."""
    strata: dict[tuple[str, str, str, str], list[dict[str, str]]] = defaultdict(list)
    for pair in pairs:
        if (pair["left_split"], pair["right_split"]) != ("train", "validation"):
            continue
        a, b = old[pair["left_id"]], old[pair["right_id"]]
        if (a["split"], b["split"]) != ("train", "val"):
            raise ValueError("Preflight pair has incorrect v2 split membership")
        strata[a["source"], b["source"], a["label"], b["label"]].append(pair)
    counts, examples = [], []
    for (source_a, source_b, label_a, label_b), rows in sorted(
        strata.items(), key=lambda entry: (-len(entry[1]), entry[0])
    ):
        group = {
            "source_a": source_a,
            "source_b": source_b,
            "label_a": label_a,
            "label_b": label_b,
            "pair_count": len(rows),
        }
        counts.append(group)
        chosen = rng.choice(len(rows), size=min(20, len(rows)), replace=False)
        examples.append(
            {
                **group,
                "examples": [
                    {
                        "source_id_a": pair["left_id"],
                        "source_id_b": pair["right_id"],
                        "cosine": float(pair["cosine"]) if pair["cosine"] else None,
                        "excerpt_a": old[pair["left_id"]]["text"][:200],
                        "excerpt_b": old[pair["right_id"]]["text"][:200],
                    }
                    for pair in (rows[int(index)] for index in chosen)
                ],
            }
        )
    write_csv(SOURCE_COUNTS, counts)
    write_json(EXAMPLES, examples)


def lock_source_group(row: dict[str, str]) -> bool:
    """Keep known template, article and conversation-tree units intact."""
    return row["source"].startswith("authored_") or row["source"] in {"xquad", "oasst2"}


def clean(
    old: dict[str, dict[str, str]],
    preflight: Sequence[dict[str, str]],
    held_out: dict[str, str],
) -> tuple[list[dict[str, str]], dict[str, set[tuple[str, str]]]]:
    """Remove direct overlaps with held-out data, then apply majority placement to each cluster."""
    removed: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for pair in preflight:
        if pair["left_id"] in old and f"{pair['right_split']}/{pair['right_id']}" in held_out:
            removed[pair["left_id"]].add((pair["right_split"], pair["right_id"]))

    while True:
        ids = [key for key in old if key not in removed]
        by_id = {key: index for index, key in enumerate(ids)}
        identities = [text_identity(old[key]["text"]) for key in ids]
        identities.extend(text_identity(text) for text in held_out.values())
        vectors = tfidf(identities)
        components = Components(len(ids))
        group_first: dict[str, int] = {}
        for index, key in enumerate(ids):
            row = old[key]
            if lock_source_group(row):
                components.join(index, group_first.setdefault(row["group"], index))
        for pair in preflight:
            a, b = pair["left_id"], pair["right_id"]
            if a in by_id and b in by_id:
                components.join(by_id[a], by_id[b])

        protected = tuple(held_out)
        for a_idx, b_idx in similar_pairs(vectors, identities, CUTOFF, len(ids)):
            if b_idx < len(ids):
                components.join(a_idx, b_idx)
            else:
                panel_key = protected[b_idx - len(ids)]
                panel, source_id = panel_key.split("/", 1)
                removed[ids[a_idx]].add((panel, source_id))
        if len(ids) == len(old) - len(removed):
            break

    clusters: dict[int, list[str]] = defaultdict(list)
    for index, key in enumerate(ids):
        clusters[components.root(index)].append(key)
    cleaned: list[dict[str, str]] = []
    for members in clusters.values():
        counts = Counter(old[key]["split"] for key in members)
        split = "val" if counts["val"] >= counts["train"] else "train"
        cluster_id = hashlib.sha256(min(members).encode()).hexdigest()
        cleaned.extend({**old[key], "split": split, "cluster_id": cluster_id} for key in members)
    return cleaned, dict(removed)


def audit(parts: dict[str, list[SourceRecord]], rows: Sequence[dict[str, str]]) -> bool:
    """Refit audit TF-IDF on the emitted split and exhaustively count cross-split matches."""
    ranges: dict[str, range] = {}
    texts: list[str] = []
    for split, records in parts.items():
        start = len(texts)
        texts.extend(row.sample.text for row in records)
        ranges[split] = range(start, len(texts))
    identity = [text_identity(text) for text in texts]
    vectors = tfidf(identity)
    groups: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["source"].startswith("authored_"):
            groups[row["group"]].add(SPLIT_NAMES[row["split"]])
    summary = []
    for a, b in COMPARISONS:
        counts = Counter(
            kind for _, _, kind, _ in cross_matches(ranges[a], ranges[b], texts, identity, vectors)
        )
        shared = sum({a, b}.issubset(splits) for splits in groups.values())
        summary.append(
            {
                "left_split": a,
                "right_split": b,
                "exact_pairs": counts["exact"],
                "normalized_only_pairs": counts["normalized_only"],
                "tfidf_only_pairs": counts["tfidf_only"],
                "shared_authored_template_groups": shared,
                "status": "overlap" if counts or shared else "clear",
            }
        )
    write_csv(AUDIT, summary)
    return all(row["status"] == "clear" for row in summary)


def run() -> None:
    """Verify inputs, publish audited v3 artifacts, and preserve the frozen test membership."""
    preflight_meta = STATS.with_suffix(".metadata.json")
    manifest = json.loads(preflight_meta.read_text(encoding="utf-8"))
    verify_artifact(MATCHES, manifest["artifact_sha256"])
    verify_artifact(V2, manifest["inputs"])
    frozen, rng, baseline = load_frozen()
    if baseline["split_digest"] != manifest["frozen_e09_split_digest"]:
        raise ValueError("Preflight and reconstructed E09 test disagree")
    original = {row["source_id"]: row for row in read_csv(V2)}
    source_records = {row.sample.source_id: row for row in frozen.records}
    test = [source_records[row.source_id] for row in frozen.splits.test]
    dialogues = list(frozen_dialogues())
    held_out = {
        f"{panel}/{r.sample.source_id}": r.sample.text
        for panel, records in (("test", test), ("dialogue", dialogues))
        for r in records
    }
    preflight = read_csv(MATCHES)
    if any(row["source"] in {"deepset", "vi_en"} for row in original.values()):
        raise ValueError("A frozen source appears in v2 development")
    describe_pairs(preflight, original, rng.generator)
    # Only development IDs are removable; held-out rows are read-only inputs.
    clean_rows, removals = clean(original, preflight, held_out)
    write_csv(
        REMOVALS,
        [
            {
                "source_id": key,
                "v2_split": original[key]["split"],
                "protected_split": panel,
                "protected_id": protected_id,
            }
            for key, neighbors in sorted(removals.items())
            for panel, protected_id in sorted(neighbors)
        ],
    )
    order = {key: index for index, key in enumerate(original)}
    clean_rows.sort(key=lambda row: (row["split"], order[row["source_id"]]))
    temp = DEVELOPMENT.with_suffix(".pending.csv")
    write_csv(temp, clean_rows)
    reread = read_csv(temp)
    parts: dict[str, list[SourceRecord]] = {"train": [], "validation": []}
    for row in reread:
        parts[SPLIT_NAMES[row["split"]]].append(read_record(row))
    if any({r.sample.label for r in rows} != {0, 1} for rows in parts.values()):
        raise ValueError("Each development split needs both labels")
    parts["test"] = test
    counts = Counter(
        (split, r.sample.source, r.language, r.sample.label)
        for split, records in parts.items()
        for r in records
    )
    write_csv(
        DATA_STATS,
        [
            {"split": split, "source": source, "lang": lang, "label": label, "count": count}
            for (split, source, lang, label), count in sorted(counts.items())
        ],
    )
    parts["dialogue"] = dialogues
    passed = audit(parts, reread)
    temp.replace(DEVELOPMENT)
    membership = DatasetSplits(
        tuple(r.sample for r in parts["train"]),
        tuple(r.sample for r in parts["validation"]),
        frozen.splits.test,
        "development_v3",
    )
    meta = provenance(
        {
            "protocol": "development_v3",
            "cosine_strictly_above": CUTOFF,
            "ngram_range": [3, 3],
            "component_assignment": "majority of v2 split members; ties to validation",
            "examples_per_source_label_group": 20,
            "excerpt_characters": 200,
        },
        rng.seed,
        membership,
        {},
    )
    meta.pop("splits")
    meta["versions"]["scipy"] = version("scipy")
    meta["leakage_audit_passed"] = passed
    meta["frozen_e09_split_digest"] = baseline["split_digest"]
    meta["inputs"] = {
        p.as_posix(): sha256(p)
        for p in (
            V2,
            V2_METADATA,
            MATCHES,
            preflight_meta,
            BASE_CONFIG,
            E09.with_suffix(".metadata.json"),
            DIALOGUES,
            DIALOGUE.with_suffix(".metadata.json"),
        )
    }
    meta["removed_rows"] = dict(Counter(original[key]["split"] for key in removals))
    meta["moved_rows"] = dict(
        Counter(
            f"{original[row['source_id']]['split']}_to_{row['split']}"
            for row in reread
            if original[row["source_id"]]["split"] != row["split"]
        )
    )
    meta["cluster_count"] = len({row["cluster_id"] for row in reread})
    write_metadata(
        METADATA, meta, [DEVELOPMENT, DATA_STATS, AUDIT, SOURCE_COUNTS, EXAMPLES, REMOVALS]
    )
    if not passed:
        raise SystemExit(f"Cross-split overlap remains. See {AUDIT}")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
