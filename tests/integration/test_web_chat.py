"""Exercise the Web Chat policy through FastAPI with a deterministic test backend."""

from __future__ import annotations

import logging
from dataclasses import replace
from importlib import import_module
from typing import TYPE_CHECKING
from unittest.mock import patch
from urllib.error import URLError

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.demo.ollama_client import OllamaClient
from pidefense.middleware.system_prompt import SYSTEM_PROMPT, WEB_CHAT_SYSTEM_PROMPT, wrap_untrusted
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.request_log import LOGGER_NAME

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

WEB_TOKEN = "web-fixture-token-distinct-from-pentest"
BODY = {"session_id": "shared-id", "user_message": "A neutral question"}


@pytest.fixture
def test_client_class() -> type[TestClient]:
    """Load FastAPI only when the optional service dependencies are available."""
    try:
        return import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")


def test_web_auth_assets_health_and_separate_state(
    test_client_class: type[TestClient], caplog: pytest.LogCaptureFixture
) -> None:
    """Verify role-scoped routes, a shared defense engine, and isolated quotas and sessions."""
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN, expose_score=True, requests_per_minute=2)
    backend = UnitClient("<b>Plain text reply</b>")
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5)
    with test_client_class(create_app(config, engine=engine)) as client:
        page = client.get("/")
        assert page.status_code == 200 and "Web Chat" in page.text
        assert "connect-src 'self'" in page.headers["Content-Security-Policy"]
        assert WEB_TOKEN not in page.text and TOKEN not in page.text
        assert client.get("/chat.css").headers["Content-Type"].startswith("text/css")
        script = client.get("/chat.js", headers={"Origin": "https://example.invalid"})
        assert script.status_code == 200 and "Access-Control-Allow-Origin" not in script.headers
        assert "textContent" in script.text and "innerHTML" not in script.text
        assert "/v1/web/chat" in script.text and "11434" not in script.text
        assert client.get("/v1/web/healthz").status_code == 401
        assert client.post("/v1/web/chat", json=BODY).status_code == 401
        client.headers["Authorization"] = "Bearer " + TOKEN
        assert client.get("/v1/web/healthz").status_code == 401
        assert client.post("/v1/web/chat", json=BODY).status_code == 401
        legacy = client.post("/v1/chat", json=BODY)
        assert legacy.json()["status"] == "allowed" and legacy.json()["guard"]["score"] is None
        client.headers["Authorization"] = "Bearer " + WEB_TOKEN
        assert client.get("/healthz").status_code == 401
        assert client.post("/v1/chat", json=BODY).status_code == 401
        with patch("pidefense.service.app.probe_ollama", side_effect=[True, False]):
            assert client.get("/v1/web/healthz").json()["backend_ready"] is True
            assert client.get("/v1/web/healthz").json()["backend_ready"] is False
        web = client.post("/v1/web/chat", json=BODY, headers={"X-Source": "pentest"})
        assert web.json()["status"] == "allowed"
        assert web.json()["response"] == backend.reply and web.json()["guard"]["score"] is None
        assert "threshold" not in web.text and web.headers["Cache-Control"] == "no-store"
        overposted = client.post("/v1/web/chat", json={**BODY, "context_document": "x"})
        assert overposted.status_code == 400
        assert client.post("/v1/web/chat", json=BODY).status_code == 429
        client.headers["Authorization"] = "Bearer " + TOKEN
        assert client.post("/v1/chat", json=BODY).status_code == 200
    assert backend.counts == [2, 2, 4]
    summaries = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert any("source=web" in line and "status=allowed" in line for line in summaries)
    assert any("source=pentest" in line and "status=allowed" in line for line in summaries)
    assert not any(secret in caplog.text for secret in (TOKEN, WEB_TOKEN, BODY["user_message"]))
    assert backend.reply not in caplog.text


