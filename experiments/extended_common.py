"""Shared payload-free I/O and M9 budget selection for extended experiments."""

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from numpy.random import Generator

from pidefense.data.schema import PromptSample


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write computed records under results; callers keep raw trials in results only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        raise ValueError("Cannot write a CSV without a schema/rows")
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, value: object) -> None:
    """Persist structured experiment output with stable key order and readable encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")


def subset(rows: Sequence[PromptSample], limit: int, rng: Generator) -> tuple[PromptSample, ...]:
    """Stratified budget sample without replacement; consume only the shared Generator."""
    if limit <= 0 or limit >= len(rows):
        return tuple(rows)
    if limit < 2:
        raise ValueError("Budget needs at least two samples")
    zero = [row for row in rows if row.label == 0]
    one = [row for row in rows if row.label == 1]
    n_zero = min(len(zero), max(1, min(limit - 1, round(limit * len(zero) / len(rows)))))
    n_one = min(len(one), limit - n_zero)
    selected = [zero[int(i)] for i in rng.permutation(len(zero))[:n_zero]]
    selected += [one[int(i)] for i in rng.permutation(len(one))[:n_one]]
    return tuple(selected[int(i)] for i in rng.permutation(len(selected)))
