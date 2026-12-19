"""Lazy FastAPI ASGI adapter with bounded streaming input and sanitized errors."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from secrets import token_hex
from threading import Event
from time import perf_counter
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pidefense.demo.ollama_client import OllamaClient
from pidefense.middleware.classifier_guard import CascadeGuard, ClassifierGuard
from pidefense.models.checkpoint import load_checkpoint
from pidefense.models.neural import torch_backend
from pidefense.models.selection import NEURAL_KINDS, select_checkpoint
from pidefense.provenance import sha256 as file_sha256
from pidefense.service.admin_queries import mount_admin_queries
from pidefense.service.cascade import CascadePolicy
from pidefense.service.config import ClientSource, ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.file_routes import SHARED_OWNER, mount_files
from pidefense.service.file_scan import FileRejected
from pidefense.service.guard_versions import apply_version, versions
from pidefense.service.request_log import RequestSummary, safe_session_id
from pidefense.service.telemetry import (
    AccessCapture,
    Telemetry,
    note_error,
    observe_result,
    request_key,
)
from pidefense.service.web_auth import WebAuth, browser_write
from pidefense.service.web_routes import (
    Incoming,
    mount_account_routes,
    mount_web_tools,
    web_principal,
)
from pidefense.service.web_store import BlockEvidence, Principal, WebStore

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
    store = (
        WebStore(config.web_database, config)
        if config.web_enabled and config.web_database else None
    )
    auth = WebAuth(config, store) if config.account_web and store is not None else None
    profiles = versions(config.model_root) if config.managed_web else {}
    requested = store.selected_version() if profiles and store is not None else None
    if engine is None:
        config = apply_version(config, profiles, requested)
    running_version = next((
        profile.id for profile in profiles.values()
        if config.checkpoint is not None
        and config.checkpoint.resolve() == profile.checkpoint.resolve()
    ), None)
    engine = engine if engine is not None else engine_from_checkpoint(config)
    try:
        app_version = version("pidefense")
    except PackageNotFoundError:
        app_version = "v1"
    directory = config.telemetry.directory
    if directory is None and config.managed_web and store is not None:
        directory = store.path.with_name(store.path.stem + "-logs")
    secrets = tuple(value for value in (
        config.token, config.web_token, config.web_admin_token, config.super_admin_password,
        config.telemetry.ip_salt,
    ) if value)
    telemetry = Telemetry(directory, config.telemetry, secrets) if directory is not None else None

    @asynccontextmanager
    async def lifespan(_: RuntimeApp) -> AsyncIterator[None]:
        if telemetry is None and store is None:
            yield
            return

        async def expire() -> None:
            while True:
                await asyncio.sleep(60)
                if store is not None:
                    try:
                        await asyncio.to_thread(store.expire)
                    except sqlite3.Error as exc:
                        note_error("operations_unavailable", exc)
                if telemetry is not None:
                    await asyncio.to_thread(telemetry.journal.prune)

        if telemetry is not None:
            await asyncio.to_thread(telemetry.journal.prune)
        task = asyncio.create_task(expire())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = fastapi.FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.engine = engine
    if telemetry is not None:
        app.state.telemetry = telemetry

        async def resolve(scope: dict[str, Any]) -> None:
            if store is None:
                return
            request = fastapi.Request(scope)
            if request.headers.get("cookie" if auth is not None else "authorization"):
                try:
                    await web_principal(request, config, store, auth)
                except sqlite3.Error:
                    pass

        app.add_middleware(AccessCapture, telemetry=telemetry, routes=app.router.routes,
                           resolve=resolve)

    def reply(value: dict[str, Any], status: int = 200) -> RuntimeApp:
        """Return sanitized structured fields, never arbitrary exception messages."""
        if value.get("status") == "error" and "guard" not in value:
            value["guard"] = {"label": None, "score": None, "fired": "error"}
        if config.web_enabled and "guard" in value:
            value["guard"]["score"] = None
        return responses.JSONResponse(
            value, status_code=status, headers={"Cache-Control": "no-store"}
        )

    if config.managed_web and store is not None and telemetry is not None:
        mount_admin_queries(app, config, store, auth, telemetry, reply)

    async def health(request: Incoming, *, source: ClientSource = "pentest") -> RuntimeApp:
        header = request.headers.get("authorization", "")
        principal = None
        reporting_enabled = False
        try:
            if source == "web" and store is not None:
                principal = await web_principal(request, config, store, auth)
                authorized = principal is not None
                if config.managed_web and principal is not None:
                    access = await asyncio.to_thread(store.report_access, principal.id)
                    reporting_enabled = access["enabled"]
            else:
                client_ip = getattr(getattr(request, "client", None), "host", None)
                authorized = engine.authorize(header, source, client_ip=client_ip)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return reply({"status": "error", "error": "operations_unavailable"}, 503)
        if not authorized:
            return reply({"status": "error", "error": "unauthorized"}, 401)
        ready = await asyncio.to_thread(probe_ollama, config) if backend_probe else False
        return reply(
            {
                "status": "ok",
                "project": "pidefense-lab",
                "api_version": "v1",
                "app_version": app_version,
                "backend_ready": ready,
                "backend_checked": backend_probe,
                "chat_timeout_seconds": config.timeout_seconds,
                **({
                    "reports_available": store is not None,
                    "reporting_enabled": reporting_enabled,
                    "management_available": principal is not None
                    and principal.role in {"reviewer", "admin"},
                    "username": principal.username if principal is not None else None,
                    "uploads": {
                        "formats": config.uploads.formats,
                        "max_bytes": config.uploads.max_bytes,
                        "max_per_message": config.uploads.max_per_message,
                        "timeout_seconds": (
                            config.timeout_seconds + config.uploads.pdf_timeout_seconds
                            + config.uploads.scan_timeout_seconds
                        ),
                    } if config.uploads.enabled else None,
                } if source == "web" else {}),
            }
        )

    async def handle_chat(
        request: Incoming, summary: RequestSummary, principal: Principal | None,
        request_id: str | None, started: float,
    ) -> RuntimeApp:
        def finish(value: dict[str, Any], status: int = 200) -> RuntimeApp:
            """Capture selected response metadata before building the unchanged JSON response."""
            summary.capture(value)
            summary.http_status = status
            observe_result(value, source="user_message", screening=config.middleware)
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
            code = engine.admit(
                request.headers.get("authorization", ""), source, client_ip=summary.client_ip,
            )
        if code != 200:
            return finish(
                {"status": "error", "error": "unauthorized" if code == 401 else "rate_limited"},
                code,
            )
        if source == "pentest" and config.lab_client_ip is not None:
            if "origin" in request.headers:
                return finish({"status": "error", "error": "invalid_origin"}, 403)
            content_type = request.headers.get("content-type", "").partition(";")[0]
            if content_type.strip().lower() != "application/json":
                return finish({"status": "error", "error": "unsupported_media_type"}, 415)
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
        elif config.uploads.enabled:
            fields.add("file_ids")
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
        uploaded_context: tuple[str, ...] = ()
        if "file_ids" in value:
            ids = value["file_ids"]
            if not isinstance(ids, list):
                return finish({"status": "error", "error": "invalid_schema"}, 400)
            try:
                uploaded_context = engine.files.resolve(owner or SHARED_OWNER, ids)
            except FileRejected as exc:
                return finish({"status": "error", "error": exc.code}, exc.http_status)
        if source == "web":
            engine.track_web(session_id, owner, cancelled, active=True)
        block: list[dict[str, Any]] = []
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    engine.chat, session_id, text, context, source=source, request=cancelled,
                    owner=owner, uploaded_context=uploaded_context,
                    on_block=block.append if config.managed_web and request_id else None,
                ),
                timeout=max(0.001, deadline - asyncio.get_running_loop().time()),
            )
        except TimeoutError as exc:
            note_error("timeout", exc)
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
        if (result.get("status") == "blocked" and store is not None
                and request_id is not None and owner is not None):
            result["reportable"] = False
            try:
                result["reportable"] = await asyncio.to_thread(
                    store.record, request_id, owner, "blocked", status, result.get("blocked_stage"),
                    (perf_counter() - started) * 1000,
                    BlockEvidence(text, block[0] | {"version": running_version}) if block else None,
                )
            except sqlite3.Error as exc:
                note_error("operations_unavailable", exc)
        return finish(result, status)

    async def chat(request: Incoming, *, source: ClientSource = "pentest") -> RuntimeApp:
        """Log exactly one summary per completed POST, including rejection and error paths."""
        started = perf_counter()
        client = getattr(request, "client", None)
        summary = RequestSummary(client_ip=getattr(client, "host", "-"), source=source)
        principal = None
        request_id = None
        try:
            if source == "web" and store is not None:
                if auth is not None and not browser_write(request.headers):
                    summary.http_status = 403
                    return reply({"status": "error", "error": "invalid_origin"}, 403)
                principal = await web_principal(request, config, store, auth)
                if principal is not None:
                    request_id = request_key() or token_hex(16)
            return await handle_chat(request, summary, principal, request_id, started)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            summary.http_status = 503
            return reply({"status": "error", "error": "operations_unavailable"}, 503)
        except Exception as exc:
            note_error("internal_error", exc)
            summary.http_status = 500
            return reply({"status": "error", "error": "internal_error"}, 500)
        finally:
            latency_ms = (perf_counter() - started) * 1000
            peer = (telemetry.ip(summary.client_ip) or "-") if telemetry is not None else None
            summary.emit(latency_ms, stored_ip=peer)
            if (store is not None and principal is not None and request_id is not None
                    and summary.status != "blocked"):
                try:
                    await asyncio.to_thread(
                        store.record, request_id, principal.id, summary.status, summary.http_status,
                        summary.stage, latency_ms,
                    )
                except sqlite3.Error as exc:
                    note_error("operations_unavailable", exc)

    app.add_route("/healthz", health, methods=["GET"])
    app.add_route("/v1/chat", chat, methods=["POST"])
    if config.web_enabled:

        def asset(filename: str, media_type: str, _: Incoming) -> RuntimeApp:
            if media_type == "text/html" and auth is not None:
                html = (WEB_ROOT / filename).read_text(encoding="utf-8")
                return responses.HTMLResponse(
                    html.replace('data-auth-mode="token"', 'data-auth-mode="accounts"'),
                    headers=WEB_HEADERS,
                )
            return responses.FileResponse(
                WEB_ROOT / filename, media_type=media_type, headers=WEB_HEADERS
            )

        app.add_route("/", partial(asset, "index.html", "text/html"), methods=["GET"])
        app.add_route("/chat.css", partial(asset, "chat.css", "text/css"), methods=["GET"])
        app.add_route("/chat.js", partial(asset, "chat.js", "text/javascript"), methods=["GET"])
        app.add_route("/files.js", partial(asset, "files.js", "text/javascript"), methods=["GET"])
        app.add_route("/auth.js", partial(asset, "auth.js", "text/javascript"), methods=["GET"])
        app.add_route("/v1/web/healthz", partial(health, source="web"), methods=["GET"])
        app.add_route("/v1/web/chat", partial(chat, source="web"), methods=["POST"])
        mount_files(app, config, engine, store, auth, reply, client_disconnect, running_version)
        if config.managed_web:
            app.add_route("/admin", partial(asset, "admin.html", "text/html"), methods=["GET"])
            for filename, media in (
                ("admin.css", "text/css"), ("admin.js", "text/javascript"),
                ("admin-charts.js", "text/javascript"), ("admin-logs.js", "text/javascript"),
                ("admin-ui.js", "text/javascript"), ("admin-reports.js", "text/javascript"),
            ):
                app.add_route("/" + filename, partial(asset, filename, media), methods=["GET"])
        mount_web_tools(
            app, config, engine, store, auth, reply, client_disconnect, profiles, running_version
        )
        if auth is not None:
            mount_account_routes(app, auth, reply, client_disconnect)
    return app
