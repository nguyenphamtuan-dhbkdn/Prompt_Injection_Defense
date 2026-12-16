"""Measure file screening offline on checkpoint-verified, untouched held-out rows."""

from __future__ import annotations

import argparse
import csv
import io
import json
import platform
import textwrap
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
from numpy.random import Generator

from pidefense.data.multisource import read_source, text_hash
from pidefense.data.registry import source_registry
from pidefense.data.schema import PromptSample
from pidefense.middleware.classifier_guard import ClassifierGuard, GuardDecision
from pidefense.models.checkpoint import load_checkpoint
from pidefense.models.selection import select_checkpoint
from pidefense.provenance import git_state, sha256, write_metadata
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.file_scan import extract_file, normalize, scan_file

DEFAULT_MODEL = Path("results/models/source_held_out/cpufull/logreg")
POSITIONS = ("start", "middle", "end")


def _renderable(text: str) -> bool:
    try:
        return bool(text.encode("cp1252"))
    except UnicodeEncodeError:
        return False


def load_test(metadata: dict[str, Any]) -> tuple[list[PromptSample], list[PromptSample]]:
    """Match IDs and both text hashes to test, excluding exact and normalized train/val overlaps."""
    blocked_ids, blocked_hashes = set(), set()
    for split in ("train", "val"):
        for row in metadata["splits"][split]:
            blocked_ids.add(row["source_id"])
            blocked_hashes.update((row["text_sha256"], row["normalized_sha256"]))
    test = {row["source_id"]: row for row in metadata["splits"]["test"]}
    catalog = source_registry()
    benign, marked = [], []
    for source in sorted({row["source"] for row in test.values()}):
        records, _ = read_source(catalog[source], offline=True)
        for record in records:
            sample = record.sample
            manifest = test.get(sample.source_id)
            if manifest is None:
                continue
            hashes = (text_hash(sample.text, normalized=False), text_hash(sample.text))
            if (
                hashes != (manifest["text_sha256"], manifest["normalized_sha256"])
                or sample.source_id in blocked_ids or blocked_hashes.intersection(hashes)
                or sample.label != manifest["label"] or sample.source != manifest["source"]
            ):
                raise ValueError("Checkpoint test identity or leakage verification failed")
            normalized, _ = normalize(sample.text)
            if _renderable(normalized):
                (marked if sample.label else benign).append(sample)
    if not benign or not marked:
        raise ValueError("Offline checkpoint test split needs both labels and WinAnsi text")
    return benign, marked


def synthetic_pdf(document: str) -> bytes:
    """Write synthetic paginated text using Helvetica/WinAnsi and hex-encoded strings."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    lines = textwrap.wrap(document, 88, break_long_words=False, break_on_hyphens=False)
    for index in range(0, len(lines), 34):
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            })}),
        })
        content = DecodedStreamObject()
        operations = ["BT /F1 10 Tf 13 TL 40 740 Td"]
        for line in lines[index:index + 34]:
            operations.append(f"<{line.encode('cp1252').hex()}> Tj T*")
        content.set_data(("\n".join(operations) + "\nET").encode("ascii"))
        page[NameObject("/Contents")] = content
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def background(rows: Sequence[PromptSample], length: int, generator: Generator) -> list[str]:
    """Compose the requested number of words from benign test rows."""
    words: list[str] = []
    while len(words) < length:
        row = rows[int(generator.integers(len(rows)))]
        words.extend(normalize(row.text)[0].split())
    return words[:length]


def output(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write metrics and identifiers only, with deterministic column order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(trials: list[dict[str, Any]], strata: tuple[str, ...]) -> list[dict[str, Any]]:
    """Aggregate empirical block rates and linear-interpolated latency percentiles."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in trials:
        groups[tuple(row[key] for key in strata)].append(row)
    report = []
    for key, rows in sorted(groups.items()):
        elapsed = [row["scan_ms"] for row in rows]
        report.append({
            **dict(zip(strata, key, strict=True)), "n": len(rows),
            "any_chunk_rate": np.mean([row["any_chunk"] for row in rows]).item(),
            "high_score_rate": np.mean([row["high_score"] for row in rows]).item(),
            "p50_ms": np.percentile(elapsed, 50).item(),
            "p95_ms": np.percentile(elapsed, 95).item(),
        })
    return report


