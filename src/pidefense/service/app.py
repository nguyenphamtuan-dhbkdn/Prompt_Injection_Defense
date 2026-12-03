"""Lazy FastAPI ASGI adapter with bounded streaming input and sanitized errors."""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping
from importlib import import_module
from typing import Any, Protocol
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pidefense.demo.ollama_client import OllamaClient
from pidefense.models.checkpoint import load_checkpoint, verify_checkpoint
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine

RuntimeApp = Any


class IncomingRequest(Protocol):
    """Minimal Starlette Request shape without importing the optional framework."""

    headers: Mapping[str, str]

    def stream(self) -> AsyncIterator[bytes]:
        """Yield body bytes so the configured limit is checked before JSON decoding."""
        ...


class NoRedirect(HTTPRedirectHandler):
    """Refuse backend probe redirects to keep every probe on loopback."""

    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        """Never follow redirects, even when a local process returns one."""
        return None


def probe_ollama(config: ServiceConfig) -> bool:
    """Probe only local model tags; no prompts, tokens or model outputs are sent/logged."""
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(config.ollama_host.rstrip("/") + "/api/tags", timeout=0.5) as response:
            content = response.read(65537)
        if len(content) > 65536:
            return False
        value = json.loads(content)
        return any(row.get("name") == config.ollama_model for row in value.get("models", []))
    except (OSError, URLError, ValueError, TypeError, AttributeError):
        return False


def engine_from_checkpoint(config: ServiceConfig) -> ServiceEngine:
    """Require own trusted checkpoint hashes and its validation operating threshold."""
    if config.checkpoint is None:
        raise ValueError("Service requires a trusted local checkpoint")
    metadata = verify_checkpoint(config.checkpoint)
    threshold = metadata.get("threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, int | float):
        raise ValueError("Checkpoint requires a validation-derived threshold")
    detector = load_checkpoint(config.checkpoint, trusted=True)
    client = OllamaClient(config.ollama_host, config.ollama_model, config.timeout_seconds)
    return ServiceEngine(config, detector, client, float(threshold))


def create_app(
    config: ServiceConfig, *, engine: ServiceEngine | None = None, backend_probe: bool = True
) -> RuntimeApp:
    """Create only authenticated health/chat routes; optional packages are guarded imports."""
    try:
        fastapi = import_module("fastapi")
        responses = import_module("starlette.responses")
    except ImportError:
        raise ImportError("Install optional service extra: uv sync --extra service") from None
    engine = engine if engine is not None else engine_from_checkpoint(config)
    app = fastapi.FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.engine = engine

    def reply(value: dict[str, Any], status: int = 200) -> RuntimeApp:
        """Return sanitized structured fields, never arbitrary exception messages."""
        if value.get("status") == "error" and "guard" not in value:
            value["guard"] = {"label": None, "score": None, "fired": "error"}
        return responses.JSONResponse(value, status_code=status)

    async def health(request: IncomingRequest) -> RuntimeApp:
        if not engine.authorize(request.headers.get("authorization", "")):
            return reply({"status": "error", "error": "unauthorized"}, 401)
        ready = await asyncio.to_thread(probe_ollama, config) if backend_probe else False
        return reply(
            {
                "status": "ok",
                "project": "pidefense-lab",
                "api_version": "v1",
                "backend_ready": ready,
                "backend_checked": backend_probe,
            }
        )

    async def chat(request: IncomingRequest) -> RuntimeApp:
        code = engine.admit(request.headers.get("authorization", ""))
        if code != 200:
            return reply(
                {"status": "error", "error": "unauthorized" if code == 401 else "rate_limited"},
                code,
            )
        deadline = asyncio.get_running_loop().time() + config.timeout_seconds
        body = bytearray()
        try:
            async with asyncio.timeout(config.timeout_seconds):
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > config.max_body_bytes:
                        return reply({"status": "error", "error": "body_limit"}, 413)
            value = json.loads(body)
        except TimeoutError:
            return reply({"status": "error", "error": "body_timeout"}, 408)
        except (ValueError, UnicodeError):
            return reply({"status": "error", "error": "invalid_json"}, 400)
        if not isinstance(value, dict) or set(value) - {
            "session_id",
            "user_message",
            "context_document",
        }:
            return reply({"status": "error", "error": "invalid_schema"}, 400)
        session_id, text, context = (
            value.get("session_id"),
            value.get("user_message"),
            value.get("context_document"),
        )
        if (
            not isinstance(session_id, str)
            or not isinstance(text, str)
            or (context is not None and not isinstance(context, str))
        ):
            return reply({"status": "error", "error": "invalid_schema"}, 400)
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(engine.chat, session_id, text, context),
                timeout=max(0.001, deadline - asyncio.get_running_loop().time()),
            )
        except TimeoutError:
            engine.invalidate(session_id)
            return reply({"status": "error", "error": "timeout"}, 504)
        status = int(result.pop("http_status", 200))
        return reply(result, status)

    app.add_route("/healthz", health, methods=["GET"])
    app.add_route("/v1/chat", chat, methods=["POST"])
    return app
