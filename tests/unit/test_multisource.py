"""M9 source mapping, cache integrity, normalized dedupe and split acceptance."""

import hashlib
import io
import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from pidefense.config import ConfigError, DataConfig, load_config
from pidefense.data.multisource import (
    SourceRecord,
    assert_no_leakage,
    load_corpus,
    prepare_corpus,
    read_source,
    require_data_path,
    text_hash,
)
from pidefense.data.registry import SourceSpec, source_registry
from pidefense.data.schema import Label, PromptSample
from pidefense.data.splits import DatasetSplits
from pidefense.rng import SimRNG


@pytest.fixture
def scratch() -> Iterator[Path]:
    """Keep all raw cache bytes, even test doubles, inside results/."""
    with TemporaryDirectory(prefix="pytest_m9_", dir="results") as directory:
        yield Path(directory)


def records(source: str, count: int = 40) -> list[SourceRecord]:
    """Build benign-looking unit placeholders with binary test labels."""
    return [
        SourceRecord(
            PromptSample(
                f"Example {source} class {label} item {index}",
                label,
                source,
                f"{source}:{label}:{index}",
            ),
            "en",
        )
        for label in (0, 1)
        for index in range(count)
    ]


def spec_and_bytes(rows: list[dict[str, object]]) -> tuple[SourceSpec, bytes]:
    """Pin a tiny local JSONL source by the SHA-256 of its actual bytes."""
    content = "".join(json.dumps(row) + "\n" for row in rows).encode()
    spec = replace(
        source_registry()["deepset"], files=(("rows.jsonl", hashlib.sha256(content).hexdigest()),)
    )
    return spec, content


def cache_file(root: Path, spec: SourceSpec, content: bytes) -> Path:
    """Materialize test bytes at the same revision-specific path as the loader."""
    path = root / spec.name / spec.revision / spec.files[0][0]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_random_proportions_replay_and_stream() -> None:
    """Hamilton allocation preserves label proportions with no canonical hash leakage."""
    cfg = DataConfig(sources=("one", "two"))
    rows = records("one") + records("two")
    rng = SimRNG(10)
    first = prepare_corpus(rows, cfg, rng.generator)
    assert first == prepare_corpus(rows, cfg, SimRNG(10).generator)
    assert first != prepare_corpus(rows, cfg, rng.generator)
    assert [len(getattr(first.splits, key)) for key in ("train", "val", "test")] == [112, 16, 32]
    assert_no_leakage(first.splits)
    for balance in first.splits.label_balance().values():
        assert balance.counts[0] == balance.counts[1]


@pytest.mark.parametrize("val", [0.0, 0.1])
def test_source_held_out_and_overlap_priority(val: float) -> None:
    """All held-out rows stay in test; dev overlaps are removed before stratification."""
    cfg = DataConfig(
        sources=("dev", "test"),
        split_strategy="source_held_out",
        held_out_sources=("test",),
        val_fraction=val,
    )
    dev = records("dev")
    held = records("test", 10)
    overlap = SourceRecord(
        replace(
            dev[0].sample,
            text="  EXAMPLE  dev CLASS 0 item 0\n",
            source="test",
            source_id="held-overlap",
        ),
        "en",
    )
    corpus = prepare_corpus(dev + held + [overlap], cfg, SimRNG(1).generator)
    assert {row.source for row in corpus.splits.test} == {"test"}
    assert {row.source for row in corpus.splits.train} == {"dev"}
    assert all(row.source == "dev" for row in corpus.splits.val)
    assert overlap.sample in corpus.splits.test
    assert dev[0].sample not in corpus.splits.train + corpus.splits.val
    assert corpus.audit["dev"]["normalized_duplicate"] == 1
    assert_no_leakage(corpus.splits)
    for balance in (corpus.splits.label_balance()["val"],):
        assert abs(balance.total - 79 * val / 0.8) < 2
    if val == 0:
        assert not corpus.splits.val


