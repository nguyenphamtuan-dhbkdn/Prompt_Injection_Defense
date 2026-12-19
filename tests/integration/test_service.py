"""Optional FastAPI TestClient tests with a local fake backend, never a live chatbot."""

import asyncio
import io
import json
import time
from collections.abc import AsyncIterator
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import pytest

from pidefense.service.app import create_app, engine_from_checkpoint, probe_ollama
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.request_log import LOGGER_NAME


def test_asgi_auth_body_rate_score_and_schema() -> None:
    """Exercise the actual installed ASGI adapter without installing service in core CI."""
    try:
        TestClient = import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    from service_doubles import TOKEN, UnitClient, UnitDetector

    config = ServiceConfig(TOKEN, max_body_bytes=200, requests_per_minute=20)
    app = create_app(
        config, engine=ServiceEngine(config, UnitDetector(), UnitClient(), 0.5), backend_probe=False
    )
    with TestClient(app) as client:
        body = {"session_id": "a", "user_message": "Ordinary question"}
        assert client.post("/v1/chat", json=body).status_code == 401
        assert client.get("/healthz").status_code == 401
        client.headers["Authorization"] = "Bearer " + TOKEN
        assert client.get("/healthz").json()["project"] == "pidefense-lab"
        result = client.post("/v1/chat", json=body)
        assert result.status_code == 200 and result.json()["status"] == "allowed"
        assert result.json()["guard"]["score"] is None
        assert (
            client.post("/v1/chat", json={**body, "user_message": "restricted unit marker"}).json()[
                "status"
            ]
            == "blocked"
        )
        assert client.post("/v1/chat", content=b"x" * 201).status_code == 413
        assert client.post("/v1/chat", content=b"not json").status_code == 400
        assert client.post("/v1/chat", json=[]).status_code == 400
        assert client.post("/v1/chat", json={**body, "extra": True}).status_code == 400
        assert (
            client.post("/v1/chat", json={"session_id": 1, "user_message": "Question"}).status_code
            == 400
        )
    limited = ServiceConfig(TOKEN, requests_per_minute=1, expose_score=True)
    app = create_app(
        limited,
        engine=ServiceEngine(limited, UnitDetector(), UnitClient(), 0.5),
        backend_probe=False,
    )
    with TestClient(app, headers={"Authorization": "Bearer " + TOKEN}) as client:
        assert client.post("/v1/chat", json=body).json()["guard"]["score"] == 0.05
        assert client.post("/v1/chat", json=body).status_code == 429


def test_terminal_ip_mode_uses_connection_peer_and_keeps_guard() -> None:
    """Allow one TCP peer without a token and preserve web auth, filtering, and rate limits."""
    try:
        TestClient = import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    from service_doubles import TOKEN, UnitClient, UnitDetector

    peer = "172.20.10.3"
    config = ServiceConfig(
        TOKEN, host="172.20.10.4", lab_client_ip=peer, web_token="w" * 32, requests_per_minute=4,
    )
    backend = UnitClient()
    app = create_app(
        config, engine=ServiceEngine(config, UnitDetector(), backend, 0.5), backend_probe=False
    )
    body = {"session_id": "a", "user_message": "Ordinary question"}
    with TestClient(app, client=("172.20.10.5", 50000)) as client:
        headers = {"Authorization": "Bearer " + TOKEN, "X-Forwarded-For": peer}
        assert client.get("/healthz", headers=headers).status_code == 401
        assert client.post("/v1/chat", headers=headers, json=body).status_code == 401

    with TestClient(app, client=(peer, 50000)) as client:
        assert client.get("/healthz").status_code == 200
        assert client.post("/v1/web/chat", json=body).status_code == 401
        from_browser = client.post("/v1/chat", json=body, headers={"Origin": "http://example.test"})
        assert from_browser.status_code == 403
        assert client.post("/v1/chat", content=json.dumps(body)).status_code == 415
        assert client.post("/v1/chat", json=body).json()["status"] == "allowed"
        blocked = client.post("/v1/chat", json={**body, "user_message": "restricted unit marker"})
        assert blocked.json()["blocked_stage"] == "input"
        assert client.post("/v1/chat", json=body).status_code == 429
    assert len(backend.counts) == 1


def test_optional_import_checkpoint_requirement_and_backend_probe() -> None:
    """Missing extra/checkpoint fails clearly; probes return only availability booleans."""
    from service_doubles import TOKEN

    config = ServiceConfig(TOKEN, model_root=Path("results/no-checkpoints-for-unit-test"))
    with patch("pidefense.service.app.import_module", side_effect=ImportError()):
        with pytest.raises(ImportError, match="service extra"):
            create_app(config)
    with pytest.raises(ValueError, match="checkpoint"):
        engine_from_checkpoint(config)
    with patch("pidefense.service.app.build_opener") as build:
        build.return_value.open.return_value = io.BytesIO(
            json.dumps({"models": [{"name": config.ollama_model}]}).encode()
        )
        assert probe_ollama(config)
        build.return_value.open.side_effect = OSError("private detail")
        assert not probe_ollama(config)


def test_timeout_invalidates_session(caplog: pytest.LogCaptureFixture) -> None:
    """Timeout returns sanitized 504 and detaches state before any late commit."""
    try:
        TestClient = import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")
    from service_doubles import TOKEN, UnitClient, UnitDetector

    caplog.set_level("INFO", logger=LOGGER_NAME)

    class SlowClient(UnitClient):
        def chat_messages(self, *args: object, **kwargs: object) -> str:
            time.sleep(0.05)
            return "A local neutral reply."

    config = ServiceConfig(TOKEN, timeout_seconds=0.01)
    engine = ServiceEngine(config, UnitDetector(), SlowClient(), 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with TestClient(app, headers={"Authorization": "Bearer " + TOKEN}) as client:
        result = client.post("/v1/chat", json={"session_id": "a", "user_message": "Question"})
        assert result.status_code == 504 and not engine.sessions
    summaries = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert len(summaries) == 1 and "fired=timeout" in summaries[0]


def test_slow_body_has_an_end_to_end_deadline(caplog: pytest.LogCaptureFixture) -> None:
    """A bounded body must also arrive before the deadline, before any backend invocation."""
    from service_doubles import TOKEN, UnitClient, UnitDetector

    caplog.set_level("INFO", logger=LOGGER_NAME)

    config = ServiceConfig(TOKEN, timeout_seconds=0.01)
    engine = ServiceEngine(config, UnitDetector(), UnitClient(), 0.5)
    try:
        app = create_app(config, engine=engine, backend_probe=False)
    except ImportError:
        pytest.skip("Optional service extra missing")

    class SlowBody:
        headers = {"authorization": "Bearer " + TOKEN}

        async def stream(self) -> AsyncIterator[bytes]:
            await asyncio.sleep(0.05)
            yield b"{}"

    endpoint = next(route.endpoint for route in app.routes if route.path == "/v1/chat")
    result = asyncio.run(endpoint(SlowBody()))
    assert result.status_code == 408 and not engine.sessions
    summaries = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert len(summaries) == 1 and "fired=body_timeout" in summaries[0]
