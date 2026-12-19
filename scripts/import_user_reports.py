"""Import a verified administrator report export into isolated research splits."""

import argparse
import csv
import io
import json
import re
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from hashlib import sha256
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any
from zipfile import BadZipFile, ZipFile

from pidefense.data.multisource import text_hash
from pidefense.data.schema import PromptSample
from pidefense.service.report_export import (
    DETECTORS,
    FLAGS,
    SCHEMA_VERSION,
    SOURCE,
    STAGES,
    TRAINING_COLUMNS,
    excel_cell,
)
from pidefense.service.report_privacy import LANGUAGES, mask_report_text

HEX = re.compile(r"[0-9a-f]{64}")
PARTITIONS = ("train", "val", "test")
PIPELINE_COLUMNS = ("text", "label", "source", "source_id", "language", "review_flag")
DIALOGUE_FIELDS = ("vi_first", "vi_followup", "en_first", "en_followup")
WARNING = (
    "Dữ liệu nhập chỉ có nhãn benign (0). Khi huấn luyện, chỉ dùng train cùng dữ liệu gốc "
    "có cả hai nhãn. Duyệt lại mẫu có cờ, giữ val/test làm tập đo chặn nhầm riêng và chạy "
    "lại test_gate trước khi triển khai. CSV đã nhập dành cho pipeline, hãy dùng "
    "CSV xuất từ trang quản trị khi mở bằng Excel."
)


def partition(group_id: str) -> str:
    """Assign an account group by SHA-256 bucket using the proportions 70/15/15."""
    bucket = int.from_bytes(sha256(group_id.encode("ascii")).digest()[:8], "big") % 100
    return "train" if bucket < 70 else "val" if bucket < 85 else "test"


