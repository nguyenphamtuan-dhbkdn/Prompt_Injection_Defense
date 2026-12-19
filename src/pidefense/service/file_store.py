"""Store owner-scoped text with bounded retention and only metadata for blocked files."""

import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from threading import Lock
from time import time
from typing import Any
from uuid import uuid4

from pidefense.middleware.classifier_guard import GuardDecision
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.file_scan import (
    Extracted,
    FileRejected,
    Scanned,
    extract_file,
    safe_filename,
    scan_file,
)
from pidefense.service.telemetry import note_error

FILE_ID = re.compile(r"[a-f0-9]{32}")


@dataclass(frozen=True)
class StoredFile:
    """Keep normalized clean text or a compact blocked-file audit record."""

    owner: str
    expires: float
    created: float
    name: str
    size: int
    content: str | None = field(default=None, repr=False)
    fingerprint: str | None = None
    reason: str | None = None


class FileStore:
    """Atomically reserve capacity and prevent cross-account or expired attachment use."""

    def __init__(self, options: FileUploadConfig, clock: Callable[[], float]) -> None:
        """Use the service clock to expire IDs and the system clock for audit timestamps."""
        self.options, self.clock = options, clock
        self._files: dict[str, StoredFile] = {}
        self._pending: dict[str, str] = {}
        self._lock = Lock()

    def _prune(self) -> None:
        now = self.clock()
        self._files = {key: entry for key, entry in self._files.items() if entry.expires > now}

    def process(
        self, owner: str, name: str, data: bytes,
        check: Callable[[str], tuple[GuardDecision, str]], fits: Callable[[str], bool],
        on_block: Callable[[Extracted, Scanned], None] | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Reserve an ID, run extraction/scanning and publish only a completed decision."""
        key, name = uuid4().hex, safe_filename(name)
        info = {"file_id": key, "name": name, "size": len(data), "pages": None, "chars": None}
        with self._lock:
            self._prune()
            owners = [entry.owner for entry in self._files.values()]
            owners.extend(self._pending.values())
            if owners.count(owner) >= self.options.max_per_user:
                return {**info, "status": "error", "error": "file_user_limit"}, 429
            if len(owners) >= self.options.max_cached:
                return {**info, "status": "error", "error": "file_capacity"}, 503
            self._pending[key] = owner
        try:
            extracted = extract_file(name, data, self.options)
            info.update(pages=extracted.pages, chars=extracted.chars)
            scanned = scan_file(name, extracted, self.options, check, fits)
            blocked = scanned.reason is not None
            entry = StoredFile(
                owner, self.clock() + self.options.ttl_seconds, time(), name, len(data),
                scanned.content, sha256(data).hexdigest() if blocked else None, scanned.reason,
            )
            with self._lock:
                if self._pending.get(key) != owner:
                    raise FileRejected("file_unavailable", 409)
                self._files[key] = entry
                del self._pending[key]
            result = {
                **info, "status": "blocked" if blocked else "clean", "score": scanned.peak,
                "hidden_chars": scanned.hidden_chars, "warnings": scanned.warnings,
                "context_source": "uploaded_file",
            }
            if blocked:
                result.update(reason=scanned.reason, detector="pdf_policy")
                if on_block is not None:
                    on_block(extracted, scanned)
            if scanned.match is not None:
                location = asdict(scanned.match)
                location.pop("decision")
                result.update(
                    detector=location.pop("detector"), trigger_score=location.pop("score"),
                    location=location,
                )
            return result, 200
        except FileRejected as exc:
            return {**info, "status": "error", "error": exc.code}, exc.http_status
        except Exception as exc:
            note_error("file_scan_failed", exc)
            return {**info, "status": "error", "error": "file_scan_failed"}, 500
        finally:
            with self._lock:
                self._pending.pop(key, None)

    def remove(self, owner: str, key: str) -> None:
        """Idempotently drop a file owned by the caller."""
        with self._lock:
            self._prune()
            entry = self._files.get(key)
            if entry is not None and entry.owner == owner:
                del self._files[key]

    def clear_account(self, owner: str) -> None:
        """Discard a revoked account's cached files and cancel publication of pending scans."""
        with self._lock:
            self._files = {key: file for key, file in self._files.items() if file.owner != owner}
            self._pending = {key: account for key, account in self._pending.items()
                             if account != owner}

    def resolve(self, owner: str, keys: Sequence[str]) -> tuple[str, ...]:
        """Fail closed for blocked, missing, foreign or stale IDs before any LLM call."""
        if len(keys) > self.options.max_per_message:
            raise FileRejected("file_message_limit", 400)
        if any(type(key) is not str or not FILE_ID.fullmatch(key) for key in keys):
            raise FileRejected("invalid_schema", 400)
        if len(set(keys)) != len(keys):
            raise FileRejected("invalid_schema", 400)
        contents = []
        with self._lock:
            self._prune()
            for key in keys:
                entry = self._files.get(key)
                if entry is None or entry.owner != owner:
                    raise FileRejected("file_unavailable", 409)
                if entry.content is None:
                    raise FileRejected("file_blocked", 409)
                contents.append(entry.content)
        return tuple(contents)
