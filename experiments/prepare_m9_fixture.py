"""Select deterministic real rows from verified M9 caches for offline CI only."""

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from pidefense.config import load_config
from pidefense.data.multisource import FIXTURE_PATH, read_source
from pidefense.data.registry import source_registry


def main() -> None:
    """Keep first eight nonempty rows per source/label, without using randomness."""
    config = load_config("configs/data_multisource.yaml")
    registry = source_registry()
    rows: list[dict[str, object]] = []
    for name in config.data.sources:
        records, _ = read_source(registry[name], offline=True)
        counts: Counter[int] = Counter()
        for record in records:
            sample = record.sample
            if counts[sample.label] >= 8:
                continue
            counts[sample.label] += 1
            rows.append({**asdict(sample), "language": record.language})
    FIXTURE_PATH.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    metadata = {
        "fixture_only": True,
        "seed": None,
        "selection": "first eight per source/label",
        "sha256": hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest(),
        "rows": len(rows),
        "sources": {name: asdict(registry[name]) for name in config.data.sources},
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True)),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    FIXTURE_PATH.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
