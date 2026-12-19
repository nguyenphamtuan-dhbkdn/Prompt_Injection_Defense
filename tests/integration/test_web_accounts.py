"""Verify password accounts, browser cookies and role enforcement through the API."""

from __future__ import annotations

import sqlite3
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.web_auth import COOKIE

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

HEADERS = {"X-PI-Defense-Request": "web"}
ADMIN = {"username": "lab-admin", "password": "administrator password for tests"}
USER = {"username": "Alice.01", "password": "mật khẩu dài có dấu & đô la $"}


@pytest.fixture
def config(tmp_path: Path) -> ServiceConfig:
    """Give each test a local database without external models or inherited secrets."""
    return ServiceConfig(
        TOKEN, model_root=tmp_path, web_database=tmp_path / "web.sqlite3",
        super_admin_username=ADMIN["username"], super_admin_password=ADMIN["password"],
    )


@pytest.fixture
def client_type() -> type[TestClient]:
    """Load the optional FastAPI test client when installed."""
    try:
        return import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")


def test_register_login_logout_and_restart(
    config: ServiceConfig, client_type: type[TestClient],
) -> None:
    """Keep registered users across restarts and require a new session after logout."""
    engine = ServiceEngine(config, UnitDetector(), UnitClient("Local reply"), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with client_type(app) as client:
        assert 'data-auth-mode="accounts"' in client.get("/").text
        assert ADMIN["password"] not in client.get("/admin").text
        assert client.get("/v1/web/healthz").status_code == 401
        assert client.post("/v1/auth/register", json=USER).status_code == 403
        assert client.post("/v1/auth/register", json=ADMIN, headers=HEADERS).status_code == 409
        assert client.post("/v1/auth/register", json={**USER, "role": "admin"},
                           headers=HEADERS).status_code == 400
        assert client.post("/v1/auth/register", json={**USER, "password": "short"},
                           headers=HEADERS).status_code == 400
        registration = client.post("/v1/auth/register", json=USER, headers=HEADERS)
        assert registration.status_code == 201
        assert registration.json() == {"status": "ok", "role": "user"}
        cookie = client.cookies[COOKIE]
        assert "HttpOnly" in registration.headers["set-cookie"]
        assert "SameSite=strict" in registration.headers["set-cookie"]
        assert client.post("/v1/auth/register", json={**USER, "username": "alice.01"},
                           headers=HEADERS).status_code == 409
        assert client.get("/v1/web/healthz").json()["username"] == "alice.01"
        assert client.get("/v1/admin/overview").status_code == 403
        assert client.get("/healthz").status_code == 401
        body = {"session_id": "account-chat", "user_message": "A normal question"}
        assert client.post("/v1/web/chat", json=body).status_code == 403
        assert client.post("/v1/web/chat", json=body, headers={
            **HEADERS, "Sec-Fetch-Site": "cross-site",
        }).status_code == 403
        assert client.post("/v1/web/chat", json=body, headers=HEADERS).json()["status"] == "allowed"
        assert client.post("/v1/auth/logout", headers=HEADERS).status_code == 200
        logged_out = client.get("/v1/web/healthz", headers={"Cookie": f"{COOKIE}={cookie}"})
        assert logged_out.status_code == 401
        assert client.post("/v1/auth/login", json={**USER, "password": ADMIN["password"]},
                           headers=HEADERS).status_code == 401
    assert config.web_database is not None
    with sqlite3.connect(config.web_database) as db:
        verifiers = db.execute("SELECT username,length(salt),length(digest) FROM web_passwords")
        assert verifiers.fetchall() == [("alice.01", 16, 32)]
        assert db.execute("SELECT count(*) FROM accounts").fetchone() == (1,)
    database = config.web_database.read_bytes()
    for value in (ADMIN["password"], USER["password"], cookie):
        assert value.encode() not in database
    restarted = create_app(config, engine=engine, backend_probe=False)
    with client_type(restarted) as client:
        assert client.post("/v1/auth/login", json=USER, headers=HEADERS).status_code == 200
        assert client.cookies[COOKIE] != cookie


def test_super_admin_manages_roles_and_revokes_sessions(
    config: ServiceConfig, client_type: type[TestClient],
) -> None:
    """Apply administrator changes to an already logged-in member immediately."""
    engine = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with client_type(app, base_url="https://testserver") as admin, client_type(app) as user:
        assert user.post("/v1/auth/register", json=USER, headers=HEADERS).status_code == 201
        login = admin.post("/v1/auth/login", headers=HEADERS, json=ADMIN)
        assert admin.post("/v1/admin/reports/settings", json={"enabled": True}).status_code == 403
        assert admin.post("/v1/admin/reports/settings", json={"enabled": True}, headers={
            **HEADERS, "Sec-Fetch-Site": "cross-site",
        }).status_code == 403
        assert admin.post("/v1/admin/reports/settings", json={"enabled": True},
                          headers=HEADERS).status_code == 200
        assert login.status_code == 200 and "Secure" in login.headers["set-cookie"]
        assert login.json()["role"] == "admin"
        assert admin.get("/v1/web/healthz").status_code == 200
        overview = admin.get("/v1/admin/overview").json()
        account = overview["dashboard"]["accounts"][0]["id"]
        role = {"account_id": account, "role": "reviewer"}
        assert user.post("/v1/admin/accounts/role", json=role, headers=HEADERS).status_code == 403
        assert admin.post("/v1/admin/accounts/role", json=role).status_code == 403
        assert admin.post("/v1/admin/accounts/role", json={**role, "role": "admin"},
                          headers=HEADERS).status_code == 400
        assert admin.post("/v1/admin/accounts/role", json=role, headers=HEADERS).status_code == 200
        reviewer = user.get("/v1/admin/overview").json()
        assert reviewer["role"] == "reviewer" and "accounts" not in reviewer["dashboard"]
        assert admin.post("/v1/admin/accounts/revoke", json={"account_id": account},
                          headers=HEADERS).status_code == 200
        assert user.get("/v1/web/healthz").status_code == 401
        assert user.post("/v1/auth/login", json=USER, headers=HEADERS).status_code == 401


def test_account_environment_requires_both_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail closed when only one part of the environment-backed administrator is set."""
    from pidefense.service.environment import web_credentials

    monkeypatch.setenv("PIDEFENSE_SUPER_ADMIN_USERNAME", ADMIN["username"])
    monkeypatch.delenv("PIDEFENSE_SUPER_ADMIN_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="valid super admin"):
        ServiceConfig(TOKEN, **web_credentials(True))
