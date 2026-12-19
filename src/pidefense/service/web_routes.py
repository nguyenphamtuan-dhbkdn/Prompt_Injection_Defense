"""Same-origin Web Chat operations and server-authorized administration routes."""

import asyncio
import json
import re
import sqlite3
from collections.abc import AsyncIterator, Callable, Mapping
from functools import partial
from importlib import import_module
from tempfile import TemporaryFile
from typing import Any, Protocol

from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.guard_versions import GuardVersion
from pidefense.service.report_export import ExportRequest, write_report_export
from pidefense.service.telemetry import identify, note_error
from pidefense.service.web_auth import COOKIE, SESSION_AGE, AuthLimited, WebAuth, browser_write
from pidefense.service.web_store import Principal, UsernameTaken, WebStore

RuntimeApp = Any
Reply = Callable[[dict[str, Any], int], RuntimeApp]
REPORT_ID = re.compile(r"[a-f0-9-]{32,36}")


class Incoming(Protocol):
    """Provide just the HTTP fields used by the operations routes."""

    headers: Mapping[str, str]
    cookies: Mapping[str, str]
    url: Any
    query_params: Mapping[str, str]

    def stream(self) -> AsyncIterator[bytes]:
        """Read the request as bounded chunks."""
        ...


class BadAction(ValueError):
    """Carry a public error code from a bounded action parser."""

    def __init__(self, code: str, status: int = 400) -> None:
        """Preserve the HTTP status for malformed or too-large bodies."""
        super().__init__(code)
        self.status = status


async def action_body(
    request: Incoming, disconnect: type[Exception], limit: int = 2048,
) -> dict[str, Any]:
    """Read a bounded single JSON object without logging any of its fields."""
    body = bytearray()
    try:
        async with asyncio.timeout(5):
            async for piece in request.stream():
                if len(body) + len(piece) > limit:
                    raise BadAction("body_limit", 413)
                body.extend(piece)
        value = json.loads(body)
    except TimeoutError:
        raise BadAction("body_timeout", 408) from None
    except disconnect:
        raise BadAction("client_disconnected") from None
    except (json.JSONDecodeError, UnicodeError):
        raise BadAction("invalid_json") from None
    if not isinstance(value, dict):
        raise BadAction("invalid_schema")
    return value


def fields(value: dict[str, Any], **expected: type) -> None:
    """Reject unknown fields and Python's bool-as-int coercion."""
    if value.keys() != expected.keys() or any(
        type(value[key]) is not kind for key, kind in expected.items()
    ):
        raise BadAction("invalid_schema")


def valid_report_id(value: str) -> str:
    """Accept only server-issued hexadecimal request ID formats."""
    if REPORT_ID.fullmatch(value) is None:
        raise BadAction("invalid_schema")
    return value


async def web_principal(
    request: Incoming, config: ServiceConfig, store: WebStore, auth: WebAuth | None
) -> Principal | None:
    """Resolve the configured Web Chat credential on a worker thread."""
    if auth is not None:
        principal = await asyncio.to_thread(auth.principal, request.cookies.get(COOKIE, ""))
    else:
        header = request.headers.get("authorization", "")
        principal = await asyncio.to_thread(store.principal, header, config)
    identify(principal)
    return principal


def mount_account_routes(
    app: RuntimeApp, auth: WebAuth, reply: Reply, disconnect: type[Exception]
) -> None:
    """Expose JSON registration, login and logout without exposing session credentials."""

    def failure(code: str, status: int) -> RuntimeApp:
        return reply({"status": "error", "error": code}, status)

    async def authenticate(request: Incoming, *, register: bool) -> RuntimeApp:
        if not browser_write(request.headers):
            return failure("invalid_origin", 403)
        try:
            value = await action_body(request, disconnect)
            fields(value, username=str, password=str)
            address = getattr(getattr(request, "client", None), "host", "-")
            principal = await asyncio.to_thread(
                auth.authenticate, value["username"], value["password"], address, register=register
            )
            if principal is None:
                return failure("invalid_credentials", 401)
            identify(principal)
            token = auth.issue(principal, request.cookies.get(COOKIE, ""))
            response = reply({"status": "ok", "role": principal.role}, 201 if register else 200)
            response.set_cookie(
                COOKIE, token, max_age=SESSION_AGE, secure=request.url.scheme == "https",
                httponly=True, samesite="strict",
            )
            return response
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except UsernameTaken:
            return failure("username_taken", 409)
        except AuthLimited:
            return failure("rate_limited", 429)
        except ValueError:
            return failure("invalid_credentials", 400)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    async def logout(request: Incoming) -> RuntimeApp:
        if not browser_write(request.headers):
            return failure("invalid_origin", 403)
        auth.sign_out(request.cookies.get(COOKIE, ""))
        response = reply({"status": "ok"}, 200)
        response.delete_cookie(
            COOKIE, secure=request.url.scheme == "https", httponly=True, samesite="strict"
        )
        return response

    app.add_route("/v1/auth/register", partial(authenticate, register=True), methods=["POST"])
    app.add_route("/v1/auth/login", partial(authenticate, register=False), methods=["POST"])
    app.add_route("/v1/auth/logout", logout, methods=["POST"])


