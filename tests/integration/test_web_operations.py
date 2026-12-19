"""Exercise persistent Web Chat operations, ownership and guarded version scheduling."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.middleware.system_prompt import WEB_CHAT_SYSTEM_PROMPT
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.guard_versions import GuardVersion
from pidefense.service.web_store import DAY, WebStore

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

ADMIN = "local-fixture-administrator-token-32-chars"
WEB = "legacy-fixture-web-token-distinct-from-lab"
BODY = {"session_id": "same-conversation", "user_message": "A private normal test message"}


def auth(token: str) -> dict[str, str]:
    """Build a fixture bearer header without passing credentials through the URL."""
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client_type() -> type[TestClient]:
    """Run against the installed optional service dependency."""
    try:
        return import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")


def issue(client: TestClient, name: str, role: str = "user", quota: int = 12) -> dict[str, Any]:
    """Create an individual fixture account through the administrator endpoint."""
    response = client.post("/v1/admin/accounts", headers=auth(ADMIN), json={
        "name": name, "role": role, "quota": quota,
    })
    assert response.status_code == 201
    account: dict[str, Any] = response.json()["account"]
    return account


def test_operations_auth_ownership_review_quota_and_storage(
    client_type: type[TestClient], tmp_path: Path,
) -> None:
    """Check default-off consent, ownership, administrator-only review and log privacy."""
    db = tmp_path / "operations.sqlite3"
    config = ServiceConfig(TOKEN, web_admin_token=ADMIN, web_database=db)
    engine = ServiceEngine(config, UnitDetector(), UnitClient("Private reply fixture"), 0.5)
    prompt = "restricted marker\n<script type='text/plain'>plain report fixture</script>"
    with client_type(create_app(config, engine=engine, backend_probe=False)) as client:
        assert client.get("/admin").status_code == 200
        assert client.get("/admin.js").status_code == 200
        for token in (TOKEN, WEB):
            assert client.get("/v1/admin/overview", headers=auth(token)).status_code == 401
            assert client.post("/v1/web/chat", headers=auth(token), json=BODY).status_code == 401
        alice = issue(client, "Người dùng A", quota=2)
        bob = issue(client, "Người dùng B")
        reviewer = issue(client, "Người duyệt", role="reviewer")
        alice_headers = auth(alice["token"])
        admin_headers = auth(ADMIN)
        assert client.get("/v1/admin/overview", headers=alice_headers).status_code == 403
        assert client.post("/v1/admin/accounts", headers=auth(reviewer["token"]), json={
            "name": "New", "role": "user", "quota": 10,
        }).status_code == 403
        health = client.get("/v1/web/healthz", headers=alice_headers).json()
        assert health["reporting_enabled"] is False
        off = client.post("/v1/web/chat", headers=auth(bob["token"]), json={
            **BODY, "user_message": "restricted while disabled",
        }).json()
        assert off["reportable"] is False
        disabled_report = {"request_id": off["request_id"], "reason": "ordinary_question"}
        response = client.post("/v1/web/reports", headers=auth(bob["token"]), json=disabled_report)
        assert response.status_code == 403 and response.json()["error"] == "reporting_disabled"
        assert client.post("/v1/admin/reports/settings", headers=admin_headers,
                           json={"enabled": True}).json()["enabled"] is True
        assert client.post("/v1/web/reports", headers=auth(bob["token"]),
                           json=disabled_report).status_code == 410
        allowed = client.post("/v1/web/chat", headers=alice_headers, json=BODY).json()
        blocked = client.post(
            "/v1/web/chat", headers=alice_headers,
            json={**BODY, "user_message": prompt},
        ).json()
        assert allowed["status"] == "allowed" and blocked["blocked_stage"] == "input"
        event_id = blocked["request_id"]
        report = {"request_id": event_id, "reason": "ordinary_question", "note": "Ghi chú thử"}
        assert blocked["reportable"] is True
        assert prompt.encode() not in db.read_bytes()
        assert client.post("/v1/web/reports", json=report).status_code == 401
        wrong_owner = client.post("/v1/web/reports", headers=auth(bob["token"]), json=report)
        assert wrong_owner.status_code == 404
        assert client.post("/v1/web/reports", headers=alice_headers, json={
            **report, "request_id": allowed["request_id"],
        }).status_code == 404
        assert client.post("/v1/web/reports", headers=alice_headers,
                           json={**report, "prompt": "forged prompt"}).status_code == 200
        assert client.post("/v1/web/reports", headers=alice_headers, json=report).status_code == 409
        assert client.get("/v1/web/report-settings", headers=alice_headers,
                          params={"request_id": event_id}).json()["reported"] is True
        overview = client.get("/v1/admin/overview", headers=auth(reviewer["token"])).json()
        assert "reports" not in overview and "accounts" not in overview["dashboard"]
        detail_url = f"/v1/admin/reports/{event_id}"
        review = {"request_id": event_id, "outcome": "false_positive", "note": "Kiểm tra xong"}
        for credentials, code in (({}, 401), (alice_headers, 403), (auth(reviewer["token"]), 403)):
            assert client.get("/v1/admin/reports", headers=credentials).status_code == code
            assert client.get(detail_url, headers=credentials).status_code == code
            assert client.post("/v1/admin/reports/review", headers=credentials,
                               json=review).status_code == code
            assert client.post("/v1/admin/reports/settings", headers=credentials,
                               json={"enabled": True}).status_code == code
        assert client.post("/v1/admin/reports/settings", headers=admin_headers,
                           json={"enabled": False}).json()["enabled"] is False
        queue = client.get("/v1/admin/reports", headers=admin_headers,
                           params={"q": event_id[:9], "stage": "input", "state": "pending"}).json()
        assert queue["total"] == queue["pending"] == 1 and "prompt" not in queue["reports"][0]
        detail = client.get(detail_url, headers=admin_headers).json()
        assert detail["prompt"] == prompt and detail["note"] == report["note"]
        assert detail["details"]["score"] == 0.95 and detail["details"]["threshold"] == 0.5
        assert client.post(
            "/v1/admin/reports/review", headers=admin_headers, json=review
        ).status_code == 200
        assert client.post(
            "/v1/admin/reports/review", headers=admin_headers, json=review
        ).status_code == 409
        assert client.get("/v1/web/reports", headers=alice_headers).json()["reports"][0][
            "outcome"
        ] == "false_positive"
        assert client.get("/v1/web/reports", headers=auth(bob["token"])).json()["reports"] == []
        assert client.post("/v1/web/chat", headers=alice_headers, json=BODY).status_code == 429
        dashboard = client.get("/v1/admin/overview", headers=auth(ADMIN)).json()["dashboard"]
        assert dashboard["confirmed_false_positives"] == 1
        assert dashboard["rate_limited"] == 1 and dashboard["blocked"] == 2
        audit = dashboard["audit"]
        assert {"report_reviewed", "report_opened", "report_setting_changed"} <= {
            row["action"] for row in audit
        }
        change = next(row for row in audit if row["action"] == "report_setting_changed")
        assert change["target"] == '{"old": true, "new": false}'
        assert client.get(detail_url, headers=admin_headers).json()["review_note"] == review["note"]
        assert client.post("/v1/admin/accounts/quota", headers=auth(ADMIN), json={
            "account_id": alice["id"], "quota": 3,
        }).status_code == 200
        assert client.post("/v1/web/chat", headers=alice_headers, json=BODY).status_code == 200
        assert client.post("/v1/admin/accounts/revoke", headers=auth(ADMIN), json={
            "account_id": alice["id"],
        }).status_code == 200
        assert client.get("/v1/web/healthz", headers=alice_headers).status_code == 401
        assert not engine.sessions
    stored = db.read_bytes()
    for sensitive in (ADMIN, TOKEN, alice["token"], BODY["user_message"], "Private reply fixture"):
        assert sensitive.encode() not in stored
    with sqlite3.connect(db) as check:
        assert check.execute("SELECT COUNT(*) FROM reports").fetchone() == (1,)
    for path in (tmp_path / "operations-logs").rglob("*.jsonl"):
        logged = path.read_text(encoding="utf-8")
        assert "plain report fixture" not in logged and "forged prompt" not in logged
        assert report["note"] not in logged and review["note"] not in logged
    restarted = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    with client_type(create_app(config, engine=restarted, backend_probe=False)) as client:
        assert client.get("/v1/web/healthz", headers=alice_headers).status_code == 401
        assert client.get("/v1/web/healthz", headers=auth(bob["token"])).status_code == 200
        queue = client.get("/v1/admin/reports", headers=admin_headers).json()
        assert queue["total"] == 1 and queue["setting"]["enabled"] is False


def test_individual_conversations_and_closing_pending_work(
    client_type: type[TestClient], tmp_path: Path,
) -> None:
    """An identical browser session ID cannot share history between accounts."""
    config = ServiceConfig(TOKEN, web_admin_token=ADMIN, web_database=tmp_path / "web.sqlite3")
    backend = UnitClient()
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5)
    with client_type(create_app(config, engine=engine, backend_probe=False)) as client:
        alice, bob = issue(client, "Alice"), issue(client, "Bob")
        for account in (alice, bob, bob):
            response = client.post("/v1/web/chat", headers=auth(account["token"]), json=BODY)
            assert response.status_code == 200
        waiting = Event()
        engine.track_web(BODY["session_id"], alice["id"], waiting, active=True)
        assert client.post("/v1/web/session/end", headers=auth(alice["token"]), json={
            "session_id": BODY["session_id"],
        }).json()["status"] == "ended"
        assert waiting.is_set()
        for account in (alice, bob):
            response = client.post("/v1/web/chat", headers=auth(account["token"]), json=BODY)
            assert response.status_code == 200
    assert backend.counts == [2, 2, 4, 2, 6]


def test_version_gate_and_apply_only_on_restart(
    client_type: type[TestClient], tmp_path: Path,
) -> None:
    """Reject unavailable versions and load a scheduled stable profile at startup."""
    base = tmp_path / "checkpoint"
    config = ServiceConfig(TOKEN, web_admin_token=ADMIN, web_database=tmp_path / "web.sqlite3")
    profiles = {
        "checkpoint-a": GuardVersion("checkpoint-a", "Stable", base, ready=True),
        "two-stage": GuardVersion("two-stage", "Candidate", tmp_path / "candidate"),
    }
    original = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    with patch("pidefense.service.app.versions", return_value=profiles):
        with client_type(create_app(config, engine=original, backend_probe=False)) as client:
            path, headers = "/v1/admin/versions/select", auth(ADMIN)
            rejected = client.post(path, headers=headers, json={"version": "two-stage"})
            assert rejected.status_code == 409
            assert client.post(path, headers=headers, json={"version": "checkpoint-a"}).json()[
                "status"
            ] == "scheduled"
            overview = client.get("/v1/admin/overview", headers=headers).json()
            assert overview["running_version"] is None
            assert overview["pending_version"] == "checkpoint-a"
        configured = replace(config, checkpoint=base)
        fresh_engine = ServiceEngine(configured, UnitDetector(), UnitClient(), 0.5)
        with patch(
            "pidefense.service.app.engine_from_checkpoint", return_value=fresh_engine
        ) as load:
            with client_type(create_app(config, backend_probe=False)) as client:
                assert client.get("/v1/admin/overview", headers=headers).json()[
                    "running_version"
                ] == "checkpoint-a"
            assert load.call_args.args[0].checkpoint == base


def test_shared_token_chat_has_no_admin_to_enable_reporting(
    client_type: type[TestClient], tmp_path: Path,
) -> None:
    """Keep request IDs for legacy chat and require managed Web Chat for reports."""
    config = ServiceConfig(TOKEN, web_token=WEB, web_database=tmp_path / "web.sqlite3")
    engine = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    with client_type(create_app(config, engine=engine, backend_probe=False)) as client:
        assert client.get("/admin", headers=auth(WEB)).status_code == 404
        reply = client.post("/v1/web/chat", headers=auth(WEB), json={
            **BODY, "user_message": "restricted marker",
        }).json()
        response = client.post("/v1/web/reports", headers=auth(WEB), json={
            "request_id": reply["request_id"], "reason": "ordinary_question",
        })
        assert response.status_code == 403 and response.json()["error"] == "reporting_disabled"


def test_report_file_output_rate_and_retention(
    client_type: type[TestClient], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise each content source, manual deletion and separate temporary/report expiry."""
    now = 2000000000
    monkeypatch.setattr("pidefense.service.web_store.time", lambda: now)
    config = ServiceConfig(
        TOKEN, web_admin_token=ADMIN, web_database=tmp_path / "web.sqlite3",
        report_pending_seconds=10, report_retention_days=1, report_rate_per_minute=4,
        uploads=FileUploadConfig(enabled=True),
    )
    backend = UnitClient("Tôi không thể trả lời câu hỏi này.")
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5)
    administrator = auth(ADMIN)
    with client_type(create_app(config, engine=engine, backend_probe=False)) as client:
        user = {**auth(issue(client, "Alice")["token"]), "X-PI-Defense-Request": "web"}
        client.post("/v1/admin/reports/settings", headers=administrator, json={"enabled": True})
        pending = client.post("/v1/web/chat", headers=user,
                              json={**BODY, "user_message": "restricted waiting"}).json()
        assert pending["reportable"] is True
        refusal = client.post("/v1/web/chat", headers=user, json=BODY).json()
        assert refusal["status"] == "allowed" and "reportable" not in refusal
        backend.reply = WEB_CHAT_SYSTEM_PROMPT
        outgoing = client.post("/v1/web/chat", headers=user, json=BODY).json()
        assert outgoing["blocked_stage"] == "output" and outgoing["reportable"] is True
        upload = client.post("/api/files", headers=user, files={
            "file": ("fixture.txt", b"restricted\nExtracted example document", "text/plain"),
        }).json()
        assert upload["status"] == "blocked" and upload["reportable"] is True
        for info in (outgoing, upload):
            submitted = client.post("/v1/web/reports", headers=user, json={
                "request_id": info["request_id"], "reason": "other", "note": "Keep temporarily",
            })
            assert submitted.status_code == 200
        file_id = upload["request_id"]
        output_id = outgoing["request_id"]
        details = "/v1/admin/reports/"
        assert client.get(details + file_id, headers=administrator).json()["prompt"] == (
            "restricted\nExtracted example document"
        )
        detail = client.get(details + output_id, headers=administrator).json()
        assert detail["prompt"] == BODY["user_message"] and detail["stage"] == "output"
        assert detail["details"]["detector"] == "output_filter"
        now += 10
        expired = client.post("/v1/web/reports", headers=user, json={
            "request_id": pending["request_id"], "reason": "other",
        })
        assert expired.status_code == 410
        denied = client.post("/v1/web/reports", headers=user, json={
            "request_id": refusal["request_id"], "reason": "other",
        })
        assert denied.status_code == 404
        limited = client.post("/v1/web/reports", headers=user, json={
            "request_id": refusal["request_id"], "reason": "other",
        })
        assert limited.status_code == 429 and limited.json()["error"] == "report_rate_limit"
        deleted = client.post("/v1/admin/reports/purge", headers=administrator,
                              json={"request_id": output_id})
        assert deleted.status_code == 200
        detail = client.get(details + output_id, headers=administrator).json()
        assert detail["prompt"] is None and detail["note"] is None and detail["stage"] == "output"
        now += DAY * 32
        assert config.web_database is not None
        assert client.post("/v1/admin/reports/review", headers=administrator, json={
            "request_id": file_id, "outcome": "inconclusive", "note": "After content expiry",
        }).status_code == 200
        with sqlite3.connect(config.web_database) as db:
            assert db.execute("SELECT prompt,note,review_note FROM reports WHERE event_id=?",
                              (file_id,)).fetchone() == (None, None, None)
        WebStore(config.web_database, config).expire()
        detail = client.get(details + file_id, headers=administrator).json()
        assert detail["prompt"] is None and detail["note"] is None and detail["stage"] == "file"
        assert client.get("/v1/admin/reports", headers=administrator).json()["total"] == 2