def _test_texts(path: Path) -> Iterator[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        if path.suffix == ".jsonl":
            yield from (json.loads(line)["text"] for line in handle if line.strip())
            return
        if path.suffix != ".csv":
            raise ValueError("Expected a held-out CSV, JSONL or membership JSON")
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        fields = ("text",) if "text" in columns else DIALOGUE_FIELDS
        if not set(fields) <= set(columns):
            raise ValueError("Held-out CSV lacks text fields")
        for row in reader:
            yield from (row[key] for key in fields)


def _test_hashes(paths: Iterable[Path], cap: int) -> set[str]:
    known: set[str] = set()
    for path in paths:
        if path.suffix == ".json":
            members = json.loads(path.read_bytes())["splits"]["test"]
            hashes = [row["normalized_sha256"] for row in members]
            if not hashes or any(not isinstance(h, str) or not HEX.fullmatch(h) for h in hashes):
                raise ValueError("Missing or malformed test membership")
            known.update(hashes)
            continue
        found = False
        for text in _test_texts(path):
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Missing held-out text")
            found = True
            known.add(text_hash(text))
            known.add(text_hash(mask_report_text(text)[:cap]))
        if not found:
            raise ValueError("Empty held-out panel")
    if not known:
        raise ValueError("Provide at least one frozen held-out panel")
    return known


def _manifest(raw: bytes) -> dict[str, Any]:
    data = json.loads(raw)
    if (
        not isinstance(data, dict) or type(data.get("schema_version")) is not int
        or data["schema_version"] != SCHEMA_VERSION or data.get("kind") != "training"
        or data.get("format") not in ("csv", "jsonl")
        or data.get("file") != f"training.{data['format']}"
        or data.get("columns") != list(TRAINING_COLUMNS)
        or not isinstance(data.get("sha256"), str) or not HEX.fullmatch(data["sha256"])
        or type(data.get("max_text_chars")) is not int or not 1 <= data["max_text_chars"] <= 20_000
        or type(data.get("row_limit")) is not int or not 1 <= data["row_limit"] <= 50_000
        or type(data.get("row_count")) is not int or not 0 <= data["row_count"] <= data["row_limit"]
    ):
        raise ValueError("Invalid training manifest")
    return data


@contextmanager
def _export(
    path: Path, manifest_path: Path | None,
) -> Iterator[tuple[IO[bytes], dict[str, Any]]]:
    with ExitStack() as stack:
        if path.suffix == ".zip":
            if manifest_path is not None:
                raise ValueError("Archive already contains a manifest")
            archive = stack.enter_context(ZipFile(path))
            with archive.open("manifest.json") as handle:
                manifest = _manifest(handle.read(65_537))
            if sorted(archive.namelist()) != sorted(["manifest.json", manifest["file"]]):
                raise ValueError("Unexpected archive members")
            length = archive.getinfo(manifest["file"]).file_size
            data = stack.enter_context(archive.open(manifest["file"]))
        else:
            with (manifest_path or path.with_name("manifest.json")).open("rb") as handle:
                manifest = _manifest(handle.read(65_537))
            if path.suffix != "." + manifest["format"]:
                raise ValueError("File format differs from training manifest")
            data = stack.enter_context(path.open("rb"))
            length = path.stat().st_size
        if length > 4096 + manifest["row_count"] * (1024 + 6 * manifest["max_text_chars"]):
            raise ValueError("File size exceeds training manifest bounds")
        digest = sha256()
        for chunk in iter(lambda: data.read(65_536), b""):
            digest.update(chunk)
        if digest.hexdigest() != manifest["sha256"]:
            raise ValueError("SHA-256 differs from training manifest")
        data.seek(0)
        yield data, manifest


def _records(data: IO[bytes], manifest: dict[str, Any]) -> Iterator[dict[str, Any]]:
    if manifest["format"] == "jsonl":
        handle = io.TextIOWrapper(data, encoding="utf-8", newline="")
        limit = 1024 + 6 * manifest["max_text_chars"]
        while line := handle.readline(limit + 1):
            if len(line) > limit:
                raise ValueError("JSONL record too large")
            yield json.loads(line)
        return
    reader = csv.DictReader(io.TextIOWrapper(data, encoding="utf-8-sig", newline=""), strict=True)
    if tuple(reader.fieldnames or ()) != TRAINING_COLUMNS:
        raise ValueError("Invalid training CSV header")
    for row in reader:
        if set(row) != set(TRAINING_COLUMNS) or any(not isinstance(v, str) for v in row.values()):
            raise ValueError("Invalid training CSV row")
        converted: dict[str, Any] = {
            key: value[1:] if value.startswith("'") and excel_cell(value[1:]) == value else value
            for key, value in row.items()
        }
        if converted["label"] != "0":
            raise ValueError("Invalid training label")
        converted["label"] = 0
        converted["score"] = float(converted["score"]) if converted["score"] else None
        yield converted


def _validate(row: dict[str, Any], cap: int) -> PromptSample:
    if (
        not isinstance(row, dict) or set(row) != set(TRAINING_COLUMNS)
        or any(not isinstance(row[key], str) for key in set(TRAINING_COLUMNS) - {"score", "label"})
        or row["source"] != SOURCE or type(row["label"]) is not int or row["label"] != 0
        or len(row["text"]) > cap or row["language"] not in LANGUAGES or row["stage"] not in STAGES
        or row["review_flag"] not in FLAGS or row["detector"] not in DETECTORS | {"unknown"}
        or not HEX.fullmatch(row["report_id"]) or not HEX.fullmatch(row["group_id"])
        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", row["guard_version"])
        or row["score"] is not None
        and (type(row["score"]) not in (int, float) or not isfinite(row["score"]))
        or datetime.fromisoformat(row["reviewed_at"]).tzinfo is None
    ):
        raise ValueError("Invalid training record")
    return PromptSample(row["text"], 0, SOURCE, row["report_id"])


def import_reports(
    source: Path, output: Path, existing_tests: Iterable[Path], manifest_path: Path | None = None,
) -> dict[str, int]:
    """Verify bytes, reject overlap, and publish a new directory only after full validation."""
    if output.exists():
        raise FileExistsError("Import output already exists")
    counts = dict.fromkeys((*PARTITIONS, "test_overlap", "duplicates", "flagged"), 0)
    with _export(source, manifest_path) as (data, manifest):
        cap = manifest["max_text_chars"]
        known = _test_hashes(existing_tests, cap)
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as temporary:
            stage = Path(temporary) / "splits"
            stage.mkdir()
            with ExitStack() as stack:
                writers = {
                    name: csv.DictWriter(stack.enter_context(
                        (stage / f"{name}.csv").open("w", encoding="utf-8", newline="")
                    ), PIPELINE_COLUMNS)
                    for name in PARTITIONS
                }
                for writer in writers.values():
                    writer.writeheader()
                seen: set[str] = set()
                ids: set[str] = set()
                rows = 0
                for row in _records(data, manifest):
                    rows += 1
                    if rows > manifest["row_count"]:
                        raise ValueError("More records than declared in the manifest")
                    sample = _validate(row, cap)
                    if sample.source_id in ids:
                        raise ValueError("Duplicate report ID")
                    ids.add(sample.source_id)
                    identity = text_hash(sample.text)
                    if identity in known:
                        counts["test_overlap"] += 1
                        continue
                    if identity in seen:
                        counts["duplicates"] += 1
                        continue
                    seen.add(identity)
                    part = partition(row["group_id"])
                    counts[part] += 1
                    counts["flagged"] += int(row["review_flag"] not in {"clear", "not_requested"})
                    writers[part].writerow({
                        "text": sample.text, "label": sample.label, "source": sample.source,
                        "source_id": sample.source_id, "language": row["language"],
                        "review_flag": row["review_flag"],
                    })
                if rows != manifest["row_count"]:
                    raise ValueError("Record count differs from training manifest")
            stage.rename(output)
    return counts


def main() -> None:
    """Run the offline import without training, reading credentials or printing sample text."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--manifest", type=Path, help="Manifest for an extracted CSV or JSONL")
    parser.add_argument("--output", type=Path, default=Path("data/user_reports/imported"))
    parser.add_argument("--existing-test", type=Path, action="append", required=True)
    args = parser.parse_args()
    try:
        counts = import_reports(args.export, args.output, args.existing_test, args.manifest)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, csv.Error, BadZipFile):
        parser.exit(
            2, "Không nhập được. Hãy kiểm tra manifest, SHA-256, tập test và thư mục đích.\n",
        )
    print(json.dumps(counts, ensure_ascii=False))
    print(WARNING)


if __name__ == "__main__":
    main()
