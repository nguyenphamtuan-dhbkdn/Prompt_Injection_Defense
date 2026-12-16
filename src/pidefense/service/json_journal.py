"""Rotating JSON Lines with stable generation identifiers and bounded reverse reads."""

import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from threading import Lock
from time import time, time_ns
from typing import BinaryIO, Literal
from uuid import uuid4

from pidefense.service.telemetry_config import TelemetryConfig

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

LogKind = Literal["access", "error", "guard", "audit"]
LogRow = dict[str, str | int | float | None]
BLOCK = 16_384
MAX_LINE = 8_192
GENERATION = r"[0-9]{20}-[a-f0-9]{12}"
_CURSOR = re.compile(rf"({GENERATION})\.([0-9]{{1,9}})")


class ExpiredCursor(ValueError):
    """The referenced generation disappeared during rotation or retention."""


@dataclass(frozen=True)
class Scan:
    """A bounded page, possibly ending before the entire filter was evaluated."""

    rows: list[LogRow]
    cursor: str | None
    exists: bool
    scan_limit: bool = False


@contextmanager
def writer_lock(path: Path) -> Iterator[None]:
    """Take a non-blocking OS lock that is released if the worker exits."""
    with path.open("a+b") as lock:
        lock.seek(0)
        if sys.platform == "win32":
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def reverse_lines(
    handle: BinaryIO, end: int, budget: int
) -> Iterator[tuple[int, bytes | None]]:
    """Read right-to-left, retaining at most one capped line between blocks."""
    start = max(0, end - budget)
    tail = b""
    discard = False
    if end:
        handle.seek(end - 1)
        discard = handle.read(1) != b"\n"
    position = end
    while position > start:
        length = min(BLOCK, position - start)
        position -= length
        handle.seek(position)
        block = handle.read(length)
        parts = (block + tail).split(b"\n")
        right = position + len(block) + len(tail)
        for line in reversed(parts[1:]):
            right -= len(line) + 1
            if not discard and 0 < len(line) <= MAX_LINE:
                yield right + 1, line
            discard = False
        tail = parts[0]
        if len(tail) > MAX_LINE:
            tail = b""
            discard = True
    if start:
        # When the budget cuts through a row, resume at a known line boundary if possible.
        resume = start + len(tail) + 1
        yield resume if not discard and resume < end else start, None
    elif not discard and tail:
        yield 0, tail


class JsonJournal:
    """Keep a fixed set of streams and identify pages by generation and byte offset."""

    def __init__(self, directory: Path, config: TelemetryConfig) -> None:
        """Resolve the server-configured directory without requiring it at startup."""
        self.directory = directory.resolve()
        self.config = config
        self.locks = {kind: Lock() for kind in ("access", "error", "guard", "audit")}

    def _files(self, kind: LogKind, cutoff: float) -> list[tuple[str, Path]]:
        pattern = re.compile(rf"{kind}\.({GENERATION})\.jsonl")
        files = []
        try:
            for path in self.directory.iterdir():
                match = pattern.fullmatch(path.name)
                if match and not path.is_symlink() and path.is_file():
                    files.append((match[1], path))
        except FileNotFoundError:
            return []
        return sorted(
            ((key, path) for key, path in files if int(key[:20]) / 1e9 >= cutoff),
            reverse=True,
        )

    def write(self, kind: LogKind, row: LogRow) -> bool:
        """Serialize writers across processes, rotate by bytes, and prune expired files."""
        serialized = (json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        if len(serialized) > min(MAX_LINE, self.config.max_file_bytes):
            return False
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.locks[kind], writer_lock(self.directory / f".{kind}.lock"):
            files = self._files(kind, 0)
            cutoff = time() - self.config.retention_days * 86400
            current = [entry for entry in files if int(entry[0][:20]) / 1e9 >= cutoff]
            path = current[0][1] if current else None
            if path is None or path.stat().st_size + len(serialized) > self.config.max_file_bytes:
                generation = f"{time_ns():020d}-{uuid4().hex[:12]}"
                path = self.directory / f"{kind}.{generation}.jsonl"
                current.insert(0, (generation, path))
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(descriptor, "ab") as log:
                log.write(serialized)
            keep = {path for _, path in current[: self.config.backups + 1]}
            for _, old in files:
                if old not in keep:
                    try:
                        old.unlink(missing_ok=True)
                    except PermissionError:
                        # Windows readers can temporarily hold a file open.
                        continue
        return True

    def prune(self) -> None:
        """Expire inactive generations independently of writes to their streams."""
        cutoff = time() - self.config.retention_days * 86400
        for kind in ("access", "error", "guard", "audit"):
            try:
                with self.locks[kind], writer_lock(self.directory / f".{kind}.lock"):
                    for key, path in self._files(kind, 0):
                        if int(key[:20]) / 1e9 < cutoff:
                            path.unlink(missing_ok=True)
            except OSError:
                continue

    def scan(
        self, kind: LogKind, accept: Callable[[LogRow], bool], limit: int, cursor: str = ""
    ) -> Scan:
        """Stop at the row or byte budget, skipping invalid and oversized JSON Lines."""
        cutoff = time() - self.config.retention_days * 86400
        files = self._files(kind, cutoff)[: self.config.backups + 1]
        match = _CURSOR.fullmatch(cursor) if cursor else None
        if cursor and not match:
            raise ValueError("invalid_cursor")
        if match:
            generations = [key for key, _ in files]
            if match[1] not in generations:
                raise ExpiredCursor
            files = files[generations.index(match[1]):]
        rows: list[LogRow] = []
        budget = self.config.scan_bytes
        for index, (key, path) in enumerate(files):
            try:
                with path.open("rb") as handle:
                    size = handle.seek(0, os.SEEK_END)
                    end = int(match[2]) if match and index == 0 else size
                    if end > size:
                        raise ValueError("invalid_cursor")
                    if budget == 0 and end:
                        return Scan(rows, f"{key}.{end}", True, True)
                    for offset, line in reverse_lines(handle, end, budget):
                        if line is None:
                            return Scan(rows, f"{key}.{offset}", True, True)
                        try:
                            row = json.loads(line)
                            if isinstance(row, dict):
                                for value in row.values():
                                    if isinstance(value, str):
                                        value.encode("utf-8")
                        except (ValueError, UnicodeError, RecursionError):
                            continue
                        stamp = row.get("time") if isinstance(row, dict) else None
                        if (
                            isinstance(stamp, str)
                            and all(
                                (isinstance(value, str | int) or value is None)
                                or (isinstance(value, float) and isfinite(value))
                                for value in row.values()
                            )
                            and accept(row)
                        ):
                            if len(rows) == limit:
                                return Scan(rows, f"{key}.{offset + len(line) + 1}", True)
                            rows.append(row)
                    budget -= end
            except FileNotFoundError:
                if match and index == 0:
                    raise ExpiredCursor from None
        return Scan(rows, None, bool(files))
