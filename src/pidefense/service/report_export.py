"""Build bounded, audited report archives with no raw content in operational logs."""

import csv
import hmac
import io
import json
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from time import monotonic
from typing import BinaryIO
from unicodedata import normalize
from zipfile import ZIP_DEFLATED, ZipFile

from pidefense.data.schema import text_identity
from pidefense.service.config import ServiceConfig
from pidefense.service.report_privacy import LANGUAGES, mask_report_text
from pidefense.service.web_store import REPORT_EXPORT_KEY, WebStore

SCHEMA_VERSION = 1
SOURCE = "user_report_fp"
TRAINING_COLUMNS = (
    "text", "label", "source", "language", "stage", "report_id", "reviewed_at", "guard_version",
    "detector", "score", "group_id", "review_flag",
)
METADATA_COLUMNS = ("report_id", "created_at", "stage", "language", "reason", "status", "outcome",
                    "reviewed_at")
FLAGS = {"not_requested", "clear", "high_score", "rule_match", "not_checked_length", "check_failed"}
STAGES = {"input", "output", "file"}
DETECTORS = {
    "classifier", "classifier_review", "anomaly", "ensemble", "rule", "pdf_policy",
    "output_filter", "length_limit",
}
EXCLUSIONS = (
    "no_consent", "consent_withdrawn", "unreviewed", "other_outcome", "content_deleted",
    "content_expired", "blank_content", "duplicate", "row_limit",
)
# This CASE also controls whether SQLite returns the prompt column to Python.
_ELIGIBILITY = """CASE
    WHEN consented_at IS NULL THEN 'no_consent'
    WHEN consent_withdrawn_at IS NOT NULL THEN 'consent_withdrawn'
    WHEN reviewed IS NULL OR outcome IS NULL THEN 'unreviewed'
    WHEN outcome <> 'false_positive' THEN 'other_outcome'
    WHEN removed_reason = 'content_expired' OR
         (prompt IS NOT NULL AND content_expires <= ?) THEN 'content_expired'
    WHEN prompt IS NULL OR content_expires IS NULL THEN 'content_deleted'
END"""

Cell = str | int | float | None


@dataclass(frozen=True)
class ExportRequest:
    """Choose the export schema, representation and server-validated filters."""

    kind: str
    format: str
    start: int | None
    end: int | None
    stage: str
    language: str
    recheck: bool

    def __post_init__(self) -> None:
        """Validate an inclusive lower and exclusive upper UTC timestamp."""
        if (
            self.kind not in {"metadata", "training"} or self.format not in {"csv", "jsonl"}
            or self.stage not in STAGES | {""} or self.language not in LANGUAGES | {""}
            or self.kind == "metadata" and (self.recheck or self.format != "csv")
            or any(t is not None and not 0 <= t <= 253_402_300_799 for t in (self.start, self.end))
            or self.start is not None and self.end is not None and self.start >= self.end
        ):
            raise ValueError("invalid_export_filters")


def utc(timestamp: int | None) -> str | None:
    """Encode stored Unix seconds as interoperable ISO 8601 UTC strings."""
    return datetime.fromtimestamp(timestamp, UTC).isoformat() if timestamp is not None else None


def excel_cell(value: Cell) -> Cell:
    """Protect spreadsheet formulas even after leading whitespace or normalization."""
    if isinstance(value, str):
        normalized = normalize("NFKC", value)
        if (
            value.startswith("'") or normalized.startswith(("\t", "\n", "\r"))
            or normalized.lstrip().startswith(("=", "+", "-", "@"))
        ):
            return "'" + value
    return value


def _pseudonym(key: bytes, namespace: str, value: str) -> str:
    return hmac.digest(key, f"{namespace}:{value}".encode(), "sha256").hex()


def _rows(
    db: sqlite3.Connection, options: ExportRequest, now: int,
) -> Iterator[sqlite3.Row]:
    metadata = "reports.event_id, reports.created, stage, language, reason, reviewed, outcome"
    query = f"SELECT {metadata}"
    args: list[Cell] = []
    if options.kind == "training":
        query += (
            f", ({_ELIGIBILITY}) AS excluded, CASE WHEN ({_ELIGIBILITY}) IS NULL "
            "THEN prompt END AS export_text, reports.details, events.owner, accounts.name "
        )
        args.extend((now, now))
    query += " FROM reports JOIN events ON events.id=reports.event_id"
    if options.kind == "training":
        query += " LEFT JOIN accounts ON accounts.id=events.owner"
    query += " WHERE 1"
    for field, op, value in (
        ("reports.created", ">=", options.start), ("reports.created", "<", options.end),
        ("events.stage", "=", options.stage or None), ("reports.language", "=", options.language
                                                       or None),
    ):
        if value is not None:
            query += f" AND {field}{op}?"
            args.append(value)
    yield from db.execute(query + " ORDER BY reports.created DESC, reports.event_id DESC", args)


