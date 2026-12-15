"""Expose only named local guard profiles and verified aggregate evaluation evidence."""

import csv
import json
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path, PureWindowsPath
from typing import Any

from pidefense.provenance import sha256
from pidefense.service.config import ServiceConfig


@dataclass(frozen=True)
class GuardVersion:
    """Bind a profile ID to a checkpoint, an optional cascade, and its test evidence."""

    id: str
    label: str
    checkpoint: Path
    cascade: Path | None = None
    ready: bool = False
    recall: float | None = None
    false_positive_rate: float | None = None

    def public(self) -> dict[str, Any]:
        """Expose only aggregate metrics and the name operators can select."""
        return {
            "id": self.id, "label": self.label, "available": self.ready,
            "recall": self.recall, "false_positive_rate": self.false_positive_rate,
        }

    def apply(self, config: ServiceConfig) -> ServiceConfig:
        """Use an explicit checkpoint and keep transport and access settings intact."""
        return replace(
            config, model_name="auto", checkpoint=self.checkpoint, cascade_policy=self.cascade
        )


def checked_artifact(path: Path, metadata: Path) -> None:
    """Require the referenced file to match its local evaluation manifest."""
    manifest = json.loads(metadata.read_bytes())["artifact_sha256"]
    if not isinstance(manifest, dict):
        raise ValueError("Invalid guard evaluation manifest")
    expected = next((
        digest for name, digest in manifest.items()
        if Path(PureWindowsPath(name).as_posix()).resolve() == path.resolve()
    ), None)
    if expected is None or sha256(path) != expected:
        raise ValueError("Guard evaluation artifact differs from its manifest")


def rates(csv_path: Path, variant: str) -> tuple[float, float]:
    """Read pooled E09 recall and FPR from a verified, aggregate-only report."""
    with csv_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if (
                row["group_by"] == "all" and row["group"] == "all"
                and (row.get("variant") or row["period"]) == variant
                and row.get("panel", "e09") == "e09"
            ):
                recall, fpr = float(row["recall"]), float(row["fpr"])
                if not all(isfinite(rate) and 0 <= rate <= 1 for rate in (recall, fpr)):
                    raise ValueError("Invalid guard evaluation rates")
                return recall, fpr
    raise ValueError("The guard evaluation has no pooled E09 row")


def versions(root: Path) -> dict[str, GuardVersion]:
    """List the stable A checkpoint and the named two-stage candidate."""
    base = root / "multilingual_v3/A/xlm-roberta-base"
    evaluated = base.with_name(base.name + "-evaluation")
    baseline = GuardVersion("checkpoint-a", "XLM-RoBERTa A", base)
    run = root / "web_chat_hardening/run"
    candidate = GuardVersion("two-stage", "Ứng viên hai tầng", run / "primary")

    try:
        path = evaluated / "e09_comparison.csv"
        checked_artifact(path, evaluated / "metadata.json")
        recall, fpr = rates(path, "candidate")
        baseline = replace(
            baseline, ready=(base / "metadata.json").is_file()
            and (base / "model.safetensors").is_file(), recall=recall, false_positive_rate=fpr,
        )
    except (OSError, ValueError, KeyError, TypeError):
        pass

    try:
        gate_path, web_path, metadata = (
            run / "test_gate.json", run / "web_checks.json", run / "metadata.json"
        )
        metrics_path, policy = run / "test_metrics.csv", run / "cascade.json"
        for path in (gate_path, metrics_path, run / "validation_lock.json"):
            checked_artifact(path, metadata)
        lock = json.loads((run / "validation_lock.json").read_bytes())
        variant = lock["selected"]["name"]
        recall, fpr = rates(metrics_path, variant)
        candidate = replace(candidate, recall=recall, false_positive_rate=fpr)
        if not (
            json.loads(gate_path.read_bytes())["passed"] is True
            and json.loads(web_path.read_bytes())["activated"] is True
        ):
            return {item.id: item for item in (baseline, candidate)}
        web_metadata = run / "web.metadata.json"
        checked_artifact(web_path, web_metadata)
        if json.loads(web_metadata.read_bytes())["locked_run_metadata_sha256"] != sha256(metadata):
            raise ValueError("Web Chat evidence belongs to a different evaluation")
        checked_artifact(candidate.checkpoint / "metadata.json", metadata)
        cascade = None
        if lock["selected"]["policy"]["margin"] > 0:
            checked_artifact(policy, metadata)
            cascade = policy
        candidate = replace(candidate, ready=True, cascade=cascade)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {item.id: item for item in (baseline, candidate)}


def apply_version(
    config: ServiceConfig, profiles: dict[str, GuardVersion], requested: str | None
) -> ServiceConfig:
    """Apply the scheduled approved version, falling back to the evaluated stable profile."""
    if requested is None:
        return config
    selected = profiles.get(requested)
    if selected is not None and selected.ready:
        return selected.apply(config)
    stable = profiles.get("checkpoint-a")
    return stable.apply(config) if stable is not None and stable.ready else config
