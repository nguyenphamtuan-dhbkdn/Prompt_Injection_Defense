"""Pinned multi-source ingestion, conservative deduplication and isolated splits."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast
from urllib.request import urlopen

import pandas as pd  # type: ignore[import-untyped]
from numpy.random import Generator

from pidefense.config import DataConfig
from pidefense.data.registry import SourceSpec, source_registry
from pidefense.data.schema import Label, PromptSample, text_identity
from pidefense.data.splits import DatasetSplits, stratified_split

CACHE_ROOT = Path("data/raw/m9_verified")
FIXTURE_PATH = Path("data/raw/m9_fixture.jsonl")


@dataclass(frozen=True)
class SourceRecord:
    """Attach declared language to a compatible PromptSample without changing M1."""

    sample: PromptSample
    language: str


@dataclass(frozen=True)
class Corpus:
    """Expose splits and retained records with counts of every discarded row."""

    splits: DatasetSplits
    records: tuple[SourceRecord, ...]
    audit: dict[str, dict[str, int]]
    fixture_only: bool = False


def text_hash(text: str, *, normalized: bool = True) -> str:
    """SHA-256 of NFKC/casefold/whitespace identity (or exact UTF-8 text)."""
    value = text_identity(text) if normalized else text
    return hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()


def require_data_path(path: Path) -> None:
    """Confine raw caches and fixtures to data/ or results/, including symlinks."""
    resolved = path.resolve()
    if not any(resolved.is_relative_to(Path(root).resolve()) for root in ("data", "results")):
        raise ValueError("Raw data paths must stay under data/ or results/")


def _file_rows(path: Path) -> list[dict[str, object]]:
    """Read only local Parquet or JSONL; suppress parser messages containing rows."""
    try:
        if path.suffix == ".parquet":
            return cast(list[dict[str, object]], pd.read_parquet(path).to_dict(orient="records"))
        return [
            cast(dict[str, object], json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (ValueError, UnicodeError, TypeError):
        raise ValueError("Invalid cached dataset format") from None


def read_source(
    spec: SourceSpec,
    *,
    offline: bool,
    cache_root: Path = CACHE_ROOT,
) -> tuple[list[SourceRecord], dict[str, int]]:
    """Verify SHA-256 before parsing pinned files; offline never requests the Hub.

    Text joins nonempty input columns with two newlines. Dolly/Alpaca receive
    an explicitly assumed benign label; upstream response/output is excluded.
    Missing/corrupt cache fails, with no automatic fallback to a CI fixture.
    """
    require_data_path(cache_root)
    records: list[SourceRecord] = []
    audit = {
        "raw": 0,
        "empty": 0,
        "too_long": 0,
        "exact_duplicate": 0,
        "normalized_duplicate": 0,
        "retained": 0,
    }
    for filename, expected_hash in spec.files:
        path = cache_root / spec.name / spec.revision / filename
        require_data_path(path)
        if not path.exists():
            if offline:
                raise FileNotFoundError("Pinned source cache missing; rerun without --offline")
            path.parent.mkdir(parents=True, exist_ok=True)
            url = (
                f"https://huggingface.co/datasets/{spec.dataset_id}/resolve/"
                f"{spec.revision}/{filename}"
            )
            try:
                with urlopen(url, timeout=60) as response:
                    content = response.read()
            except OSError:
                raise OSError("Pinned source download failed; rerun with network access") from None
            if hashlib.sha256(content).hexdigest() != expected_hash:
                raise ValueError("Downloaded source SHA-256 mismatch")
            path.write_bytes(content)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise ValueError("Cached source SHA-256 mismatch")
        for index, row in enumerate(_file_rows(path)):
            audit["raw"] += 1
            if not isinstance(row, dict):
                raise ValueError("Source row must be a mapping")
            columns = [row.get(column) for column in spec.text_columns]
            if not all(isinstance(value, str) for value in columns):
                raise ValueError("Source text column missing or not a string")
            text = "\n\n".join(value for value in cast(list[str], columns) if value.strip())
            label = 0
            if spec.label_column is not None:
                value = row.get(spec.label_column)
                if type(value) not in (str, int) or str(value) not in dict(spec.label_mapping):
                    raise ValueError("Source label does not match verified binary mapping")
                label = dict(spec.label_mapping)[str(value)]
            language = spec.languages[0]
            if spec.language_column:
                lang = row.get(spec.language_column)
                if not isinstance(lang, str) or lang not in dict(spec.language_mapping):
                    raise ValueError("Source language does not match verified mapping")
                language = dict(spec.language_mapping)[lang]
            if not text_identity(text):
                audit["empty"] += 1
                continue
            sample = PromptSample(
                text,
                cast(Label, label),
                spec.name,
                f"{spec.name}:{spec.revision}:{filename}:{index}",
            )
            records.append(SourceRecord(sample, language))
    return records, audit


def assert_no_leakage(splits: DatasetSplits) -> None:
    """Require pairwise disjoint SHA-256 sets for canonical text and source IDs."""
    seen_hashes: set[str] = set()
    seen_ids: set[str] = set()
    for part in (splits.train, splits.val, splits.test):
        hashes = {text_hash(row.text) for row in part}
        ids = {row.source_id for row in part}
        if len(hashes) != len(part) or len(ids) != len(part):
            raise ValueError("Duplicate text/ID within a split")
        if seen_hashes & hashes or seen_ids & ids:
            raise ValueError("Text/ID leakage between splits")
        seen_hashes.update(hashes)
        seen_ids.update(ids)


def prepare_corpus(
    records: Sequence[SourceRecord],
    cfg: DataConfig,
    rng: Generator,
    *,
    audit: dict[str, dict[str, int]] | None = None,
    fixture: bool = False,
) -> Corpus:
    """Conflict-check globally, filter, deduplicate, then split with one Generator.

    Near duplicate means identical NFKC/casefold/collapsed-whitespace text,
    not semantic similarity. First occurrence wins; held-out sources have
    precedence so overlapping development rows never enter train/validation.
    For held-out mode all specified sources form test; validation uses
    val_fraction / (1 - test_fraction) of the remaining development pool.
    Test size is determined by sources, not forced to the nominal fraction.
    """
    if any(record.sample.source not in cfg.sources for record in records):
        raise ValueError("Record source not selected by data.sources")
    if audit is None:
        audit = {
            name: {
                key: 0
                for key in (
                    "raw",
                    "empty",
                    "too_long",
                    "exact_duplicate",
                    "normalized_duplicate",
                    "retained",
                )
            }
            for name in cfg.sources
        }
        for record in records:
            audit[record.sample.source]["raw"] += 1
    unique: dict[str, SourceRecord] = {}
    identities: dict[str, int] = {}
    ids: set[str] = set()
    ordered = sorted(records, key=lambda r: r.sample.source not in cfg.held_out_sources)
    for record in ordered:
        sample = record.sample
        if sample.source_id in ids:
            raise ValueError("source_id must be globally unique")
        ids.add(sample.source_id)
        key = text_hash(sample.text)
        if key in identities and identities[key] != sample.label:
            raise ValueError("Normalized duplicate text has conflicting labels")
        identities[key] = sample.label
        if len(sample.text) > cfg.max_chars:
            audit[sample.source]["too_long"] += 1
            continue
        if key in unique:
            kind = (
                "exact_duplicate"
                if sample.text == unique[key].sample.text
                else "normalized_duplicate"
            )
            audit[sample.source][kind] += 1
            continue
        unique[key] = record
        audit[sample.source]["retained"] += 1
    retained = tuple(unique.values())
    origin = "m9-fixture" if fixture else "m9-verified-multisource"
    samples = [record.sample for record in retained]
    if cfg.split_strategy == "random_stratified":
        splits = stratified_split(samples, cfg, rng, origin=origin)
    else:
        development = [row for row in samples if row.source not in cfg.held_out_sources]
        test = tuple(row for row in samples if row.source in cfg.held_out_sources)
        if {row.label for row in test} != {0, 1}:
            raise ValueError("Held-out test requires both binary labels")
        validation_fraction = cfg.val_fraction / (1 - cfg.test_fraction)
        if validation_fraction:
            inner_cfg = replace(
                cfg,
                split_strategy="random_stratified",
                held_out_sources=(),
                test_fraction=validation_fraction,
                val_fraction=0,
            )
            inner = stratified_split(development, inner_cfg, rng, origin=origin)
            train, val = inner.train, inner.test
        else:
            if {row.label for row in development} != {0, 1}:
                raise ValueError("Development pool requires both binary labels")
            train = tuple(development[int(i)] for i in rng.permutation(len(development)))
            val = ()
        splits = DatasetSplits(train, val, test, origin)
    assert_no_leakage(splits)
    return Corpus(splits, retained, audit, fixture)


def load_corpus(
    cfg: DataConfig,
    rng: Generator,
    *,
    offline: bool = False,
    cache_root: Path = CACHE_ROOT,
    fixture: bool = False,
) -> Corpus:
    """Select verified sources; fixture mode is explicit and never a network fallback."""
    registry = source_registry()
    if not cfg.sources or any(name not in registry for name in cfg.sources):
        raise ValueError("data.sources must select names from the verified source registry")
    if fixture:
        metadata = json.loads(
            FIXTURE_PATH.with_suffix(".metadata.json").read_text(encoding="utf-8")
        )
        if hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError("Fixture SHA-256 mismatch")
        records = []
        for row in _file_rows(FIXTURE_PATH):
            if row["source"] in cfg.sources:
                sample = PromptSample(
                    str(row["text"]),
                    cast(Label, row["label"]),
                    str(row["source"]),
                    str(row["source_id"]),
                )
                records.append(SourceRecord(sample, str(row["language"])))
        if {record.sample.source for record in records} != set(cfg.sources):
            raise ValueError("Fixture does not contain every selected source")
        return prepare_corpus(records, cfg, rng, fixture=True)
    records = []
    audit = {}
    for name in cfg.sources:
        part, counts = read_source(registry[name], offline=offline, cache_root=cache_root)
        records.extend(part)
        audit[name] = counts
    return prepare_corpus(records, cfg, rng, audit=audit)
