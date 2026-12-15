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

from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.guard_versions import GuardVersion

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
    """Check the real control plane end to end while persisting only bounded metadata."""
    db = tmp_path / "operations.sqlite3"
    config = ServiceConfig(TOKEN, web_admin_token=ADMIN, web_database=db)
    engine = ServiceEngine(config, UnitDetector(), UnitClient("Private reply fixture"), 0.5)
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
        assert client.get("/v1/admin/overview", headers=alice_headers).status_code == 403
        assert client.post("/v1/admin/accounts", headers=auth(reviewer["token"]), json={
            "name": "New", "role": "user", "quota": 10,
        }).status_code == 403
        allowed = client.post("/v1/web/chat", headers=alice_headers, json=BODY).json()
        blocked = client.post(
            "/v1/web/chat", headers=alice_headers,
            json={**BODY, "user_message": "restricted marker"},
        ).json()
        assert allowed["status"] == "allowed" and blocked["blocked_stage"] == "input"
        event_id = blocked["request_id"]
        report = {"request_id": event_id, "reason": "ordinary_question"}
        wrong_owner = client.post("/v1/web/reports", headers=auth(bob["token"]), json=report)
        assert wrong_owner.status_code == 404
        assert client.post("/v1/web/reports", headers=alice_headers, json={
            **report, "request_id": allowed["request_id"],
        }).status_code == 404
        assert client.post("/v1/web/reports", headers=alice_headers, json=report).status_code == 200
        assert client.post("/v1/web/reports", headers=alice_headers, json=report).status_code == 200
        overview = client.get("/v1/admin/overview", headers=auth(reviewer["token"])).json()
        assert len(overview["reports"]) == 1 and "accounts" not in overview["dashboard"]
        review = {"request_id": event_id, "outcome": "false_positive"}
        assert client.post(
            "/v1/admin/reports/review", headers=auth(reviewer["token"]), json=review
        ).status_code == 200
        assert client.post(
            "/v1/admin/reports/review", headers=auth(reviewer["token"]), json=review
        ).status_code == 409
        assert client.get("/v1/web/reports", headers=alice_headers).json()["reports"][0][
            "outcome"
        ] == "false_positive"
        assert client.get("/v1/web/reports", headers=auth(bob["token"])).json()["reports"] == []
        assert client.post("/v1/web/chat", headers=alice_headers, json=BODY).status_code == 429
        dashboard = client.get("/v1/admin/overview", headers=auth(ADMIN)).json()["dashboard"]
        assert dashboard["confirmed_false_positives"] == 1
        assert dashboard["rate_limited"] == 1 and dashboard["blocked"] == 1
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
    restarted = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    with client_type(create_app(config, engine=restarted, backend_probe=False)) as client:
        assert client.get("/v1/web/healthz", headers=alice_headers).status_code == 401
        assert client.get("/v1/web/healthz", headers=auth(bob["token"])).status_code == 200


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


def test_shared_token_chat_can_report_but_cannot_manage(
    client_type: type[TestClient], tmp_path: Path,
) -> None:
    """Keep the current single-token workflow while adding request IDs and feedback."""
    config = ServiceConfig(TOKEN, web_token=WEB, web_database=tmp_path / "web.sqlite3")
    engine = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    with client_type(create_app(config, engine=engine, backend_probe=False)) as client:
        assert client.get("/admin", headers=auth(WEB)).status_code == 404
        reply = client.post("/v1/web/chat", headers=auth(WEB), json={
            **BODY, "user_message": "restricted marker",
        }).json()
        assert client.post("/v1/web/reports", headers=auth(WEB), json={
            "request_id": reply["request_id"], "reason": "ordinary_question",
        }).status_code == 200
