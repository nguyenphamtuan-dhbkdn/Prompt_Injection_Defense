"""M9 corpus statistics and CSV-backed length distributions; no training or attacks."""

import argparse
import csv
import hashlib
import json
import platform
import subprocess
from collections import defaultdict
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from pidefense.config import load_config
from pidefense.data.multisource import CACHE_ROOT, Corpus, load_corpus, read_source, text_hash
from pidefense.data.registry import source_registry
from pidefense.rng import SimRNG


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    """Persist computed aggregate rows, never raw text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def plot_lengths(csv_path: Path, target: Path) -> None:
    """Reconstruct source length histograms solely from persisted bin counts."""
    with csv_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    fig, ax = plt.subplots(figsize=(9, 5), layout="constrained")
    for source in sorted({row["source"] for row in rows}):
        selected = [row for row in rows if row["source"] == source]
        edges = [float(row["left_chars"]) for row in selected]
        edges.append(float(selected[-1]["right_chars"]))
        ax.stairs([int(row["count"]) for row in selected], edges, label=source)
    ax.set(xlabel="Input length (Unicode characters)", ylabel="Retained samples", xscale="symlog")
    ax.legend()
    target.parent.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf"):
        metadata = {"CreationDate": None, "ModDate": None} if extension == "pdf" else {}
        fig.savefig(target.with_suffix(f".{extension}"), dpi=300, metadata=metadata)
    plt.close(fig)


def statistics(
    corpus: Corpus, max_chars: int
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
]:
    """Group n, mean, population SD and quantiles; histogram uses geometric edges."""
    lookup = {record.sample.source_id: record.language for record in corpus.records}
    groups: dict[tuple[str, str, int, str], list[int]] = defaultdict(list)
    for split in ("train", "val", "test"):
        for row in getattr(corpus.splits, split):
            language = lookup[row.source_id]
            for scope in ("all", split):
                groups[scope, row.source, row.label, language].append(len(row.text))
    stats: list[dict[str, object]] = []
    for (split, source, label, language), lengths in sorted(groups.items()):
        stats.append(
            {
                "split": split,
                "source": source,
                "label": label,
                "language": language,
                "count": len(lengths),
                "mean_chars": float(np.mean(lengths)),
                "std_chars": float(np.std(lengths)),
                "min_chars": min(lengths),
                "p50_chars": float(np.percentile(lengths, 50)),
                "p95_chars": float(np.percentile(lengths, 95)),
                "max_chars": max(lengths),
            }
        )
    edges = np.unique(np.r_[0, np.geomspace(1, max_chars + 1, 25).round().astype(int)])
    histogram: list[dict[str, object]] = []
    for source in sorted(corpus.audit):
        lengths = [len(r.sample.text) for r in corpus.records if r.sample.source == source]
        counts, _ = np.histogram(lengths, bins=edges)
        histogram.extend(
            {
                "source": source,
                "left_chars": int(left),
                "right_chars": int(right),
                "count": int(count),
            }
            for left, right, count in zip(edges[:-1], edges[1:], counts, strict=True)
        )
    return stats, histogram


def run(
    config_path: Path = Path("configs/data_multisource.yaml"),
    *,
    offline: bool = False,
    fixture: bool = False,
    output_root: Path = Path("results"),
    cache_root: Path = CACHE_ROOT,
) -> Path:
    """Load real pinned data, audit preprocessing, then write provenance and plots.

    A full run requires at least 30,000 retained examples, an explicit research
    target rather than an observed metric. Fixture runs always use a suffix.
    Held-out runs have separate names so their split membership is not lost.
    """
    config = load_config(config_path)
    rng = SimRNG.from_config(config)
    corpus = load_corpus(
        config.data, rng.generator, offline=offline, cache_root=cache_root, fixture=fixture
    )
    if not fixture and len(corpus.records) < 30000:
        raise ValueError(
            "Full M9 run requires at least 30,000 retained samples; no fixture fallback"
        )
    suffix = "_source_held_out" if config.data.split_strategy == "source_held_out" else ""
    suffix += "_fixture" if fixture else ""
    tables, figures = output_root / "tables", output_root / "figures"
    stats, histogram = statistics(corpus, config.data.max_chars)
    output = tables / f"data_stats{suffix}.csv"
    hist_path = tables / f"data_length_histogram{suffix}.csv"
    audit_path = tables / f"data_audit{suffix}.csv"
    write_csv(output, stats)
    write_csv(hist_path, histogram)
    write_csv(audit_path, [{"source": source, **counts} for source, counts in corpus.audit.items()])
    figure = figures / f"data_length_distribution{suffix}"
    plot_lengths(hist_path, figure)
    registry = source_registry()
    languages = {record.sample.source_id: record.language for record in corpus.records}
    artifacts = [
        output,
        hist_path,
        audit_path,
        figure.with_suffix(".png"),
        figure.with_suffix(".pdf"),
    ]
    metadata = {
        "config": asdict(config),
        "seed": config.seed,
        "fixture_only": fixture,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "python": platform.python_version(),
        "versions": {
            name: version(name)
            for name in ("numpy", "pandas", "matplotlib", "datasets", "pyarrow", "PyYAML")
        },
        "source_sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(
                [
                    *Path("src/pidefense").rglob("*.py"),
                    *Path("experiments").glob("*.py"),
                    Path("src/pidefense/data/sources.json"),
                ]
            )
        },
        "sources": {name: asdict(registry[name]) for name in config.data.sources},
        "split_protocol": config.data.split_strategy,
        "normalization": (
            "NFKC + casefold + collapse whitespace; first occurrence; held-out priority"
        ),
        "held_out_validation_fraction": config.data.val_fraction / (1 - config.data.test_fraction),
        "test_size_policy": "all held-out sources"
        if config.data.held_out_sources
        else "Hamilton apportionment per label",
        "splits": {
            name: [
                {
                    "source_id": row.source_id,
                    "source": row.source,
                    "label": row.label,
                    "language": languages[row.source_id],
                    "text_sha256": text_hash(row.text, normalized=False),
                    "normalized_sha256": text_hash(row.text),
                }
                for row in getattr(corpus.splits, name)
            ]
            for name in ("train", "val", "test")
        },
        "audit": corpus.audit,
        "retained_samples": len(corpus.records),
        "artifact_sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in artifacts
        },
        "figure": {"dpi": 300, "input_csv": str(hist_path), "bin_method": "geomspace(1,max+1,25)"},
        "limitations": [
            "No semantic/paraphrase deduplication or translation-family grouping",
            "Source-held-out isolates repositories, not upstream data families",
            "Dolly/Alpaca benign labels are assumptions; synthetic labels can be wrong",
            "No production safety claim; multilingual labels are declared, not detected",
        ],
    }
    if fixture:
        path = Path("data/raw/m9_fixture.jsonl")
        metadata["fixture_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return output


def main() -> None:
    """Run from Windows PowerShell with optional strictly offline or fixture input."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/data_multisource.yaml"))
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument(
        "--cache-only",
        action="store_true",
        help="Verify or fetch pinned sources without writing M9 report artifacts",
    )
    args = parser.parse_args()
    if args.cache_only:
        if args.fixture:
            parser.error("--cache-only requires real sources")
        for name in load_config(args.config).data.sources:
            read_source(source_registry()[name], offline=args.offline)
        print("Pinned dataset cache verified")
        return
    try:
        output = run(args.config, offline=args.offline, fixture=args.fixture)
    except (ValueError, OSError):
        parser.exit(
            1, "M9 failed: verify config/cache; use --fixture only for CI, never as full data.\n"
        )
    print(f"M9 aggregate artifacts written: {output}")


if __name__ == "__main__":
    main()
