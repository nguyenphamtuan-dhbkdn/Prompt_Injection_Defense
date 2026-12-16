"""Request-scoped telemetry, sanitized Python logging, and ASGI access capture."""

import asyncio
import ipaddress
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from hmac import new as hmac_new
from pathlib import Path
from time import perf_counter, sleep
from types import TracebackType
from typing import Any
from uuid import uuid4

from pidefense.service.json_journal import JsonJournal, LogKind, LogRow
from pidefense.service.telemetry_config import TelemetryConfig, redact
from pidefense.service.web_store import Principal

ASGI = Callable[..., Awaitable[None]]
_ATTRIBUTE = re.compile(r"[A-Za-z0-9_.:+-]{1,90}")
_AGENT = re.compile(
    r"(?i)(?:^|[ (])((?:Edg|Chrome|Firefox|Safari|Version|curl|python-httpx|Mozilla)/\d{1,4})"
)
_ERROR_CODES = {
    "file_scan_failed", "internal_error", "invalid_backend_output", "layer_error",
    "llm_timeout", "llm_unavailable", "operations_unavailable", "timeout",
}


@dataclass
class Observation:
    """Store request metadata only, with shared context across asyncio worker threads."""

    request_id: str
    journal: "Telemetry"
    resolved: bool = False
    username: str | None = None
    check: tuple[str, str, float | None] | None = None
    decision: LogRow | None = None
    problem: tuple[str, BaseException | None] | None = None


_current: ContextVar[Observation | None] = ContextVar("pidefense_observation", default=None)


def now_iso() -> str:
    """Return a sortable UTC ISO 8601 timestamp."""
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def request_key() -> str | None:
    """Return the server-issued request correlation identifier."""
    record = _current.get()
    return record.request_id if record else None


def identify(account: Principal | None) -> None:
    """Attach a validated username or a stable pseudonym for legacy token accounts."""
    record = _current.get()
    if record is not None:
        record.resolved = True
        if account is not None:
            name = account.username or (
                "quan-tri" if account.role == "admin" else "tk-" + account.id[:12]
            )
            record.username = redact(name, record.journal.secrets, 48)


def _metadata_name(value: object) -> str | None:
    return value if isinstance(value, str) and _ATTRIBUTE.fullmatch(value) else None