def mount_web_tools(
    app: RuntimeApp,
    config: ServiceConfig,
    engine: ServiceEngine,
    store: WebStore | None,
    auth: WebAuth | None,
    reply: Reply,
    disconnect: type[Exception],
    profiles: dict[str, GuardVersion],
    running_version: str | None,
) -> None:
    """Attach user operations and administrator APIs to the existing origin."""

    def failure(code: str, status: int) -> RuntimeApp:
        return reply({"status": "error", "error": code}, status)

    async def principal(request: Incoming) -> Principal | None:
        header = request.headers.get("authorization", "")
        if store is not None:
            return await web_principal(request, config, store, auth)
        if engine.authorize(header, "web"):
            return Principal("legacy", "user", config.requests_per_minute)
        return None

    async def end_session(request: Incoming) -> RuntimeApp:
        try:
            if auth is not None and not browser_write(request.headers):
                return failure("invalid_origin", 403)
            owner = await principal(request)
            if owner is None:
                return failure("unauthorized", 401)
            value = await action_body(request, disconnect)
            fields(value, session_id=str)
            if re.fullmatch(r"[A-Za-z0-9_-]{1,96}", value["session_id"]) is None:
                raise BadAction("invalid_session")
            engine.invalidate(
                value["session_id"], source="web", owner=owner.id if store else None
            )
            return reply({"status": "ended"}, 200)
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    app.add_route("/v1/web/session/end", end_session, methods=["POST"])
    if store is None:
        return
    database = store

    async def reports(request: Incoming, *, create: bool) -> RuntimeApp:
        try:
            owner = await principal(request)
            if owner is None:
                return failure("unauthorized", 401)
            if not create:
                rows = await asyncio.to_thread(database.reports, owner.id)
                return reply({"reports": rows}, 200)
            if auth is not None and not browser_write(request.headers):
                return failure("invalid_origin", 403)
            access = await asyncio.to_thread(database.report_access, owner.id)
            if not config.managed_web or not access["enabled"]:
                return failure("reporting_disabled", 403)
            if engine.admit_report(owner.id) == 429:
                return failure("report_rate_limit", 429)
            value = await action_body(request, disconnect, 32768)
            value.pop("prompt", None)
            value.pop("user_message", None)
            value.setdefault("note", "")
            value.setdefault("training_consent", False)
            fields(value, request_id=str, reason=str, note=str, training_consent=bool)
            result = await asyncio.to_thread(
                database.report, owner.id, valid_report_id(value["request_id"]),
                value["reason"], value["note"], value["training_consent"],
            )
            status = {"reporting_disabled": 403, "not_found": 404, "already_reported": 409,
                      "report_expired": 410}
            return reply({"status": result}, 200) if result == "received" else failure(
                result, status[result],
            )
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except ValueError as exc:
            code = "note_limit" if str(exc) == "note_limit" else "invalid_report_reason"
            return failure(code, 400)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    async def report_access(request: Incoming) -> RuntimeApp:
        try:
            owner = await principal(request)
            if owner is None:
                return failure("unauthorized", 401)
            event = request.query_params.get("request_id")
            data = await asyncio.to_thread(database.report_access, owner.id,
                                           valid_report_id(event) if event else None)
            data["enabled"] = config.managed_web and data["enabled"]
            data["reportable"] = data["enabled"] and data["reportable"]
            return reply(data, 200)
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    async def withdraw_consent(request: Incoming) -> RuntimeApp:
        owner = await principal(request)
        if owner is None:
            return failure("unauthorized", 401)
        if not browser_write(request.headers):
            return failure("invalid_origin", 403)
        try:
            value = await action_body(request, disconnect)
            fields(value, request_id=str)
            found = await asyncio.to_thread(
                database.withdraw_report_consent, owner.id, valid_report_id(value["request_id"]),
            )
            return reply({"status": "withdrawn"}, 200) if found else failure("not_found", 404)
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    app.add_route("/v1/web/reports", partial(reports, create=False), methods=["GET"])
    app.add_route("/v1/web/reports", partial(reports, create=True), methods=["POST"])
    app.add_route("/v1/web/report-settings", report_access, methods=["GET"])
    if not config.managed_web:
        return
    app.add_route("/v1/web/reports/withdraw-consent", withdraw_consent, methods=["POST"])
    export_slot = asyncio.Semaphore(1)
    streaming = import_module("starlette.responses").StreamingResponse
    run_worker = import_module("starlette.concurrency").run_in_threadpool

    def recheck(text: str) -> str:
        try:
            if not engine.fits_context_chunk(text):
                return "not_checked_length"
            decision = engine.guard.check(text)
            if decision.rule_id:
                return "rule_match"
            return "high_score" if decision.score >= 0.95 else "clear"
        except Exception:
            return "check_failed"

    async def export_reports(request: Incoming) -> RuntimeApp:
        try:
            operator = await principal(request)
            if operator is None:
                return failure("unauthorized", 401)
            if operator.role != "admin":
                return failure("forbidden", 403)
            if not browser_write(request.headers):
                return failure("invalid_origin", 403)
            value = await action_body(request, disconnect)
            start, end = value.pop("start", None), value.pop("end", None)
            if any(t is not None and type(t) is not int for t in (start, end)):
                raise BadAction("invalid_export_filters")
            fields(value, kind=str, format=str, stage=str, language=str, recheck=bool)
            options = ExportRequest(start=start, end=end, **value)
            if engine.admit_report_export(operator.id) == 429:
                return failure("report_export_rate_limit", 429)
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except ValueError:
            return failure("invalid_export_filters", 400)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)
        actor = operator.id

        async def send_export(scope: RuntimeApp, receive: RuntimeApp, send: RuntimeApp) -> None:
            if export_slot.locked():
                await failure("report_export_busy", 503)(scope, receive, send)
                return
            async with export_slot:
                try:
                    handle = TemporaryFile(mode="w+b")
                except OSError as exc:
                    note_error("report_export_unavailable", exc)
                    await failure("report_export_unavailable", 503)(scope, receive, send)
                    return
                with handle:
                    try:
                        size = await run_worker(
                            write_report_export, handle, database, config, actor, options, recheck,
                        )
                    except (OSError, sqlite3.Error, TimeoutError, ValueError) as exc:
                        note_error("report_export_unavailable", exc)
                        await failure("report_export_unavailable", 503)(scope, receive, send)
                        return
                    response = streaming(
                        iter(lambda: handle.read(65_536), b""), media_type="application/zip",
                        headers={
                            "Content-Length": str(size), "Cache-Control": "no-store",
                            "Content-Disposition": 'attachment; filename="bao-cao-chan-nham.zip"',
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
                    try:
                        async with asyncio.timeout(120):
                            await response(scope, receive, send)
                    except TimeoutError:
                        # Let the server close an incomplete HTTP download.
                        raise TimeoutError("report_download_timeout") from None

        return send_export

    app.add_route("/v1/admin/reports/export", export_reports, methods=["POST"])

    async def admin(request: Incoming, *, action: str) -> RuntimeApp:
        try:
            operator = await principal(request)
            if operator is None:
                return failure("unauthorized", 401)
            if operator.role not in {"reviewer", "admin"}:
                return failure("forbidden", 403)
            is_admin = operator.role == "admin"
            if action == "overview":
                dashboard = await asyncio.to_thread(database.dashboard, accounts=is_admin)
                result: dict[str, Any] = {
                    "role": operator.role, "dashboard": dashboard,
                    "username": operator.username,
                }
                if is_admin:
                    queue = await asyncio.to_thread(database.report_queue, "", "", "", 1)
                    result["reports_pending"] = queue["pending"]
                    pending = await asyncio.to_thread(database.selected_version)
                    result["versions"] = [item.public() for item in profiles.values()]
                    result["running_version"] = running_version
                    result["pending_version"] = pending
                return reply(result, 200)
            if not is_admin:
                return failure("forbidden", 403)
            if action == "report_queue":
                query = request.query_params
                page = query.get("page", "1")
                search = query.get("q", "").strip().lower()
                if re.fullmatch(r"[1-9][0-9]{0,5}", page) is None or len(search) > 36:
                    raise BadAction("invalid_action")
                data = await asyncio.to_thread(
                    database.report_queue, search, query.get("state", ""), query.get("stage", ""),
                    int(page),
                )
                return reply(data, 200)
            if action == "report_detail":
                event = valid_report_id(getattr(request, "path_params", {}).get("request_id", ""))
                detail = await asyncio.to_thread(database.report_detail, operator.id, event)
                if detail is not None and not config.report_show_rule:
                    detail["details"].pop("rule", None)
                return reply(detail, 200) if detail is not None else failure("not_found", 404)
            if auth is not None and not browser_write(request.headers):
                return failure("invalid_origin", 403)
            value = await action_body(request, disconnect, 4096 if action == "review" else 2048)
            if action == "report_setting":
                fields(value, enabled=bool)
                setting = await asyncio.to_thread(database.set_reports_enabled, operator.id,
                                                  value["enabled"])
                return reply(setting, 200)
            if action == "report_purge":
                fields(value, request_id=str)
                deleted = await asyncio.to_thread(database.purge_report_content, operator.id,
                                                  valid_report_id(value["request_id"]))
                return reply({"status": "deleted"}, 200) if deleted else failure("not_found", 404)
            if action == "review":
                value.setdefault("note", "")
                fields(value, request_id=str, outcome=str, note=str)
                reviewed = await asyncio.to_thread(
                    database.review, operator.id, valid_report_id(value["request_id"]),
                    value["outcome"], value["note"],
                )
                if not reviewed:
                    return failure("not_pending", 409)
                return reply({"status": "reviewed"}, 200)
            if action == "create_account":
                fields(value, name=str, role=str, quota=int)
                account = await asyncio.to_thread(
                    database.create_account, operator.id, value["name"], value["role"],
                    value["quota"],
                )
                return reply({"account": account}, 201)
            if action == "role":
                fields(value, account_id=str, role=str)
                changed = await asyncio.to_thread(
                    database.change_role, operator.id, value["account_id"], value["role"]
                )
                return reply({"status": "updated"}, 200) if changed else failure("not_found", 404)
            if action == "quota":
                fields(value, account_id=str, quota=int)
                changed = await asyncio.to_thread(
                    database.change_quota, operator.id, value["account_id"], value["quota"]
                )
                return reply({"status": "updated"}, 200) if changed else failure("not_found", 404)
            if action == "revoke":
                fields(value, account_id=str)
                revoked = await asyncio.to_thread(database.revoke, operator.id, value["account_id"])
                if not revoked:
                    return failure("not_found", 404)
                engine.clear_account(value["account_id"])
                return reply({"status": "revoked"}, 200)
            fields(value, version=str)
            requested = profiles.get(value["version"])
            if requested is None:
                return failure("unknown_version", 404)
            if not requested.ready:
                return failure("version_not_approved", 409)
            await asyncio.to_thread(database.schedule_version, operator.id, requested.id)
            return reply({"status": "scheduled", "version": requested.id}, 200)
        except BadAction as exc:
            return failure(str(exc), exc.status)
        except ValueError:
            return failure("invalid_action", 400)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return failure("operations_unavailable", 503)

    legacy_route = ("accounts", "create_account", "POST")
    role_route = ("accounts/role", "role", "POST")
    for suffix, action, method in (
        ("overview", "overview", "GET"),
        ("reports", "report_queue", "GET"),
        ("reports/settings", "report_setting", "POST"),
        ("reports/review", "review", "POST"),
        ("reports/purge", "report_purge", "POST"),
        ("reports/{request_id}", "report_detail", "GET"),
        role_route if auth is not None else legacy_route,
        ("accounts/quota", "quota", "POST"),
        ("accounts/revoke", "revoke", "POST"),
        ("versions/select", "select_version", "POST"),
    ):
        app.add_route(f"/v1/admin/{suffix}", partial(admin, action=action), methods=[method])
