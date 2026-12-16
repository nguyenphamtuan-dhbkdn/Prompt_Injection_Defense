"""Exercise bounded JSON Lines reads, rotation and privacy helpers."""

import json
import logging
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from time import time_ns

import pytest

from pidefense.service.json_journal import ExpiredCursor, JsonJournal, reverse_lines
from pidefense.service.telemetry import OperationalLogHandler, Telemetry, now_iso, safe_trace
from pidefense.service.telemetry_config import TelemetryConfig, redact


def test_rotation_cursor_and_malformed_lines(tmp_path: Path) -> None:
    """Resume across generations with no duplicate or missing records."""
    writer = JsonJournal(tmp_path, TelemetryConfig(max_file_bytes=1024, backups=4))
    assert writer.scan("access", lambda _: True, 2).exists is False
    stamp = now_iso()
    for item in range(12):
        assert writer.write("access", {"time": stamp, "status": 200 + item, "path": "a" * 180})
    paths = sorted(tmp_path.glob("access.*.jsonl"))
    assert len(paths) >= 3
    with paths[-1].open("ab") as stream:
        stream.write(b'{malformed}\n{"time":"not-a-time","bad":NaN}\n')
    seen = []
    cursor = ""
    while True:
        page = writer.scan("access", lambda r: "status" in r, 2, cursor=cursor)
        seen.extend(r["status"] for r in page.rows)
        if not page.cursor:
            break
        cursor = page.cursor
    assert seen == list(range(211, 199, -1))
    with pytest.raises(ExpiredCursor):
        writer.scan("access", lambda _: True, 2, cursor="11111111111111111111-abcdefabcdef.0")
    empty = tmp_path / f"error.{time_ns():020d}-abcdefabcdef.jsonl"
    empty.touch()
    scan = writer.scan("error", lambda _: True, 2)
    assert scan.exists and scan.rows == []


def test_scan_budget_and_sparse_file_memory(tmp_path: Path) -> None:
    """Read a bounded suffix of a 32 MiB file with a capped partial line."""
    writer = JsonJournal(tmp_path, TelemetryConfig(scan_bytes=32_768))
    stamp = now_iso()
    path = tmp_path / f"access.{time_ns():020d}-abcdefabcdef.jsonl"
    with path.open("wb") as stream:
        stream.seek(32 * 1024 * 1024)
        stream.write(b'\n' + json.dumps({"time": stamp, "status": 200}).encode() + b'\n')
    tracemalloc.start()
    try:
        page = writer.scan("access", lambda _: True, 2)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert page.scan_limit and page.cursor and page.rows[0]["status"] == 200
    assert peak < 512 * 1024
    next_page = writer.scan("access", lambda _: True, 2, page.cursor)
    assert next_page.rows == [] and next_page.cursor != page.cursor


def test_scan_resumes_through_cut_line() -> None:
    """Resume from complete boundaries when a budget cuts through a valid line."""
    payload = b"first line\nsecond line\nthird line\n"
    first = list(reverse_lines(BytesIO(payload), len(payload), 17))
    assert first[0][1] == b"third line"
    offset, tail = first[1]
    assert tail is None
    assert list(reverse_lines(BytesIO(payload), offset, 100)) == [
        (11, b"second line"), (0, b"first line"),
    ]


def test_retention_and_simultaneous_writers(tmp_path: Path) -> None:
    """Expire inactive streams and keep serialized rows under concurrent writes."""
    expired = tmp_path / "error.00000000000000000001-abcdefabcdef.jsonl"
    expired.touch()
    options = TelemetryConfig(directory=tmp_path, retention_days=1)
    telemetry = Telemetry(tmp_path, options, ())
    telemetry.journal.prune()
    assert not expired.exists()
    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(lambda i: telemetry.write("access", {
            "time": now_iso(), "status": i,
        }), range(15)))
    assert all(outcomes)
    page = telemetry.journal.scan("access", lambda _: True, 20)
    assert {row["status"] for row in page.rows} == set(range(15))


def test_modes_redaction_and_telemetry_failure(tmp_path: Path) -> None:
    """Mask IPv4 and IPv6, hash with a configured secret, and isolate bad disks."""
    default = Telemetry(tmp_path, TelemetryConfig(), ())
    assert default.ip("192.0.2.77") == "192.0.2.0/24"
    assert default.ip("2001:db8::42%eth0") == "2001:db8::/64"
    assert default.ip("malformed") is None
    salted = Telemetry(tmp_path, TelemetryConfig(ip_mode="hash", ip_salt="salt-" * 4), ())
    assert salted.ip("2001:db8:0::1") == salted.ip("2001:db8::1")
    assert len(salted.ip("192.0.2.77") or "") == 24
    full = Telemetry(tmp_path, TelemetryConfig(ip_mode="full"), ())
    assert full.ip("192.0.2.77") == "192.0.2.77"
    with pytest.raises(ValueError, match="SALT"):
        TelemetryConfig(ip_mode="hash")
    with pytest.raises(ValueError, match="retention"):
        TelemetryConfig(retention_days=0)
    with pytest.raises(ValueError, match="boolean"):
        TelemetryConfig(mask_top_users=1)  # type: ignore[arg-type]
    masked = redact("a@example.org\r\n+84 900 000 001\tBearer unsafe AUTHORIZATION=secret")
    for value in ("@", "unsafe", "secret", "\r", "\n", "\t", "900"):
        assert value not in masked
    assert redact("explicit super secret", ("super secret",)) == "explicit [đã che]"
    try:
        raise ValueError("a@example.org\npassword=secret")
    except ValueError as exc:
        trace = safe_trace(exc.__traceback__, ())
        handler = OperationalLogHandler(default)
        assert trace and Path(__file__).name in trace and "secret" not in trace
        record = logging.LogRecord("test", logging.ERROR, __file__, 5, "hidden", (), None)
        handler.emit(record)
    invalid_dir = tmp_path / "is-a-file"
    invalid_dir.touch()
    unavailable = Telemetry(invalid_dir, TelemetryConfig(), ())
    assert not unavailable.write("access", {"time": now_iso(), "status": 200})
