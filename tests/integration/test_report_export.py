"""Verify opt-in report exports, privacy, integrity and isolated imports."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import subprocess
import sys
import tracemalloc
from collections.abc import Iterator
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryFile
from time import time
from typing import TYPE_CHECKING, Any
from zipfile import ZipFile

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.data.multisource import text_hash
from pidefense.middleware.classifier_guard import ClassifierGuard, GuardDecision
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.report_export import TRAINING_COLUMNS, ExportRequest, write_report_export
from pidefense.service.telemetry_config import TelemetryConfig
from pidefense.service.web_store import BlockEvidence, WebStore

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

Service = tuple["TestClient", WebStore, ServiceConfig]
ADMIN = "export-test-admin-token-for-fixture"
EXPORT = "/v1/admin/reports/export"
AJAX = {"X-PI-Defense-Request": "web"}
ADMIN_HEADERS = AJAX | {"Authorization": f"Bearer {ADMIN}"}
OPTIONS = {"kind": "training", "format": "jsonl", "stage": "", "language": "", "recheck": False}


@pytest.fixture
def service(tmp_path: Path) -> Iterator[Service]:
    """Start the Web Chat service against a temporary store and neutral doubles."""
    client_class = pytest.importorskip("fastapi.testclient").TestClient
    path = tmp_path / "reports.sqlite3"
    config = ServiceConfig(
        TOKEN, web_admin_token=ADMIN, web_database=path,
        report_export_rate_per_minute=8, telemetry=TelemetryConfig(directory=tmp_path / "logs"),
    )
    app = create_app(config, engine=ServiceEngine(config, UnitDetector(), UnitClient(), 0.5),
                     backend_probe=False)
    store = WebStore(path, config)
    store.set_reports_enabled("administrator", True)
    with client_class(app) as client:
        yield client, store, config


def _report(
    store: WebStore, index: int, prompt: str, *, owner: str = "sample-account",
    outcome: str | None = "false_positive", consent: bool = True, stage: str = "input",
) -> str:
    event = f"{index:032x}"
    details = {"detector": "classifier", "score": 0.95, "version": "checkpoint-a"}
    assert store.record(event, owner, "blocked", 200, stage, 0, BlockEvidence(prompt, details))
    assert store.report(owner, event, "ordinary_question", "", consent) == "received"
    if outcome:
        assert store.review("administrator", event, outcome)
    return event


def _archive(content: bytes) -> tuple[bytes, dict[str, Any]]:
    with ZipFile(io.BytesIO(content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        data = archive.read(manifest["file"])
        assert manifest["sha256"] == sha256(data).hexdigest()
    return data, manifest


def test_consent_filters_audit_and_private_content(
    service: Service, capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    """Enforce admin access, count exclusions, and keep raw identifiers out of output and logs."""
    client, store, _ = service
    user = store.create_account("administrator", "samplelogin", "user", 12)
    user_headers = AJAX | {"Authorization": f"Bearer {user['token']}"}
    reviewer = store.create_account("administrator", "reviewer", "reviewer", 12)
    reviewer_headers = AJAX | {"Authorization": f"Bearer {reviewer['token']}"}
    assert client.post(EXPORT, json=OPTIONS).status_code == 401
    assert client.post(EXPORT, json=OPTIONS, headers=user_headers).status_code == 403
    assert client.post(EXPORT, json=OPTIONS, headers=reviewer_headers).status_code == 403
    assert client.post(EXPORT, json=OPTIONS, headers={
        "Authorization": f"Bearer {ADMIN}",
    }).status_code == 403
    assert client.post(EXPORT, json=OPTIONS, headers=ADMIN_HEADERS | {
        "Sec-Fetch-Site": "cross-site",
    }).status_code == 403
    assert client.post(EXPORT, json=OPTIONS | {"start": True}, headers=ADMIN_HEADERS).status_code \
        == 400

    prompt = ("Xin chào, bạn có thể giúp tôi?\nrestricted privacy-sentinel, "
              "a@example.test, +84 912 345 678, token=secret-test-token, "
              '{"api_key":"synthetic-json-credential"}, 192.0.2.5:443, 2001:db8::1, '
              "4111 1111 1111 1111; Địa chỉ: 8 Đường An Bình")
    chat = client.post("/v1/web/chat", headers=user_headers, json={
        "session_id": "one", "user_message": prompt + f"\nsamplelogin {user['id']}",
    }).json()
    event = chat["request_id"]
    body = {"request_id": event, "reason": "ordinary_question"}
    assert client.post("/v1/web/reports", headers=user_headers, json=body | {
        "training_consent": "true",
    }).status_code == 400
    assert client.post("/v1/web/reports", headers=user_headers,
                       json=body | {"training_consent": True}).status_code == 200
    assert client.post("/v1/admin/reports/review", headers=ADMIN_HEADERS, json={
        "request_id": event, "outcome": "false_positive",
    }).status_code == 200
    assert client.get("/v1/web/reports", headers=user_headers).json()["reports"][0][
        "training_consent"
    ] is True
    _report(store, 1, "Xin chào, bạn", consent=False)
    _report(store, 2, "Xin chào, bạn", outcome=None)
    _report(store, 3, "Xin chào, bạn", outcome="correct_block")
    _report(store, 4, "Xin chào, bạn", outcome="inconclusive")
    deleted = _report(store, 5, "Xin chào, bạn")
    expired = _report(store, 6, "Xin chào, bạn")
    withdrawn = _report(store, 8, "Xin chào, bạn", owner=user["id"])
    assert client.post("/v1/web/reports/withdraw-consent", headers=user_headers,
                       json={"request_id": deleted}).status_code == 404
    for _ in range(2):
        assert client.post("/v1/web/reports/withdraw-consent", headers=user_headers,
                           json={"request_id": withdrawn}).status_code == 200
    assert store.purge_report_content("administrator", deleted)
    with store.connect() as db:
        db.execute("UPDATE reports SET content_expires=? WHERE event_id=?",
                   (int(time()) - 1, expired))
        assert db.execute("SELECT consented_at FROM reports WHERE event_id=?",
                          (event,)).fetchone()[0] is not None

    response = client.post(EXPORT, json=OPTIONS | {"recheck": True}, headers=ADMIN_HEADERS)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data, manifest = _archive(response.content)
    assert manifest["actor"] == "administrator"
    assert manifest["schema_version"] == 1
    assert datetime.fromisoformat(manifest["exported_at"]).utcoffset() is not None
    assert manifest["matched_reports"] == 8 and manifest["row_count"] == 1
    assert manifest["redacted_samples"] == 1
    assert manifest["excluded"] == {
        "no_consent": 1, "consent_withdrawn": 1, "unreviewed": 1, "other_outcome": 2,
        "content_deleted": 1, "content_expired": 1, "blank_content": 0, "duplicate": 0,
        "row_limit": 0,
    }
    sample = json.loads(data)
    assert tuple(sample) == TRAINING_COLUMNS
    assert sample["label"] == 0 and sample["language"] == "vi"
    assert sample["review_flag"] == "high_score"
    assert sample["text"].startswith("Xin chào, bạn có thể giúp tôi?\n")
    for redaction in ("EMAIL", "PHONE", "TOKEN", "IP", "CARD", "ADDRESS", "ID"):
        assert f"[{redaction}]" in sample["text"]
    for secret in ("samplelogin", user["id"], "a@example.test", "secret-test-token", event,
                   "synthetic-json-credential", "192.0.2.5", "2001:db8::1", "An Bình", "4111"):
        assert secret not in data.decode()

    stats, stats_manifest = _archive(client.post(EXPORT, headers=ADMIN_HEADERS, json=OPTIONS | {
        "kind": "metadata", "format": "csv", "language": "vi", "stage": "input",
        "start": int(time()) - 100, "end": int(time()) + 100,
    }).content)
    assert stats_manifest["row_count"] == 8 and b"privacy-sentinel" not in stats
    with store.connect() as db:
        audit = db.execute(
            "SELECT actor,target FROM admin_audit WHERE action='report_exported' ORDER BY id",
        ).fetchall()
    assert len(audit) == 2 and audit[0]["actor"] == manifest["actor"]
    assert json.loads(audit[0]["target"]) == {
        k: manifest[k] for k in ("kind", "format", "filters", "row_count", "sha256")
    }
    assert "privacy-sentinel" not in str([dict(row) for row in audit])
    assert "privacy-sentinel" not in capsys.readouterr().out
    for journal in (tmp_path / "logs").glob("*.jsonl"):
        assert b"privacy-sentinel" not in journal.read_bytes()
    store.expire()
    _, after_expiry = _archive(client.post(EXPORT, headers=ADMIN_HEADERS, json=OPTIONS).content)
    assert after_expiry["excluded"]["content_expired"] == 1


def test_excel_roundtrip_stable_grouping_and_existing_test(
    service: Service, tmp_path: Path,
) -> None:
    """Roundtrip both formats, preserve benign Unicode and keep duplicate test text out."""
    client, store, _ = service
    text = 'Xin chào, "bạn"!\r\nBạn có thể giúp tôi?'
    prompts = [prefix + text for prefix in ("=", "+", "-", "@")]
    prompts.extend(("\tXin chào, bạn!", "\nXin chào, tôi!", "'Xin chào, mình!"))
    for index, prompt in enumerate(prompts, 1):
        _report(store, index, prompt)
    _report(store, 20, prompts[3].upper(), owner="other-account")
    _report(store, 21, "Xin chào, kiểm tra email a@example.test", owner="held-out-account")
    _report(store, 22, "Another held-out sample", owner="held-out-account")
    datasets = {}
    for fmt in ("csv", "jsonl"):
        response = client.post(EXPORT, headers=ADMIN_HEADERS, json=OPTIONS | {"format": fmt})
        data, manifest = _archive(response.content)
        assert manifest["row_count"] == 9 and manifest["excluded"]["duplicate"] == 1
        archive = tmp_path / f"{fmt}.zip"
        archive.write_bytes(response.content)
        datasets[fmt] = archive
        if fmt == "csv":
            assert data.startswith(b"\xef\xbb\xbf")
            rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))
            assert {item["text"] for item in rows if item["text"].startswith("'")} == {
                "'" + item for item in prompts if item != prompts[3]
            } | {"'" + prompts[3].upper()}
        else:
            assert {json.loads(line)["text"] for line in data.splitlines()} >= set(
                prompts[:3] + [prompts[3].upper(), *prompts[4:]],
            )

    existing = tmp_path / "frozen-test.jsonl"
    existing.write_text('{"text":"Xin chào, kiểm tra email b@example.test"}\n', encoding="utf-8")
    members = tmp_path / "frozen-members.json"
    members.write_text(json.dumps({"splits": {"test": [
        {"normalized_sha256": text_hash("another  held-out sample")},
    ]}}), encoding="utf-8")
    first, second = tmp_path / "first", tmp_path / "second"

    def imported(source: Path, output: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run([
            sys.executable, "-X", "utf8", "scripts/import_user_reports.py", str(source),
            "--output", str(output), "--existing-test", str(existing), "--existing-test",
            str(members),
        ], capture_output=True, text=True, encoding="utf-8", check=False)

    left, right = imported(datasets["jsonl"], first), imported(datasets["csv"], second)
    assert left.returncode == right.returncode == 0, (left.stderr, right.stderr)
    assert "chỉ có nhãn benign" in left.stdout
    counts = json.loads(left.stdout.splitlines()[0])
    assert counts == json.loads(right.stdout.splitlines()[0])
    assert counts["test_overlap"] == 2
    for part in ("train", "val", "test"):
        assert (first / f"{part}.csv").read_bytes() == (second / f"{part}.csv").read_bytes()
        with (first / f"{part}.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert sum(row["text"] in prompts[:3] + prompts[4:] for row in rows) in {0, 6}
    data, manifest = _archive(datasets["jsonl"].read_bytes())
    tampered = tmp_path / "training.jsonl"
    tampered.write_bytes(data + b" ")
    man_path = tmp_path / "manifest.json"
    man_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert imported(tampered, tmp_path / "tampered-output").returncode == 2
    assert not (tmp_path / "tampered-output").exists()
    tampered.write_bytes(data)
    man_path.write_text(json.dumps(manifest | {"schema_version": -1}), encoding="utf-8")
    assert imported(tampered, tmp_path / "invalid-schema").returncode == 2
    assert not (tmp_path / "invalid-schema").exists()


def test_export_filter_boundaries_text_cap_and_rule_flag(
    service: Service, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Apply each filter, truncate after masking, and retain a row flagged by a strong rule."""
    client, store, config = service
    prefix = "Xin chào, bạn có thể giúp tôi? a@example.test "
    matching = _report(store, 1, prefix + "x" * config.report_export_max_chars)
    at_end = _report(store, 2, "Xin chào, bạn ở đó?")
    _report(store, 3, "Xin chào, tôi gửi tệp.", stage="file")
    _report(store, 4, "Can you please help me with this question?")
    start = int(time()) - 10
    with store.connect() as db:
        db.execute("UPDATE reports SET created=?", (start,))
        db.execute("UPDATE reports SET created=? WHERE event_id=?", (start + 1, at_end))

    def rule_check(guard: ClassifierGuard, text: str) -> GuardDecision:
        assert "a@example.test" not in text and len(text) == config.report_export_max_chars
        return GuardDecision("injection", 0.6, rule_id="unit-rule")

    monkeypatch.setattr(ClassifierGuard, "check", rule_check)
    filters = {"start": start, "end": start + 1, "stage": "input", "language": "vi"}
    response = client.post(
        EXPORT, headers=ADMIN_HEADERS, json=OPTIONS | filters | {"recheck": True},
    )
    assert response.status_code == 200
    data, manifest = _archive(response.content)
    assert manifest["filters"] == filters
    assert manifest["matched_reports"] == manifest["row_count"] == 1
    row = json.loads(data)
    masked_prefix = prefix.replace("a@example.test", "[EMAIL]")
    assert row["text"] == masked_prefix.ljust(config.report_export_max_chars, "x")
    assert row["review_flag"] == "rule_match" and row["report_id"] != matching


