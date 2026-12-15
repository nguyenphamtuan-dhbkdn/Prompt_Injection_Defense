"""Select a deployable threshold from a validation score CSV, without test inputs."""

import argparse
import csv
import json
from dataclasses import asdict
from pathlib import Path

from pidefense.eval.operating import select_threshold


def main() -> None:
    """Report the highest validation recall at or below the requested false-positive cap."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--max-fpr", type=float, default=0.05)
    args = parser.parse_args()
    with args.validation.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    point = select_threshold(
        [int(row["label"]) for row in rows], [float(row["score"]) for row in rows], args.max_fpr
    )
    print(json.dumps({**asdict(point), "max_fpr": args.max_fpr, "n": len(rows)}))


if __name__ == "__main__":
    main()