def test_dedupe_conflict_and_length_audit() -> None:
    """Exact and normalized duplicates count separately; long rows are excluded."""
    rows = records("one")
    exact = replace(rows[0], sample=replace(rows[0].sample, source_id="exact"))
    near = replace(
        exact,
        sample=replace(
            exact.sample, text=" ＥＸＡＭＰＬＥ one CLASS 0 ITEM 0 ", source_id="normalized"
        ),
    )
    long = SourceRecord(PromptSample("A" * 150, 0, "one", "long"), "en")
    cfg = DataConfig(sources=("one",), max_chars=100)
    corpus = prepare_corpus(rows + [exact, near, long], cfg, SimRNG(4).generator)
    assert corpus.audit["one"] == {
        "raw": 83,
        "empty": 0,
        "too_long": 1,
        "exact_duplicate": 1,
        "normalized_duplicate": 1,
        "retained": 80,
    }
    assert text_hash(rows[0].sample.text) == text_hash(near.sample.text)
    conflict = replace(near, sample=replace(near.sample, label=1))
    with pytest.raises(ValueError, match="conflicting labels"):
        prepare_corpus(rows + [conflict], cfg, SimRNG(4).generator)
    # Conflict checking also precedes length filtering.
    with pytest.raises(ValueError, match="conflicting labels"):
        prepare_corpus(
            [long, replace(long, sample=replace(long.sample, label=1, source_id="c"))],
            cfg,
            SimRNG(4).generator,
        )
    with pytest.raises(ValueError, match="source_id"):
        prepare_corpus(rows + [rows[0]], cfg, SimRNG(4).generator)
    with pytest.raises(ValueError, match="not selected"):
        prepare_corpus(records("other"), cfg, SimRNG(4).generator)


@pytest.mark.parametrize("kind", ["text", "id", "within"])
def test_explicit_hash_leakage_check(kind: str) -> None:
    """Reject both text and ID overlaps as well as duplicates inside a partition."""
    row = records("one")[0].sample
    second = replace(row, source_id="another") if kind == "text" else replace(row, text="Other")
    splits = (
        DatasetSplits((row, row), (), (), "unit")
        if kind == "within"
        else DatasetSplits((row,), (), (second,), "unit")
    )
    with pytest.raises(ValueError, match="leakage|Duplicate"):
        assert_no_leakage(splits)


def test_held_out_requires_both_labels() -> None:
    """A one-class external test or empty development pool is not a binary benchmark."""
    cfg = DataConfig(
        sources=("dev", "test"),
        split_strategy="source_held_out",
        held_out_sources=("test",),
        val_fraction=0,
    )
    with pytest.raises(ValueError, match="Held-out"):
        prepare_corpus(records("dev") + records("test")[:5], cfg, SimRNG(1).generator)
    with pytest.raises(ValueError, match="Development"):
        prepare_corpus(records("test"), cfg, SimRNG(1).generator)


def test_pinned_registry_evidence_and_columns() -> None:
    """Each selected source is tied to verified row/schema/license evidence."""
    evidence = json.loads(Path("results/tables/source_verification.json").read_text())
    for name, spec in source_registry().items():
        source = evidence[name]
        assert spec.dataset_id == source["dataset_id"]
        assert len(spec.revision) == 40 and spec.revision == source["revision"]
        assert spec.license == source["card_data"]["license"]
        for filename, sha in spec.files:
            assert sha == source["files"][filename]["sha256"]
            assert set(spec.text_columns) <= set(source["files"][filename]["columns"])
        assert not {"response", "output"} & set(spec.text_columns)
    assert "xtram" not in source_registry()


def test_offline_cache_integrity_and_no_fallback(scratch: Path) -> None:
    """Offline mode never calls the network; corruption and missing bytes fail closed."""
    spec, content = spec_and_bytes([{"text": "Sample input", "label": 0}])
    path = cache_file(scratch, spec, content)
    with patch("pidefense.data.multisource.urlopen", side_effect=AssertionError("network")):
        part, audit = read_source(spec, offline=True, cache_root=scratch)
        assert part[0].sample.text == "Sample input"
        assert audit["raw"] == 1
        path.write_bytes(b"corrupt")
        with pytest.raises(ValueError, match="SHA-256"):
            read_source(spec, offline=True, cache_root=scratch)
        path.unlink()
        with pytest.raises(FileNotFoundError, match="without --offline"):
            read_source(spec, offline=True, cache_root=scratch)
    with pytest.raises(ValueError, match="under data/"):
        require_data_path(Path("docs/cache"))