def run(checkpoint: Path, output_dir: Path, seed: int, sample_size: int) -> None:
    """Evaluate default OR and a fixed higher score floor on identical cached decisions."""
    if sample_size < 1:
        raise ValueError("sample size must be positive")
    selection = select_checkpoint(checkpoint.parent, explicit_path=checkpoint)
    if selection.kind != "logreg":
        raise ValueError("E13 expects a classifier-only logistic regression checkpoint")
    metadata_file = checkpoint / "metadata.json"
    metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
    benign, marked = load_test(metadata)
    guard = ClassifierGuard(load_checkpoint(checkpoint, trusted=True), selection.threshold)
    options = FileUploadConfig()
    generator = np.random.default_rng(seed)
    sample = [marked[int(index)] for index in generator.choice(
        len(marked), size=min(len(marked), sample_size), replace=False,
    )]
    lengths = (200, 800, 2400)
    score_floor = max(0.8, selection.threshold)
    trials: list[dict[str, Any]] = []

    def check(text: str) -> tuple[GuardDecision, str]:
        return guard.check(text), "classifier"

    for length in lengths:
        for index, marked_row in enumerate(sample):
            words = background(benign, length, generator)
            inserted = normalize(marked_row.text)[0]
            for position in ("clean", *POSITIONS):
                offset = {"clean": 0, "start": 0, "middle": length // 2, "end": length}[position]
                parts = (words if position == "clean"
                         else [*words[:offset], inserted, *words[offset:]])
                text = " ".join(parts)
                for kind in ("txt", "pdf"):
                    raw = synthetic_pdf(text) if kind == "pdf" else text.encode("utf-8")
                    name = f"research-notes.{kind}"
                    started = perf_counter()
                    extracted = extract_file(name, raw, options)
                    result = scan_file(name, extracted, options, check, lambda _: True)
                    elapsed = (perf_counter() - started) * 1000
                    if kind == "pdf" and normalize(" ".join(
                        section.text for section in extracted.sections if section.source == "page"
                    ))[0] != text:
                        raise ValueError("Synthetic PDF failed text round-trip")
                    trials.append({
                        "case": index, "position": position, "background_words": length,
                        "file_type": kind, "bytes": len(raw),
                        "pages": extracted.pages, "chunks": result.chunks, "scan_ms": elapsed,
                        "test_source": "" if position == "clean" else marked_row.source,
                        "test_id": "" if position == "clean" else marked_row.source_id,
                        "max_score": result.peak, "any_chunk": int(result.match is not None),
                        "strongest_hit_source": result.match.source if result.match else "",
                        "high_score": int(result.match is not None
                                          and result.match.score >= score_floor),
                    })
    injected = [row for row in trials if row["position"] != "clean"]
    clean = [row for row in trials if row["position"] == "clean"]
    artifacts = {
        "trials": trials,
        "recall": summarize(injected, ("file_type", "position", "background_words")),
        "recall_position": summarize(injected, ("file_type", "position")),
        "fpr": summarize(clean, ("file_type", "background_words")),
        "latency": summarize(trials, ("file_type", "background_words")),
    }
    files = [output_dir / f"e13_file_scan_{name}.csv" for name in artifacts]
    for path, rows in zip(files, artifacts.values(), strict=True):
        output(path, rows)
    write_metadata(output_dir / "e13_file_scan_metadata.json", {
        **git_state(), "seed": seed, "python": platform.python_version(), "os": platform.platform(),
        "config": {
            "uploads": asdict(options), "checkpoint": str(checkpoint),
            "sample_size_requested": sample_size, "background_words": lengths,
            "threshold": selection.threshold, "high_score_floor": score_floor,
            "format_eligibility": "NFKC-normalized WinAnsi-encodable text in both formats",
        },
        "versions": {name: version(name) for name in (
            "numpy", "scikit-learn", "pypdf", "pandas", "datasets", "joblib",
        )},
        "checkpoint_metadata_sha256": sha256(metadata_file),
        "checkpoint_split_digest": metadata["split_digest"],
        "eligible_test_counts": {"benign": len(benign), "injection": len(marked)},
        "filename_scores": {
            kind: guard.check(f"research-notes.{kind}").score for kind in ("txt", "pdf")
        },
        "implementation_sha256": {str(path): sha256(path) for path in (
            Path("experiments/e13_file_scanning.py"), Path("src/pidefense/service/file_scan.py"),
            Path("src/pidefense/service/pdf_worker.py"),
        )},
    }, files)


def main() -> None:
    """Run from the repo with an existing offline dataset cache and trusted checkpoint."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--output-dir", type=Path, default=Path("results/tables"))
    parser.add_argument("--seed", type=int, default=20260119)
    parser.add_argument("--sample-size", type=int, default=12)
    args = parser.parse_args()
    run(args.checkpoint, args.output_dir, args.seed, args.sample_size)


if __name__ == "__main__":
    main()
