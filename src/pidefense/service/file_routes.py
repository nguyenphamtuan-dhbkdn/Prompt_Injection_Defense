"""Bound authenticated multipart reads before handing documents to the scan worker."""

import asyncio
import re
import sqlite3
from collections.abc import AsyncIterator
from functools import partial
from importlib import import_module
from secrets import token_hex
from time import perf_counter

from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.file_scan import Extracted, FileRejected, Scanned
from pidefense.service.file_store import FILE_ID
from pidefense.service.telemetry import note_error, observe_result, request_key
from pidefense.service.web_auth import WebAuth, browser_write
from pidefense.service.web_routes import Incoming, Reply, RuntimeApp, web_principal
from pidefense.service.web_store import BlockEvidence, WebStore

SHARED_OWNER = "shared-web-token"


async def _multipart(
    request: Incoming, byte_limit: int, timeout: float, disconnect: type[Exception]
) -> tuple[str, bytes]:
    """Bound the full ASGI body and parse exactly one named file with Starlette."""
    content_type = request.headers.get("content-type", "")
    if content_type.partition(";")[0].strip().lower() != "multipart/form-data":
        raise FileRejected("file_multipart", 415)
    body_limit = byte_limit + 16_384
    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not re.fullmatch(r"[0-9]{1,18}", content_length):
            raise FileRejected("file_multipart", 400)
        if int(content_length) > body_limit:
            raise FileRejected("file_size", 413)
    body = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.stream():
                if len(body) + len(chunk) > body_limit:
                    raise FileRejected("file_size", 413)
                body.extend(chunk)
    except TimeoutError:
        raise FileRejected("body_timeout", 408) from None
    except disconnect:
        raise FileRejected("client_disconnected", 400) from None

    formparsers = import_module("starlette.formparsers")
    structures = import_module("starlette.datastructures")
    try:
        _, params = formparsers.parse_options_header(content_type)
        boundary = params.get(b"boundary", b"")
        if not 1 <= len(boundary) <= 70 or not body.endswith(
            (b"--" + boundary + b"--\r\n", b"--" + boundary + b"--")
        ):
            raise FileRejected("file_multipart", 400)

        async def pieces() -> AsyncIterator[bytes]:
            for offset in range(0, len(body), 65536):
                yield bytes(body[offset:offset + 65536])

        parser = formparsers.MultiPartParser(
            structures.Headers(headers={"Content-Type": content_type}),
            pieces(), max_files=1, max_fields=0,
        )
        parser.spool_max_size = body_limit
        form = await parser.parse()
        try:
            upload = form.get("file")
            if not isinstance(upload, structures.UploadFile) or not upload.filename:
                raise FileRejected("file_multipart", 400)
            if upload.size is None or upload.size > byte_limit:
                raise FileRejected("file_size", 413)
            return str(upload.filename), bytes(await upload.read(byte_limit + 1))
        finally:
            await form.close()
    except FileRejected:
        raise
    except (ValueError, formparsers.MultiPartException):
        raise FileRejected("file_multipart", 400) from None


def mount_files(
    app: RuntimeApp, config: ServiceConfig, engine: ServiceEngine, store: WebStore | None,
    auth: WebAuth | None, reply: Reply, disconnect: type[Exception],
    running_version: str | None,
) -> None:
    """Expose scoped upload/delete routes with independent quotas and concurrency limits."""
    options = config.uploads
    if not options.enabled:
        return
    slots = asyncio.Semaphore(options.max_concurrent)

    async def owner_for(request: Incoming) -> str:
        if not browser_write(request.headers):
            raise FileRejected("invalid_origin", 403)
        if store is not None:
            principal = await web_principal(request, config, store, auth)
            if principal is not None:
                return principal.id
        elif engine.authorize(request.headers.get("authorization", ""), "web"):
            return SHARED_OWNER
        raise FileRejected("unauthorized", 401)

    async def upload(request: Incoming) -> RuntimeApp:
        release = False
        started = perf_counter()
        evidence: list[BlockEvidence] = []

        def capture(extracted: Extracted, scanned: Scanned) -> None:
            match = scanned.match
            details = engine.block_details("pdf_policy", match.decision if match else None,
                                           "uploaded_file", extracted.chars)
            details["version"] = running_version
            if (match is not None and match.decision.rule_id is None
                    and options.min_chunk_score is not None):
                details["threshold"] = max(details["threshold"] or 0, options.min_chunk_score)
            text = "\n\n".join(section.text for section in extracted.sections)
            evidence.append(BlockEvidence(text, details))

        try:
            owner = await owner_for(request)
            if engine.admit_upload(owner) != 200:
                raise FileRejected("file_rate_limit", 429)
            if slots.locked():
                raise FileRejected("file_busy", 503)
            await slots.acquire()
            release = True
            name, data = await _multipart(request, options.max_bytes, config.timeout_seconds,
                                          disconnect)
            # Repeat authentication after the asynchronous body read.
            if await owner_for(request) != owner:
                raise FileRejected("unauthorized", 401)
            task = asyncio.create_task(asyncio.to_thread(
                engine.files.process, owner, name, data,
                partial(engine.screen_context, context_source="uploaded_file"),
                engine.fits_context_chunk, capture if config.managed_web and store is not None
                else None,
            ))
            task.add_done_callback(lambda _: slots.release())
            release = False
            value, status = await asyncio.shield(task)
            observe_result(value, source="uploaded_file")
            if store is not None and value["status"] == "blocked":
                key = request_key() or token_hex(16)
                value.update(request_id=key, reportable=False)
                try:
                    value["reportable"] = await asyncio.to_thread(
                        store.record, key, owner, "blocked", status, "file",
                        (perf_counter() - started) * 1000, evidence[0] if evidence else None,
                    )
                except sqlite3.Error as exc:
                    note_error("operations_unavailable", exc)
            return reply(value, status)
        except FileRejected as exc:
            return reply({"status": "error", "error": exc.code}, exc.http_status)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return reply({"status": "error", "error": "operations_unavailable"}, 503)
        finally:
            if release:
                slots.release()

    async def remove(request: Incoming) -> RuntimeApp:
        try:
            owner = await owner_for(request)
            key = getattr(request, "path_params", {}).get("file_id", "")
            if FILE_ID.fullmatch(key) is None:
                raise FileRejected("invalid_schema", 400)
            engine.files.remove(owner, key)
            return reply({"status": "deleted"}, 200)
        except FileRejected as exc:
            return reply({"status": "error", "error": exc.code}, exc.http_status)
        except sqlite3.Error as exc:
            note_error("operations_unavailable", exc)
            return reply({"status": "error", "error": "operations_unavailable"}, 503)

    app.add_route("/api/files", upload, methods=["POST"])
    app.add_route("/api/files/{file_id}", remove, methods=["DELETE"])