def _score(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 1:
        return float(value)
    return None


def observe_check(source: str, detector: str, score: float) -> None:
    """Capture the last input check so final decisions can attribute the actual trigger."""
    record = _current.get()
    if record is not None:
        record.check = (source, detector, _score(score))


def observe_result(value: Mapping[str, Any], *, source: str, screening: bool = True) -> None:
    """Record one final decision per screened chat request or scanned file."""
    record = _current.get()
    if record is None:
        return
    code = value.get("error")
    if isinstance(code, str) and code in _ERROR_CODES and record.problem is None:
        record.problem = (code, None)
    status = value.get("status")
    if not screening or status not in ("blocked", "allowed", "clean"):
        return
    blocked = status == "blocked"
    check_source, detector, score = record.check or (source, "unknown", None)
    if source == "uploaded_file":
        detector = _metadata_name(value.get("detector")) or ("pdf_policy" if blocked else detector)
        score = _score(value.get("trigger_score", value.get("score")))
    elif value.get("blocked_stage") == "output":
        check_source, detector, score = "output", "output_filter", None
    elif blocked and record.check is None:
        detector = "length_limit"
    record.decision = {
        "source": check_source, "detector": _metadata_name(detector),
        "decision": "blocked" if blocked else "allowed",
        "label": "injection" if blocked and detector not in {"length_limit", "pdf_policy"}
        else "benign" if not blocked else None,
        "score": score,
    }


def note_error(code: str, exc: BaseException | None = None) -> None:
    """Capture a fixed error code and traceback structure, dropping exception text."""
    record = _current.get()
    if record is not None:
        record.problem = (code if code in _ERROR_CODES else "internal_error", exc)


def safe_trace(trace: TracebackType | None, secrets: tuple[str, ...]) -> str | None:
    """Capture frame filenames and line numbers without locals or source text."""
    frames: list[str] = []
    while trace is not None:
        filename = Path(trace.tb_frame.f_code.co_filename).name
        frames.append(redact(f"{filename}:{trace.tb_lineno}", secrets, 110))
        trace = trace.tb_next
        if len(frames) >= 16:
            break
    return "\n".join(frames) if frames else None


class Telemetry:
    """Write allowlisted metadata while isolating disk and locking failures."""

    def __init__(
        self, directory: Path, config: TelemetryConfig, secrets: tuple[str, ...]
    ) -> None:
        """Bind locally validated settings to this application instance."""
        self.config = config
        self.secrets = secrets
        self.journal = JsonJournal(directory, config)

    def write(self, kind: LogKind, row: LogRow) -> bool:
        """Try bounded retries when workers briefly contend for the append lock."""
        for attempt in range(7):
            try:
                return self.journal.write(kind, row)
            except OSError as exc:
                if exc.errno not in {13, 11, 36} or attempt == 6:
                    return False
                sleep(0.007 * (attempt + 1))
            except (UnicodeError, ValueError):
                return False
        return False

    def ip(self, value: object) -> str | None:
        """Mask IPv4 to /24 and IPv6 to /64, or HMAC the normalized IP address."""
        if not isinstance(value, str):
            return None
        try:
            address = ipaddress.ip_address(value.split("%", 1)[0])
        except ValueError:
            return None
        if self.config.ip_mode == "full":
            return str(address)
        if self.config.ip_mode == "hash":
            digest = hmac_new(self.config.ip_salt.encode(), address.packed, sha256)
            return digest.hexdigest()[:24]
        prefix = 24 if address.version == 4 else 64
        return str(ipaddress.ip_network((address, prefix), strict=False))

    def write_error(
        self, level: str, name: str, code: str, record: Observation | None = None,
        exc_type: type[BaseException] | None = None, trace: TracebackType | None = None,
    ) -> None:
        """Use fixed messages when arbitrary exceptions or logger messages may contain data."""
        self.write("error", {
            "time": now_iso(), "level": level,
            "logger": redact(_metadata_name(name) or "python", self.secrets),
            "message": redact(code, self.secrets),
            "exception": redact(_metadata_name(exc_type.__name__) or "Exception", self.secrets)
            if exc_type else None,
            "stack_trace": safe_trace(trace, self.secrets),
            "request_id": record.request_id if record else None,
            "username": record.username if record else None,
        })

    def complete(
        self, scope: dict[str, Any], observation: Observation, elapsed: float, status: int,
        size: int, routes: Iterable[Any],
    ) -> None:
        """Emit access and associated outcome records using route templates and body sizes."""
        stamp = now_iso()
        path = next((
            route.path for route in routes if hasattr(route, "path_regex")
            and route.path_regex.fullmatch(scope.get("path", ""))
        ), "/[khong-khop]")
        agent = next(
            (value[:512].decode("latin-1") for key, value in scope.get("headers", ())
             if key == b"user-agent"), "",
        )
        method = scope.get("method")
        client = scope.get("client")
        self.write("access", {
            "time": stamp, "request_id": observation.request_id,
            "method": method if method in (
                "GET", "POST", "DELETE", "HEAD", "PUT", "PATCH", "OPTIONS"
            ) else "OTHER",
            "path": path, "status": status, "latency_ms": elapsed, "response_bytes": size,
            "username": observation.username, "ip": self.ip(client[0]) if client else None,
            "user_agent": " ".join(_AGENT.findall(agent)[:4]) or None,
        })
        if observation.decision is not None:
            self.write("guard", {
                "time": stamp, "request_id": observation.request_id,
                "username": observation.username, "latency_ms": elapsed, **observation.decision,
            })
        if observation.problem is not None or status >= 500:
            code, exception = observation.problem or (f"http_{status}", None)
            self.write_error(
                "ERROR", "pidefense.service", code, observation,
                type(exception) if exception is not None else None,
                exception.__traceback__ if exception is not None else None,
            )


class OperationalLogHandler(logging.Handler):
    """Capture Python warnings and errors without interpolating arbitrary log arguments."""

    def __init__(self, telemetry: Telemetry) -> None:
        """Attach to the launcher process logger and persisted operational journal."""
        super().__init__(logging.WARNING)
        self.telemetry = telemetry

    def emit(self, record: logging.LogRecord) -> None:
        """Discard free-form text and keep bounded origin and sanitized exception frames."""
        observation = _current.get()
        if observation is not None and observation.journal is not self.telemetry:
            return
        kind, _, trace = record.exc_info or (None, None, None)
        if record.levelno >= logging.CRITICAL:
            level = "CRITICAL"
        else:
            level = "ERROR" if record.levelno >= logging.ERROR else "WARNING"
        self.telemetry.write_error(
            level, record.name, "python_warning" if level == "WARNING" else "python_error",
            observation, kind, trace,
        )


class AccessCapture:
    """Wrap ASGI without inspecting request bodies, response text or credential values."""

    def __init__(
        self, app: ASGI, telemetry: Telemetry, routes: Iterable[Any],
        resolve: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        """Keep a live router reference for trusted route templates."""
        self.app, self.telemetry, self.routes, self.resolve = app, telemetry, routes, resolve

    async def __call__(
        self, scope: dict[str, Any], receive: ASGI, send: ASGI
    ) -> None:
        """Set X-Request-ID and account for emitted ASGI body bytes."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = perf_counter()
        observation = Observation(str(uuid4()), self.telemetry)
        token = _current.set(observation)
        status, size, completed = 0, 0, False

        async def counted(message: dict[str, Any]) -> None:
            nonlocal status, size, completed
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(key, value) for key, value in message.get("headers", ())
                           if key.lower() != b"x-request-id"]
                headers.append((b"x-request-id", observation.request_id.encode("ascii")))
                message = {**message, "headers": headers}
            elif message["type"] == "http.response.body":
                if scope.get("method") != "HEAD":
                    size += len(message.get("body", b""))
                completed = not message.get("more_body", False)
            await send(message)

        try:
            await self.app(scope, receive, counted)
        except Exception as exc:
            note_error("internal_error", exc)
            if status == 0:
                body = b'{"status":"error","error":"internal_error"}'
                await counted({"type": "http.response.start", "status": 500, "headers": [
                    (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                ]})
                await counted({"type": "http.response.body", "body": body})
            elif not completed:
                raise
        finally:
            elapsed = round((perf_counter() - started) * 1000, 2)
            try:
                if not observation.resolved:
                    await self.resolve(scope)
                await asyncio.to_thread(
                    self.telemetry.complete, scope, observation, elapsed, status or 499, size,
                    self.routes,
                )
            finally:
                _current.reset(token)
