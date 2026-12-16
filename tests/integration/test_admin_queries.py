"""Exercise operational metadata and authorization through the real ASGI routes."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.telemetry import OperationalLogHandler
from pidefense.service.telemetry_config import TelemetryConfig

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

HEADER = {"X-PI-Defense-Request": "web"}
ADMIN = {"username": "admin-test", "password": "sample admin password for test"}
PERSON = {"username": "ordinary-user", "password": "sample user password for test"}
URLS = [
    "/api/admin/stats/" + part for part in ("overview", "summary", "timeseries", "breakdown")
] + [
    "/api/admin/logs/" + kind + suffix
    for kind in ("access", "error") for suffix in ("", "/summary", "/export")
]


@pytest.fixture
def app_and_client(tmp_path: Path) -> tuple[Any, type[TestClient]]:  # noqa: ANN401
    """Create isolated auth, event files and a lightweight deterministic service double."""
    client = pytest.importorskip("fastapi.testclient").TestClient
    config = ServiceConfig(
        TOKEN, web_database=tmp_path / "web.sqlite3", model_root=tmp_path,
        super_admin_username=ADMIN["username"], super_admin_password=ADMIN["password"],
        telemetry=TelemetryConfig(directory=tmp_path / "logs", export_limit=2),
    )
    engine = ServiceEngine(config, UnitDetector(), UnitClient(fail=True), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    return app, client


def _login(client: TestClient, identity: dict[str, str] = ADMIN) -> None:
    assert client.post("/v1/auth/login", json=identity, headers=HEADER).status_code == 200


def test_admin_routes_deny_guests_users_and_reviewers(
    app_and_client: tuple[Any, type[TestClient]],
) -> None:
    """Apply strict auth before parsing queries, including on direct downloads."""
    app, client_type = app_and_client
    with client_type(app) as actor, client_type(app) as admin:
        for url in URLS:
            assert actor.get(url).status_code == 401
        assert actor.post("/v1/auth/register", json=PERSON, headers=HEADER).status_code == 201
        for url in URLS:
            assert actor.get(url).status_code == 403
        _login(admin)
        account = admin.get("/v1/admin/overview").json()["dashboard"]["accounts"][0]["id"]
        assert admin.post("/v1/admin/accounts/role", headers=HEADER, json={
            "account_id": account, "role": "reviewer",
        }).status_code == 200
        assert actor.get("/v1/admin/overview").status_code == 200
        for url in URLS:
            assert actor.get(url).status_code == 403
        assert admin.get(
            "/api/admin/logs/access", params={"file": "../../secret.txt"}
        ).status_code == 400
        assert admin.get("/api/admin/logs/not-a-stream").status_code == 404
        assert admin.get(
            "/api/admin/logs/access", params={"cursor": "../secret"}
        ).status_code == 400
        assert admin.get("/api/admin/logs/error").json()["exists"] is False


def test_request_correlation_export_and_sanitization(
    app_and_client: tuple[Any, type[TestClient]],
) -> None:
    """Tie an actual handled failure to access metadata, never persist bodies or credentials."""
    app, client_type = app_and_client
    with client_type(app) as admin:
        _login(admin)
        source = "nội dung riêng của người dùng"
        response = admin.post("/v1/web/chat?token=private-query-abc", headers={
            **HEADER, "User-Agent": "Mozilla/5.0 Chrome/123.0\r\nset-cookie: secret-cookie",
            "X-Request-ID": "spoofed-id",
        }, json={"session_id": "browser", "user_message": source})
        request_id = response.headers["x-request-id"]
        assert UUID(request_id).version == 4
        assert response.status_code == 503
        assert response.json()["request_id"] == request_id
        access = admin.get("/api/admin/logs/access", params={"request_id": request_id}).json()
        error = admin.get("/api/admin/logs/error", params={"request_id": request_id}).json()
        assert len(access["rows"]) == len(error["rows"]) == 1
        access_row, error_row = access["rows"][0], error["rows"][0]
        assert access_row["path"] == "/v1/web/chat"
        assert access_row["user_agent"] == "Mozilla/5 Chrome/123"
        assert access_row["username"] == error_row["username"] == ADMIN["username"]
        assert access_row["response_bytes"] == len(response.content)
        assert error_row["exception"] == "OSError" and "core.py:" in error_row["stack_trace"]
        assert error_row["message"] == "llm_unavailable"
        assert admin.get("/api/admin/logs/access/summary", params={
            "status": "5xx", "method": "POST", "path": "/chat", "q": request_id,
        }).json()["counts"] == [{"label": "503", "count": 1}]
        failing_statuses = admin.get("/api/admin/logs/error/summary").json()["counts"]
        assert failing_statuses == [{"label": "ERROR", "count": 1}]
        payload = admin.get("/api/admin/logs/access/export")
        assert payload.headers["x-log-truncated"] == "true"
        assert payload.headers["content-type"].startswith("text/csv")
        assert len(payload.text.splitlines()) == 3
        assert admin.get("/api/admin/logs/error", params={
            "q": "arbitrary-sensitive-search",
        }).status_code == 200
        for path in app.state.telemetry.journal.directory.glob("*.jsonl"):
            contents = path.read_text(encoding="utf-8")
            for value in (
                source, ADMIN["password"], TOKEN, "private-query-abc", "secret-cookie",
                "private unit detail", "arbitrary-sensitive-search", "spoofed-id",
            ):
                assert value not in contents
        audit = app.state.telemetry.journal.scan("audit", lambda _: True, 50)
        assert any(item["action"] == "export" for item in audit.rows)
        assert any("sha256:" in str(item["filters"]) for item in audit.rows)


def test_stats_on_bounded_synthetic_history(app_and_client: tuple[Any, type[TestClient]]) -> None:
    """Check counts and medians from two periods plus isolated breakdown source failures."""
    app, client_type = app_and_client
    writer = app.state.telemetry.journal
    start = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(hours=2)
    end = start + timedelta(hours=1)
    current_error = start + timedelta(minutes=10)
    current = start.isoformat()
    prior = (start - timedelta(minutes=15)).isoformat()
    for stamp, name, latency in [(current, "an", 10), (current, "binh", 30), (prior, "an", 40)]:
        assert writer.write("access", {"time": stamp, "path": "/v1/web/chat",
                                      "status": 200, "latency_ms": latency, "username": name})
    assert writer.write("error", {"time": current_error.isoformat(), "level": "CRITICAL"})
    assert writer.write("error", {"time": current, "level": "WARNING"})
    for decision, source in [
        ("blocked", "user_message"), ("blocked", "uploaded_file"), ("allowed", "user_message"),
    ]:
        assert writer.write("guard", {
            "time": current, "decision": decision, "source": source,
            "detector": "sgd", "username": "binh",
        })
    dates = {"start": current, "end": end.isoformat(), "resolution": "hour"}
    with client_type(app) as admin:
        _login(admin)
        summary = admin.get("/api/admin/stats/summary", params=dates).json()
        assert summary["summary"] == {
            "requests": 2, "active_users": 2, "median_ms": 20.0, "p95_ms": 30.0,
            "blocked": 2, "block_rate": 2 / 3, "errors": 1,
        }
        assert summary["previous"]["requests"] == 1
        assert summary["previous"]["blocked"] is None
        series = admin.get("/api/admin/stats/timeseries", params=dates).json()["timeseries"]
        assert sum(item["warnings"] for item in series) == 1
        assert sum(item["blocked"] for item in series) == 2
        breakdown = admin.get("/api/admin/stats/breakdown", params=dates).json()["breakdown"]
        assert len(breakdown["detectors"]) == 2
        assert breakdown["users"][0]["count"] == 2
        assert breakdown["users"][0]["label"] != "binh"
        assert admin.get(
            "/api/admin/stats/overview", params={**dates, "end": "bad"}
        ).status_code == 400


def test_logger_drops_original_text(app_and_client: tuple[Any, type[TestClient]]) -> None:
    """Exercise safe structured logging for warning, error and critical messages."""
    app, _ = app_and_client
    handler = OperationalLogHandler(app.state.telemetry)
    record_type = import_module("logging").LogRecord
    for level in [logging.WARNING, logging.ERROR, logging.CRITICAL]:
        record = record_type(
            "test.operational", level, __file__, 1,
            "api_key=fake-secret token=fixture-token a@mail.test +84900000000", (), None,
        )
        handler.handle(record)
    rows = app.state.telemetry.journal.scan("error", lambda _: True, 10).rows
    assert [r["level"] for r in rows] == ["CRITICAL", "ERROR", "WARNING"]
    assert [r["message"] for r in rows] == ["python_error", "python_error", "python_warning"]