def test_export_streaming_memory_bound_and_row_limit(tmp_path: Path) -> None:
    """Build a multi-megabyte artifact in bounded Python memory and audit capped rows."""
    config = ServiceConfig(TOKEN, report_export_limit=520, report_export_max_chars=18_000)
    store = WebStore(tmp_path / "many.sqlite3", config)
    store.set_reports_enabled("administrator", True)
    for index in range(525):
        _report(store, index, f"Sample {index}\n" + "North, south. " * 1200)
    with TemporaryFile(mode="w+b") as handle:
        tracemalloc.start()
        try:
            write_report_export(handle, store, config, "administrator",
                                ExportRequest(**OPTIONS, start=None, end=None), lambda _: "clear")
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        with ZipFile(handle) as archive:
            assert archive.getinfo("training.jsonl").file_size > 8_000_000
            manifest = json.loads(archive.read("manifest.json"))
    assert peak < 3_000_000
    assert manifest["row_count"] == 520 and manifest["excluded"]["row_limit"] == 5


def test_audit_failure_prevents_download_and_export_rate_limits(
    service: Service, tmp_path: Path,
) -> None:
    """An audit failure exposes no artifact, and retry traffic spends its export quota."""
    client, store, config = service
    marker = "private-fixture-error"
    _report(store, 1, f"Xin chào, bạn {marker}")
    with store.connect() as db:
        db.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON admin_audit "
                   "WHEN new.action='report_exported' "
                   "BEGIN SELECT RAISE(FAIL, 'private-fixture-error'); END")
    for _ in range(config.report_export_rate_per_minute):
        response = client.post(EXPORT, headers=ADMIN_HEADERS, json=OPTIONS)
        assert response.status_code == 503
        assert response.json()["error"] == "report_export_unavailable"
    assert client.post(EXPORT, headers=ADMIN_HEADERS, json=OPTIONS).status_code == 429
    for name in ("access", "error"):
        journals = list((tmp_path / "logs").glob(f"{name}.*.jsonl"))
        assert journals and all(marker.encode() not in journal.read_bytes() for journal in journals)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM admin_audit "
                          "WHERE action='report_exported'").fetchone()[0] == 0


def test_legacy_report_migration_defaults_to_no_consent(tmp_path: Path) -> None:
    """Keep a previously approved report excluded even when its legacy prompt still exists."""
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE reports (event_id TEXT PRIMARY KEY,reason TEXT,created INTEGER,"
                   "outcome TEXT,reviewed INTEGER,reviewer TEXT,prompt TEXT,content_expires INTEGER"
                   ")")
        db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (
            "0123456789abcdef0123456789abcdef", "other", int(time()), "false_positive",
            int(time()), "administrator", "Xin chào, bạn!", int(time()) + 4000,
        ))
    store = WebStore(path)
    with store.connect() as db:
        assert tuple(db.execute("SELECT consented_at,consent_withdrawn_at,language,prompt "
                                "FROM reports").fetchone()) == (
            None, None, "unknown", "Xin chào, bạn!",
        )
