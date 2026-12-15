"""Load an offline-calibrated two-stage policy bound to exact local checkpoints."""

import json
import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from pidefense.middleware.classifier_guard import review_interval
from pidefense.models.selection import model_kind


@dataclass(frozen=True)
class CascadePolicy:
    """Paths and checkpoint metadata hashes fix the identity of the calibrated pair."""

    primary_metadata_sha256: str
    reviewer_checkpoint: Path
    reviewer_metadata_sha256: str
    margin: float
    reviewer_threshold: float
    primary_kind: str = "distilbert"
    reviewer_kind: str = "bert"

    @classmethod
    def from_file(cls, path: Path) -> "CascadePolicy":
        """Read a strict local JSON policy and reject malformed operating points."""
        value = json.loads(path.read_text(encoding="utf-8"))
        required = set(cls.__dataclass_fields__) - {"primary_kind", "reviewer_kind"}
        if not isinstance(value, dict) or value.keys() not in (
            required, set(cls.__dataclass_fields__)
        ):
            raise ValueError("Invalid cascade policy fields")
        kinds = (value.get("primary_kind", "distilbert"), value.get("reviewer_kind", "bert"))
        if any(not isinstance(kind, str) for kind in kinds):
            raise ValueError("Cascade model families must be strings")
        primary_kind, reviewer_kind = map(model_kind, kinds)
        if "auto" in (primary_kind, reviewer_kind):
            raise ValueError("Cascade policy must identify both concrete model families")
        for name in ("primary_metadata_sha256", "reviewer_metadata_sha256"):
            if not isinstance(value[name], str) or not re.fullmatch(r"[0-9a-f]{64}", value[name]):
                raise ValueError("Cascade requires checkpoint metadata SHA-256 hashes")
        reviewer = value["reviewer_checkpoint"]
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("Cascade requires a reviewer checkpoint path")
        margin, threshold = value["margin"], value["reviewer_threshold"]
        if type(margin) not in (int, float) or type(threshold) not in (int, float):
            raise ValueError("Cascade margin and reviewer threshold must be numeric")
        review_interval(0.5, margin)
        if not isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Cascade reviewer threshold must be finite and in [0, 1]")
        return cls(
            value["primary_metadata_sha256"],
            Path(reviewer),
            value["reviewer_metadata_sha256"],
            float(margin),
            float(threshold),
            primary_kind,
            reviewer_kind,
        )
