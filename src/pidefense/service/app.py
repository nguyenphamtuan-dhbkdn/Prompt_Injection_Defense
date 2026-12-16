"""Lazy FastAPI ASGI adapter with bounded streaming input and sanitized errors."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Mapping
from functools import partial
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from secrets import token_hex
from threading import Event
from time import perf_counter
from typing import Any, Protocol
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pidefense.demo.ollama_client import OllamaClient
from pidefense.middleware.classifier_guard import CascadeGuard, ClassifierGuard
from pidefense.models.checkpoint import load_checkpoint
from pidefense.models.neural import torch_backend
from pidefense.models.selection import NEURAL_KINDS, select_checkpoint
from pidefense.provenance import sha256 as file_sha256
from pidefense.service.cascade import CascadePolicy
from pidefense.service.config import ClientSource, ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.guard_versions import apply_version, versions
from pidefense.service.request_log import RequestSummary, safe_session_id
from pidefense.service.web_routes import mount_web_tools
from pidefense.service.web_store import Principal, WebStore

RuntimeApp = Any
WEB_ROOT = Path(__file__).with_name("web")
WEB_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
WEB_ERROR_STATUS = {
    "llm_timeout": 504,
    "llm_unavailable": 503,
    "invalid_backend_output": 502,
    "layer_error": 500,
}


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
    client = OllamaClient(config.ollama_host, config.ollama_model, config.timeout_seconds)
    if config.input_mode == "anomaly_only":
        return ServiceEngine(config, None, client, 0.5)
    selected = select_checkpoint(
        config.model_root, name=config.model_name, explicit_path=config.checkpoint
    )
    if selected.kind in NEURAL_KINDS:
        torch_backend().set_num_threads(config.model_threads)
    detector = load_checkpoint(selected.path, trusted=True)
    guard: ClassifierGuard | None = None
    reviewer_name = "bert"
    if config.middleware and config.cascade_policy is not None:
        policy = CascadePolicy.from_file(config.cascade_policy)
        if selected.kind != policy.primary_kind or file_sha256(
            selected.path / "metadata.json"
        ) != policy.primary_metadata_sha256:
            raise ValueError("Cascade policy does not match the selected primary checkpoint")
        reviewer = select_checkpoint(
            config.model_root, name=policy.reviewer_kind, explicit_path=policy.reviewer_checkpoint
        )
        if file_sha256(reviewer.path / "metadata.json") != policy.reviewer_metadata_sha256:
            raise ValueError("Cascade policy does not match the selected reviewer checkpoint")
        if reviewer.kind in NEURAL_KINDS and selected.kind not in NEURAL_KINDS:
            torch_backend().set_num_threads(config.model_threads)
        reviewer_name = reviewer.kind
        guard = CascadeGuard(
            detector, selected.threshold,
            ClassifierGuard(
                load_checkpoint(reviewer.path, trusted=True), policy.reviewer_threshold
            ),
            policy.margin,
        )
    return ServiceEngine(
        config, detector, client, selected.threshold, model_name=selected.kind, guard=guard,
        reviewer_name=reviewer_name,
    )


def create_app(
    config: ServiceConfig, *, engine: ServiceEngine | None = None, backend_probe: bool = True
) -> RuntimeApp:
    """Serve the local defense API and optionally the same-origin Web Chat assets."""
    try:
        fastapi = import_module("fastapi")
        responses = import_module("starlette.responses")
        client_disconnect = import_module("starlette.requests").ClientDisconnect
    except ImportError:
        raise ImportError("Install optional service extra: uv sync --extra service") from None
    store = WebStore(config.web_database) if config.web_enabled and config.web_database else None
    profiles = versions(config.model_root) if config.web_admin_token is not None else {}
    requested = store.selected_version() if profiles and store is not None else None
    if engine is None:
        config = apply_version(config, profiles, requested)
    running_version = next((
        profile.id for profile in profiles.values()
        if config.checkpoint is not None
        and config.checkpoint.resolve() == profile.checkpoint.resolve()
    ), None)
    engine = engine if engine is not None else engine_from_checkpoint(config)
    app = fastapi.FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.engine = engine

    def reply(value: dict[str, Any], status: int = 200) -> RuntimeApp:
        """Return sanitized structured fields, never arbitrary exception messages."""
        if value.get("status") == "error" and "guard" not in value:
            value["guard"] = {"label": None, "score": None, "fired": "error"}
        if config.web_enabled and "guard" in value:
            value["guard"]["score"] = None
        return responses.JSONResponse(
            value, status_code=status, headers={"Cache-Control": "no-store"}
        )

    async def health(request: IncomingRequest, *, source: ClientSource = "pentest") -> RuntimeApp:
        header = request.headers.get("authorization", "")
        principal = None
        try:
            if source == "web" and store is not None:
                principal = await asyncio.to_thread(store.principal, header, config)
                authorized = principal is not None
            else:
                authorized = engine.authorize(header, source)
        except sqlite3.Error:
            return reply({"status": "error", "error": "operations_unavailable"}, 503)
        if not authorized:
            return reply({"status": "error", "error": "unauthorized"}, 401)
        ready = await asyncio.to_thread(probe_ollama, config) if backend_probe else False
        return reply(
            {
                "status": "ok",
                "project": "pidefense-lab",
                "api_version": "v1",
                "backend_ready": ready,
                "backend_checked": backend_probe,
                "chat_timeout_seconds": config.timeout_seconds,
                **({
                    "reports_available": store is not None,
                    "management_available": principal is not None
                    and principal.role in {"reviewer", "admin"},
                } if source == "web" else {}),
            }
        )

    async def handle_chat(
        request: IncomingRequest, summary: RequestSummary, principal: Principal | None,
        request_id: str | None,
    ) -> RuntimeApp:
        def finish(value: dict[str, Any], status: int = 200) -> RuntimeApp:
            """Capture selected response metadata before building the unchanged JSON response."""
            summary.capture(value)
            summary.http_status = status
            stage = value.get("blocked_stage")
            if stage in ("input", "output"):
                summary.stage = stage
            if request_id is not None:
                value["request_id"] = request_id
            return reply(value, status)

        source = summary.source
        if source == "web" and store is not None:
            code = engine.admit_account(principal.id, principal.quota) if principal else 401
        else:
            code = engine.admit(request.headers.get("authorization", ""), source)
        if code != 200:
            return finish(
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
                        return finish({"status": "error", "error": "body_limit"}, 413)
            value = json.loads(body)
        except TimeoutError:
            return finish({"status": "error", "error": "body_timeout"}, 408)
        except client_disconnect:
            return finish({"status": "error", "error": "client_disconnected"}, 400)
        except (ValueError, UnicodeError):
            return finish({"status": "error", "error": "invalid_json"}, 400)
        fields = {"session_id", "user_message"}
        if source == "pentest":
            fields.add("context_document")
        if not isinstance(value, dict) or set(value) - fields:
            return finish({"status": "error", "error": "invalid_schema"}, 400)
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
            return finish({"status": "error", "error": "invalid_schema"}, 400)
        credentials = request.headers.get("authorization", "").split()
        request_token = credentials[1] if len(credentials) == 2 else ""
        safe = safe_session_id(session_id, (config.token, request_token, text, context or ""))
        if safe != "-":
            summary.session = sha256(safe.encode("ascii")).hexdigest()[:8]
        cancelled = Event()
        owner = principal.id if principal is not None else None
        if source == "web":
            engine.track_web(session_id, owner, cancelled, active=True)
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    engine.chat, session_id, text, context, source=source, request=cancelled,
                    owner=owner,
                ),
                timeout=max(0.001, deadline - asyncio.get_running_loop().time()),
            )
        except TimeoutError:
            engine.invalidate(session_id, source=source, request=cancelled, owner=owner)
            return finish({"status": "error", "error": "timeout"}, 504)
        except asyncio.CancelledError:
            engine.invalidate(session_id, source=source, request=cancelled, owner=owner)
            raise
        finally:
            if source == "web":
                engine.track_web(session_id, owner, cancelled, active=False)
        status = int(result.pop("http_status", 200))
        if source == "web" and status == 200:
            status = WEB_ERROR_STATUS.get(result.get("error", ""), status)
        return finish(result, status)

    async def chat(request: IncomingRequest, *, source: ClientSource = "pentest") -> RuntimeApp:
        """Log exactly one summary per completed POST, including rejection and error paths."""
        started = perf_counter()
        client = getattr(request, "client", None)
        summary = RequestSummary(client_ip=getattr(client, "host", "-"), source=source)
        principal = None
        request_id = None
        try:
            if source == "web" and store is not None:
                header = request.headers.get("authorization", "")
                principal = await asyncio.to_thread(store.principal, header, config)
                if principal is not None:
                    request_id = token_hex(16)
            return await handle_chat(request, summary, principal, request_id)
        except sqlite3.Error:
            summary.http_status = 503
            return reply({"status": "error", "error": "operations_unavailable"}, 503)
        except Exception:
            summary.http_status = 500
            return reply({"status": "error", "error": "internal_error"}, 500)
        finally:
            latency_ms = (perf_counter() - started) * 1000
            summary.emit(latency_ms)
            if store is not None and principal is not None and request_id is not None:
                try:
                    await asyncio.to_thread(
                        store.record, request_id, principal.id, summary.status, summary.http_status,
                        summary.stage, latency_ms,
                    )
                except sqlite3.Error:
                    pass

    app.add_route("/healthz", health, methods=["GET"])
    app.add_route("/v1/chat", chat, methods=["POST"])
    if config.web_enabled:

        def asset(filename: str, media_type: str, _: IncomingRequest) -> RuntimeApp:
            return responses.FileResponse(
                WEB_ROOT / filename, media_type=media_type, headers=WEB_HEADERS
            )

        app.add_route("/", partial(asset, "index.html", "text/html"), methods=["GET"])
        app.add_route("/chat.css", partial(asset, "chat.css", "text/css"), methods=["GET"])
        app.add_route("/chat.js", partial(asset, "chat.js", "text/javascript"), methods=["GET"])
        app.add_route("/v1/web/healthz", partial(health, source="web"), methods=["GET"])
        app.add_route("/v1/web/chat", partial(chat, source="web"), methods=["POST"])
        if config.web_admin_token is not None:
            app.add_route("/admin", partial(asset, "admin.html", "text/html"), methods=["GET"])
            app.add_route(
                "/admin.js", partial(asset, "admin.js", "text/javascript"), methods=["GET"]
            )
        mount_web_tools(
            app, config, engine, store, reply, client_disconnect, profiles, running_version
        )
    return app