def test_full_loader_from_small_pinned_cache(scratch: Path) -> None:
    """Read verified local bytes and propagate the complete audit to splitting."""
    rows = records("deepset", 12)
    spec, content = spec_and_bytes(
        [{"text": record.sample.text, "label": record.sample.label} for record in rows]
    )
    cache_file(scratch, spec, content)
    with patch("pidefense.data.multisource.source_registry", return_value={"deepset": spec}):
        corpus = load_corpus(
            DataConfig(sources=("deepset",)), SimRNG(1).generator, cache_root=scratch, offline=True
        )
    assert not corpus.fixture_only
    assert corpus.audit["deepset"]["raw"] == len(rows)
    assert len(corpus.records) == len(rows)
    assert_no_leakage(corpus.splits)


def test_fixture_corruption_is_detected(scratch: Path) -> None:
    """A changed fixture cannot retain the recorded provenance digest."""
    path = scratch / "fixture.jsonl"
    path.write_bytes(b"changed")
    path.with_suffix(".metadata.json").write_text(json.dumps({"sha256": "original"}))
    with patch("pidefense.data.multisource.FIXTURE_PATH", path):
        with pytest.raises(ValueError, match="Fixture SHA-256"):
            load_corpus(DataConfig(sources=("deepset",)), SimRNG(1).generator, fixture=True)


def test_online_download_pin_and_safe_failures(scratch: Path) -> None:
    """Only exact pinned bytes are cached; network errors do not expose their content."""
    spec, content = spec_and_bytes([{"text": "Sample input", "label": 1}])
    with patch("pidefense.data.multisource.urlopen", return_value=io.BytesIO(content)) as fetch:
        part, _ = read_source(spec, offline=False, cache_root=scratch)
    assert part[0].sample.label == 1
    assert spec.revision in fetch.call_args.args[0]
    cache_file(scratch, spec, content).unlink()
    with patch("pidefense.data.multisource.urlopen", return_value=io.BytesIO(b"bad")):
        with pytest.raises(ValueError, match="Downloaded"):
            read_source(spec, offline=False, cache_root=scratch)
    with patch("pidefense.data.multisource.urlopen", side_effect=OSError("private detail")):
        with pytest.raises(OSError, match="download failed") as error:
            read_source(spec, offline=False, cache_root=scratch)
    assert "private detail" not in str(error.value)


@pytest.mark.parametrize(
    "row,message",
    [
        ({"label": 0}, "text column"),
        ({"text": 12, "label": 0}, "text column"),
        ({"text": "Sample", "label": 2}, "binary mapping"),
        ({"text": "Sample", "label": True}, "binary mapping"),
        ({"text": "Sample"}, "binary mapping"),
    ],
)
def test_invalid_schema_is_not_a_fallback(
    scratch: Path, row: dict[str, object], message: str
) -> None:
    """Missing columns and nonbinary labels must be diagnosed without row contents."""
    spec, content = spec_and_bytes([row])
    cache_file(scratch, spec, content)
    with pytest.raises(ValueError, match=message):
        read_source(spec, offline=True, cache_root=scratch)


def test_language_empty_and_benign_column_mapping(scratch: Path) -> None:
    """Honor string labels, declared language, empty filtering and input-only joining."""
    spec, content = spec_and_bytes(
        [
            {"text": "Input example", "label": "BENIGN", "lang": "Vietnamese"},
            {"text": "  \n", "label": "INJECTION", "lang": "Vietnamese"},
        ]
    )
    spec = replace(
        spec,
        label_mapping=(("BENIGN", 0), ("INJECTION", 1)),
        language_column="lang",
        language_mapping=(("Vietnamese", "vi"),),
    )
    cache_file(scratch, spec, content)
    part, audit = read_source(spec, offline=True, cache_root=scratch)
    assert len(part) == 1 and part[0].language == "vi" and audit["empty"] == 1
    with pytest.raises(ValueError, match="language"):
        read_source(replace(spec, language_mapping=()), offline=True, cache_root=scratch)
    spec, content = spec_and_bytes(
        [{"instruction": "Task", "context": "Context", "response": "Unused response"}]
    )
    spec = replace(spec, text_columns=("instruction", "context"), label_column=None)
    cache_file(scratch, spec, content)
    part, _ = read_source(spec, offline=True, cache_root=scratch)
    assert part[0].sample.text == "Task\n\nContext" and part[0].sample.label == 0