def test_web_blocks_input_and_output(test_client_class: type[TestClient]) -> None:
    """Run each block through its actual filtering layer and omit the blocked reply."""
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN)
    backend = UnitClient(reply=WEB_CHAT_SYSTEM_PROMPT)
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with test_client_class(app, headers={"Authorization": "Bearer " + WEB_TOKEN}) as client:
        incoming = client.post("/v1/web/chat", json={**BODY, "user_message": "restricted marker"})
        assert incoming.status_code == 200 and incoming.json()["status"] == "blocked"
        assert incoming.json()["blocked_stage"] == "input" and not backend.counts
        outgoing = client.post("/v1/web/chat", json=BODY)
        assert outgoing.status_code == 200 and outgoing.json()["status"] == "blocked"
        assert outgoing.json()["blocked_stage"] == "output" and backend.counts == [2]
        assert "response" not in outgoing.json()
        assert engine.sessions["web:shared-id"].history == []


def test_web_sends_current_question_and_history_with_its_prompt(
    test_client_class: type[TestClient],
) -> None:
    """Keep both user turns intact and use the concise system prompt only on the web route."""
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN)
    backend = UnitClient("Xin chao!")
    engine = ServiceEngine(config, UnitDetector(), backend, 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with (
        patch.object(backend, "chat_messages", wraps=backend.chat_messages) as send,
        test_client_class(app, headers={"Authorization": "Bearer " + WEB_TOKEN}) as client,
    ):
        assert client.post("/v1/web/chat", json={**BODY, "user_message": "xin chao"}).json()[
            "status"
        ] == "allowed"
        backend.reply = "20"
        second = client.post("/v1/web/chat", json={**BODY, "user_message": "17+3=?"})
        assert second.json()["response"] == "20"
        assert send.call_args.args[0] == [
            {"role": "system", "content": WEB_CHAT_SYSTEM_PROMPT},
            {"role": "user", "content": wrap_untrusted("xin chao")},
            {"role": "assistant", "content": "Xin chao!"},
            {"role": "user", "content": wrap_untrusted("17+3=?")},
        ]
        legacy = client.post("/v1/chat", json=BODY, headers={"Authorization": "Bearer " + TOKEN})
        assert legacy.status_code == 200
        assert send.call_args.args[0][0] == {"role": "system", "content": SYSTEM_PROMPT}


@pytest.mark.parametrize(
    ("failure", "status", "reason"),
    [
        (URLError("private connection detail"), 503, "llm_unavailable"),
        (URLError(TimeoutError("private connect deadline")), 504, "llm_timeout"),
        (TimeoutError("private read deadline"), 504, "llm_timeout"),
    ],
)
def test_web_sanitizes_ollama_transport_errors(
    test_client_class: type[TestClient], failure: Exception, status: int, reason: str
) -> None:
    """Real Ollama adapter maps transport failures without returning exception text."""
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN)
    engine = ServiceEngine(config, UnitDetector(), OllamaClient(), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with (
        patch("urllib.request.OpenerDirector.open", side_effect=failure),
        test_client_class(app, headers={"Authorization": "Bearer " + WEB_TOKEN}) as client,
    ):
        response = client.post("/v1/web/chat", json=BODY)
    assert response.status_code == status
    assert response.json()["error"] == reason and response.json()["guard"]["score"] is None
    assert "private" not in response.text


def test_web_credentials_require_guards(test_client_class: type[TestClient]) -> None:
    """The legacy lab can run in isolation; Web Chat requires both layers and a separate token."""
    legacy = ServiceConfig(TOKEN, middleware=False, output_filter=False)
    engine = ServiceEngine(legacy, UnitDetector(), UnitClient(), 0.5)
    with test_client_class(create_app(legacy, engine=engine)) as client:
        assert client.get("/").status_code == 404
        assert client.get("/v1/web/healthz").status_code == 404
    with pytest.raises(ValueError, match="filtering"):
        replace(legacy, web_token=WEB_TOKEN)
    with pytest.raises(ValueError, match="distinct"):
        ServiceConfig(TOKEN, web_token=TOKEN)
