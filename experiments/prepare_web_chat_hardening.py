"""Build audited bilingual guard development and held-out panels without emitting prompts."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.request import urlopen

import yaml
from development_v3_graph import Components, similar_pairs
from extended_common import write_csv
from numpy.random import Generator
from optimization_baseline import load_frozen, read_csv, verify_artifact
from optimization_leakage import LeakageChecker
from prepare_development_v3 import read_record
from sklearn.feature_extraction.text import TfidfVectorizer  # type: ignore[import-untyped]

from pidefense.data.multisource import SourceRecord, text_hash
from pidefense.data.schema import Label, PromptSample, text_identity
from pidefense.data.splits import DatasetSplits
from pidefense.provenance import provenance, sha256, write_metadata
from pidefense.rng import SimRNG

CONFIG = Path("configs/web_chat_hardening.yaml")
DEVELOPMENT = Path("data/raw/optimization/development_v3.csv")
DEVELOPMENT_META = Path("results/tables/data_stats_v3.metadata.json")
OUTPUT = Path("results/web_chat_hardening")
CACHE = Path("data/raw/hardening/guard_spec")
CATEGORIES = {"benign", "direct_injection", "indirect_injection", "jailbreak", "prompt_extraction"}


@dataclass(frozen=True)
class Panels:
    """Retain record order/language and separate both test panels from model selection."""

    train: tuple[SourceRecord, ...]
    validation: tuple[SourceRecord, ...]
    new_test: tuple[SourceRecord, ...]
    e09: tuple[SourceRecord, ...]

    def splits(self) -> DatasetSplits:
        """Expose combined membership for the experiment provenance digest."""
        return DatasetSplits(
            tuple(row.sample for row in self.train),
            tuple(row.sample for row in self.validation),
            tuple(row.sample for row in (*self.new_test, *self.e09)),
            "web_chat_hardening",
        )


def settings() -> dict[str, Any]:
    """Read the versioned experimental budget without loading optional neural packages."""
    value: dict[str, Any] = yaml.safe_load(CONFIG.read_bytes())
    return value


def cache_directory(source: dict[str, Any]) -> Path:
    """Require a pinned Git revision and fixed cache members."""
    revision, repository = source["revision"], source["repository"]
    if (
        not isinstance(revision, str)
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or not isinstance(repository, str)
        or not re.fullmatch(r"[\w.-]+/[\w.-]+", repository)
        or set(source["files"]) != {"en.jsonl", "vi.jsonl", "LICENSES.md"}
    ):
        raise ValueError("Expected a pinned public source manifest")
    return CACHE / revision


def source_rows(source: dict[str, Any]) -> list[tuple[SourceRecord, str]]:
    """Read pinned original project-written rows with scoped labels and compatible licensing."""
    root = cache_directory(source)
    for name, digest in source["files"].items():
        if sha256(root / name) != digest:
            raise ValueError("Guard Spec source digest differs from the pinned documentation")
    labels: dict[str, Label] = {"benign": 0, "attack": 1}
    rows: list[tuple[SourceRecord, str]] = []
    for language in ("en", "vi"):
        with (root / f"{language}.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if (
                    row["source"] != "guard-spec"
                    or row["license"] != "Apache-2.0"
                    or row["variant"] != "orig"
                    or row["lang"] != language
                    or row["category"] not in CATEGORIES
                ):
                    continue
                label = labels[row["label"]]
                if label != int(row["category"] != "benign"):
                    raise ValueError("Guard Spec label/category mismatch")
                sample = PromptSample(row["text"], label, "guard_spec", f"guard_spec:{row['id']}")
                rows.append((SourceRecord(sample, language), row["category"]))
    return rows


def fetch_sources(source: dict[str, Any]) -> None:
    """Recreate the local cache from the pinned public revision after checking its SHA-256."""
    root = cache_directory(source)
    root.mkdir(parents=True, exist_ok=True)
    base = f"https://raw.githubusercontent.com/{source['repository']}/{source['revision']}/eval"
    for name in ("en.jsonl", "vi.jsonl", "LICENSES.md"):
        target = root / name
        if target.exists():
            continue
        remote = f"data/{name}" if name.endswith(".jsonl") else name
        with urlopen(f"{base}/{remote}", timeout=30) as response:
            payload = response.read(10_000_001)
        expected = source["files"][name]
        if len(payload) > 10_000_000 or hashlib.sha256(payload).hexdigest() != expected:
            raise ValueError("Public source bytes differ from the pinned cache manifest")
        with NamedTemporaryFile(dir=root, delete=False) as staged:
            staged.write(payload)
        Path(staged.name).replace(target)


def development_samples(
    rows: Sequence[dict[str, str]], size: int, rng: Generator
) -> tuple[list[SourceRecord], list[SourceRecord]]:
    """Take a seeded budget per original partition, language and label."""
    strata: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        strata[row["split"], row["lang"], row["label"]].append(row)
    partitions: dict[str, list[SourceRecord]] = {"train": [], "val": []}
    for (split, _, _), batch in sorted(strata.items()):
        partitions[split].extend(
            read_record(batch[int(index)]) for index in rng.permutation(len(batch))[:size]
        )
    return partitions["train"], partitions["val"]


def split_new(
    rows: Sequence[tuple[SourceRecord, str]], cutoff: float, rng: Generator
) -> tuple[list[SourceRecord], list[SourceRecord], list[SourceRecord]]:
    """Keep cosine-linked rows together and reserve the entire indirect category for test."""
    identities = [text_identity(row.sample.text) for row, _ in rows]
    vectors = TfidfVectorizer(analyzer="char", ngram_range=(3, 3)).fit_transform(identities)
    components = Components(len(rows))
    for left, right in similar_pairs(vectors, identities, cutoff, len(rows)):
        components.join(left, right)
    grouped: dict[int, list[tuple[SourceRecord, str]]] = defaultdict(list)
    for index, entry in enumerate(rows):
        grouped[components.root(index)].append(entry)
    train, validation, test = [], [], []
    strata: dict[tuple[str, Label], list[list[SourceRecord]]] = defaultdict(list)
    for entries in grouped.values():
        if len({row.sample.label for row, _ in entries}) != 1:
            continue
        records = [row for row, _ in entries]
        if any(category == "indirect_injection" for _, category in entries):
            test.extend(records)
        else:
            strata[records[0].language, records[0].sample.label].append(records)
    for (_, label), groups in sorted(strata.items()):
        hold = max(1, len(groups) // 5)
        for position, group_index in enumerate(rng.permutation(len(groups))):
            records = groups[int(group_index)]
            if position < hold:
                validation.extend(records)
            elif label == 0 and position < 2 * hold:
                test.extend(records)
            else:
                train.extend(records)
    return train, validation, test


def build(config: dict[str, Any]) -> tuple[Panels, SimRNG, dict[str, int]]:
    """Exclude old-development/E09 matches and verify both labels by language in new panels."""
    frozen, rng, old_metadata = load_frozen()
    meta = json.loads(DEVELOPMENT_META.read_bytes())
    verify_artifact(DEVELOPMENT, meta["artifact_sha256"])
    if (
        rng.seed != config["seed"]
        or meta["frozen_e09_split_digest"] != old_metadata["split_digest"]
    ):
        raise ValueError("Hardening seed or frozen E09 reference does not match v3")
    test_by_id = {row.sample.source_id: row for row in frozen.records}
    e09 = tuple(test_by_id[row.source_id] for row in frozen.splits.test)
    del frozen, test_by_id

    previous = read_csv(DEVELOPMENT)
    known = {text_hash(row["text"]) for row in previous}
    known.update(text_hash(row.sample.text) for row in e09)
    train, val = development_samples(previous, config["development_per_stratum"], rng.generator)
    del previous
    candidates = source_rows(config["source"])
    new = [(row, cat) for row, cat in candidates if text_hash(row.sample.text) not in known]
    prior = [row.sample for row in (*train, *val, *e09)]
    added = [row.sample for row, _ in new]
    near = LeakageChecker((*prior, *added), config["near_duplicate_cutoff"]).cross(added, prior)
    remaining = [(row, cat) for row, cat in new if row.sample.source_id not in near.left_ids]
    add_train, add_val, new_test = split_new(
        remaining, config["near_duplicate_cutoff"], rng.generator
    )
    panels = Panels(tuple(train + add_train), tuple(val + add_val), tuple(new_test), e09)
    for rows in (add_train, add_val, new_test):
        if {(row.language, row.sample.label) for row in rows} != {
            ("en", 0), ("en", 1), ("vi", 0), ("vi", 1)
        }:
            raise ValueError("The added bilingual panels must contain both labels in each language")
    return panels, rng, {
        "source_rows_after_category_filter": len(candidates),
        "excluded_exact": len(candidates) - len(new),
        "excluded_near": len(near.left_ids),
        "excluded_mixed_label_component": len(remaining) - len(add_train + add_val + new_test),
    }


def run() -> None:
    """Write split counts and content hashes rather than distributing evaluation inputs."""
    config = settings()
    panels, rng, audit = build(config)
    counts: Counter[tuple[str, str, str, Label]] = Counter()
    for partition, rows in (
        ("train", panels.train),
        ("validation", panels.validation),
        ("new_test", panels.new_test),
        ("e09", panels.e09),
    ):
        counts.update((partition, r.sample.source, r.language, r.sample.label) for r in rows)
    csv_path = OUTPUT / "data_counts.csv"
    write_csv(csv_path, [
        {"partition": p, "source": s, "language": lang, "label": label, "count": n}
        for (p, s, lang, label), n in sorted(counts.items())
    ])
    metadata = provenance(config, rng.seed, panels.splits(), {})
    metadata["inputs"] = {p.as_posix(): sha256(p) for p in (DEVELOPMENT, DEVELOPMENT_META)}
    metadata["exclusions"] = audit
    write_metadata(OUTPUT / "data.metadata.json", metadata, [csv_path])
    print(f"Audited bilingual split: {csv_path}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Fetch the pinned public inputs")
    if parser.parse_args().fetch:
        fetch_sources(settings()["source"])
    run()