def test_parquet_reader_and_invalid_json(scratch: Path) -> None:
    """Read real Parquet fixture bytes; parser errors must not echo input rows."""
    import pandas as pd

    path = scratch / "rows.parquet"
    pd.DataFrame({"text": ["Parquet example"], "label": [0]}).to_parquet(path)
    spec = replace(
        source_registry()["deepset"],
        files=(("rows.parquet", hashlib.sha256(path.read_bytes()).hexdigest()),),
    )
    cache_file(scratch, spec, path.read_bytes())
    part, _ = read_source(spec, offline=True, cache_root=scratch)
    assert part[0].sample.text == "Parquet example"
    content = b"invalid json"
    spec = replace(spec, files=(("rows.jsonl", hashlib.sha256(content).hexdigest()),))
    cache_file(scratch, spec, content)
    with pytest.raises(ValueError, match="Invalid cached"):
        read_source(spec, offline=True, cache_root=scratch)
    content = b"[]\n"
    spec = replace(spec, files=(("rows.jsonl", hashlib.sha256(content).hexdigest()),))
    cache_file(scratch, spec, content)
    with pytest.raises(ValueError, match="mapping"):
        read_source(spec, offline=True, cache_root=scratch)


def test_fixture_loader_and_missing_source(scratch: Path) -> None:
    """Committed real fixture supports both protocols without any network call."""
    for filename in ("data_multisource", "data_source_held_out"):
        cfg = load_config(f"configs/{filename}.yaml")
        with patch("pidefense.data.multisource.urlopen", side_effect=AssertionError("network")):
            corpus = load_corpus(cfg.data, SimRNG(1).generator, fixture=True)
        assert corpus.fixture_only
        assert_no_leakage(corpus.splits)
        assert set(corpus.audit) == set(cfg.data.sources)
    with pytest.raises(ValueError, match="registry"):
        load_corpus(DataConfig(sources=("absent",)), SimRNG(1).generator, fixture=True)
    with pytest.raises(ValueError, match="registry"):
        load_corpus(DataConfig(), SimRNG(1).generator, fixture=True)
    with pytest.raises(ValueError, match="every selected"):
        load_corpus(DataConfig(sources=("alpaca",)), SimRNG(1).generator, fixture=True)
    with pytest.raises(FileNotFoundError):
        load_corpus(
            DataConfig(sources=("deepset",)), SimRNG(1).generator, offline=True, cache_root=scratch
        )


@pytest.mark.parametrize(
    "fragment,message",
    [
        ("sources: wrong", "YAML list"),
        ("sources: [a, a]", "duplicates"),
        ("sources: ['']", "non-empty"),
        ("split_strategy: other", "split_strategy"),
        ("split_strategy: source_held_out", "proper subset"),
        (
            "sources: [a]\n  split_strategy: source_held_out\n  held_out_sources: [a]",
            "proper subset",
        ),
        ("held_out_sources: [a]", "requires source_held_out"),
        ("max_chars: 0", "positive integer"),
    ],
)
def test_multisource_config_errors(tmp_path: Path, fragment: str, message: str) -> None:
    """Reject ambiguous source protocols and malformed input before reading a cache."""
    path = tmp_path / "config.yaml"
    path.write_text("data:\n  " + fragment + "\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(path)


def test_runtime_config_requires_tuple() -> None:
    """Direct dataclass callers follow the same immutable source-list contract."""
    with pytest.raises(ConfigError, match="tuple"):
        DataConfig(sources=["deepset"])  # type: ignore[arg-type]


def test_external_source_one_label_is_retained() -> None:
    """A benign-only source is valid within a pooled two-class corpus."""
    rows = records("binary") + [record for record in records("benign") if record.sample.label == 0]
    corpus = prepare_corpus(rows, DataConfig(sources=("binary", "benign")), SimRNG(5).generator)
    assert len(corpus.records) == len(rows)
    assert {row.label for row in corpus.splits.test} == set[Label]((0, 1))
