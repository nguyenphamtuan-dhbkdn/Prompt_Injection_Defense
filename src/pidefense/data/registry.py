"""Verified Hugging Face source specifications; commits and file bytes are pinned."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pidefense.data.schema import Label


@dataclass(frozen=True)
class SourceSpec:
    """Map input columns to text/label; never consume upstream chatbot outputs."""

    name: str
    dataset_id: str
    revision: str
    license: str
    text_columns: tuple[str, ...]
    label_column: str | None
    label_mapping: tuple[tuple[str, Label], ...]
    languages: tuple[str, ...]
    language_column: str | None
    language_mapping: tuple[tuple[str, str], ...]
    files: tuple[tuple[str, str], ...]
    license_note: str = ""


def source_registry() -> dict[str, SourceSpec]:
    """Load reviewed specs derived from experiments/verify_m9_sources.py evidence."""
    path = Path(__file__).with_name("sources.json")
    data = cast(list[dict[str, object]], json.loads(path.read_text(encoding="utf-8")))
    result = {}
    for row in data:
        spec = SourceSpec(
            name=str(row["name"]),
            dataset_id=str(row["dataset_id"]),
            revision=str(row["revision"]),
            license=str(row["license"]),
            text_columns=tuple(cast(list[str], row["text_columns"])),
            label_column=cast(str | None, row["label_column"]),
            label_mapping=tuple(
                (str(k), cast(Label, v)) for k, v in cast(list[list[object]], row["label_mapping"])
            ),
            languages=tuple(cast(list[str], row["languages"])),
            language_column=cast(str | None, row["language_column"]),
            language_mapping=tuple(
                (str(k), str(v)) for k, v in cast(list[list[object]], row["language_mapping"])
            ),
            files=tuple((str(k), str(v)) for k, v in cast(list[list[str]], row["files"])),
            license_note=str(row.get("license_note", "")),
        )
        result[spec.name] = spec
    return result