def _training_row(
    row: sqlite3.Row, key: bytes, masked: str, flag: str, label: int,
) -> dict[str, Cell]:
    details = json.loads(row["details"] or "{}")
    score = details.get("score")
    version = details.get("version")
    detector = details.get("detector")
    return {
        "text": masked, "label": label, "source": SOURCE, "language": row["language"],
        "stage": row["stage"], "report_id": _pseudonym(key, "report", row["event_id"]),
        "reviewed_at": utc(row["reviewed"]), "guard_version": version or "unknown",
        "detector": detector if detector in DETECTORS else "unknown",
        "score": score if type(score) in (int, float) and isfinite(score) else None,
        "group_id": _pseudonym(key, "account", row["owner"]), "review_flag": flag,
    }


def _metadata_row(row: sqlite3.Row, key: bytes) -> dict[str, Cell]:
    return {
        "report_id": _pseudonym(key, "report", row["event_id"]), "created_at": utc(row["created"]),
        "stage": row["stage"], "language": row["language"], "reason": row["reason"],
        "status": "pending" if row["reviewed"] is None else "reviewed", "outcome": row["outcome"],
        "reviewed_at": utc(row["reviewed"]),
    }


def _data_rows(
    db: sqlite3.Connection, key: bytes, options: ExportRequest, config: ServiceConfig,
    now: int, manifest: dict[str, object], recheck: Callable[[str], str], deadline: float,
) -> Iterator[dict[str, Cell]]:
    excluded = dict.fromkeys(EXCLUSIONS, 0)
    manifest["excluded"] = excluded
    emitted = redacted = matched = 0
    seen: set[bytes] = set()
    label = 0 if config.report_export_label == "benign" else config.report_export_label
    for row in _rows(db, options, now):
        if monotonic() >= deadline:
            raise TimeoutError("report_export_timeout")
        matched += 1
        training = options.kind == "training"
        if training and row["excluded"]:
            excluded[row["excluded"]] += 1
            continue
        if training:
            raw = row["export_text"]
            masked = mask_report_text(raw, (row["event_id"], row["owner"], row["name"] or ""))
            limited = masked[:config.report_export_max_chars]
            identity = text_identity(limited)
            if not identity:
                excluded["blank_content"] += 1
                continue
            digest = sha256(identity.encode()).digest()
            if digest in seen:
                excluded["duplicate"] += 1
                continue
        if emitted >= config.report_export_limit:
            excluded["row_limit"] += 1
            continue
        emitted += 1
        if training:
            seen.add(digest)
            redacted += int(masked != raw)
            flag = recheck(limited) if options.recheck else "not_requested"
            yield _training_row(row, key, limited, flag, label)
        else:
            yield _metadata_row(row, key)
    manifest.update(row_count=emitted, redacted_samples=redacted, matched_reports=matched)


def write_report_export(
    target: BinaryIO, store: WebStore, config: ServiceConfig, actor: str, options: ExportRequest,
    recheck: Callable[[str], str],
) -> int:
    """Write a ZIP incrementally and commit the metadata-only audit before any download."""
    now = int(datetime.now(UTC).timestamp())
    deadline = monotonic() + 90
    columns = TRAINING_COLUMNS if options.kind == "training" else METADATA_COLUMNS
    filename = f"{options.kind}.{options.format}"
    digest = sha256()
    manifest: dict[str, object] = {
        "schema_version": SCHEMA_VERSION, "exported_at": utc(now), "actor": actor,
        "kind": options.kind, "format": options.format, "file": filename, "columns": columns,
        "filters": {name: getattr(options, name) for name in ("start", "end", "stage", "language")},
        "recheck": options.recheck, "max_text_chars": config.report_export_max_chars,
        "row_limit": config.report_export_limit,
    }
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive, store.connect() as db:
        db.execute("BEGIN")
        db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        key = bytes.fromhex(db.execute("SELECT value FROM settings WHERE key=?",
                                       (REPORT_EXPORT_KEY,)).fetchone()[0])
        with archive.open(filename, "w", force_zip64=True) as dataset:
            def write(chunk: bytes) -> None:
                digest.update(chunk)
                dataset.write(chunk)

            if options.format == "csv":
                buffer = io.StringIO(newline="")
                writer = csv.writer(buffer)
                write(b"\xef\xbb\xbf")
                writer.writerow(columns)
                write(buffer.getvalue().encode())
            for row in _data_rows(db, key, options, config, now, manifest, recheck, deadline):
                if options.format == "csv":
                    buffer.seek(0)
                    buffer.truncate()
                    writer.writerow(excel_cell(row[column]) for column in columns)
                    write(buffer.getvalue().encode())
                else:
                    write((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode())
        manifest["sha256"] = digest.hexdigest()
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        db.commit()
    audit = {key: manifest[key] for key in ("kind", "format", "filters", "row_count", "sha256")}
    with store.connect() as db:
        store.audit(db, actor, "report_exported", json.dumps(audit, separators=(",", ":")), now)
    length = target.tell()
    target.seek(0)
    return length
