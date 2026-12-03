"""Payload-free experiment lineage and artifact integrity checks."""

import hashlib
import json
import platform
import re
import subprocess
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from pidefense.data.multisource import text_hash
from pidefense.data.registry import source_registry
from pidefense.data.splits import DatasetSplits


def sha256(path: Path) -> str:
    """Hash exact file bytes, including newline convention."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def members(splits: DatasetSplits) -> dict[str, list[dict[str, Any]]]:
    """Record IDs/labels/hashes only; never persist text in metadata."""
    return {
        name: [
            {
                "source_id": row.source_id,
                "source": row.source,
                "label": row.label,
                "text_sha256": text_hash(row.text, normalized=False),
                "normalized_sha256": text_hash(row.text),
            }
            for row in getattr(splits, name)
        ]
        for name in ("train", "val", "test")
    }


def split_digest(splits: DatasetSplits) -> str:
    """Hash ordered split identities; changing text, labels, IDs or order invalidates it."""
    return hashlib.sha256(json.dumps(members(splits), sort_keys=True).encode()).hexdigest()


def git_state() -> dict[str, Any]:
    """Preserve the source commit of a trusted git archive without inventing a checkout."""
    marker = Path(".archive-commit")
    if not Path(".git").exists() and marker.exists():
        commit = marker.read_text(encoding="ascii").strip()
        if not re.fullmatch("[0-9a-f]{40}", commit):
            raise ValueError("Invalid source archive commit")
        return {"git_commit": commit, "git_dirty": None, "source_format": "git archive"}
    return {
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
    }


def provenance(
    config: dict[str, Any], seed: int, splits: DatasetSplits, budget: dict[str, Any]
) -> dict[str, Any]:
    """Snapshot config, one seed, commit/dirty, source/version hashes and split IDs."""
    versions = {}
    for package in (
        "numpy",
        "scikit-learn",
        "pandas",
        "datasets",
        "torch",
        "transformers",
        "fastapi",
        "httpx",
        "joblib",
    ):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not-installed"
    return {
        "config": config,
        "seed": seed,
        "compute_budget": budget,
        **git_state(),
        "versions": versions,
        "python": platform.python_version(),
        "source_sha256": {
            str(p): sha256(p)
            for p in sorted(
                [*Path("src/pidefense").rglob("*.py"), *Path("experiments").glob("*.py")]
            )
        },
        "sources": {name: asdict(spec) for name, spec in source_registry().items()},
        "splits": members(splits),
        "split_digest": split_digest(splits),
        "fixture_only": "fixture" in splits.origin,
    }


def write_metadata(path: Path, metadata: dict[str, Any], artifacts: list[Path]) -> None:
    """Attach exact artifact hashes to computed metadata, without serializing payloads."""
    metadata["artifact_sha256"] = {str(p): sha256(p) for p in artifacts}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8")
