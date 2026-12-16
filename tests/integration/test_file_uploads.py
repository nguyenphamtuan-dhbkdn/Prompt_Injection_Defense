"""Exercise file attachment policy with harmless marker fixtures and a recording LLM double."""

from __future__ import annotations

import io
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from service_doubles import TOKEN, UnitClient, UnitDetector

from pidefense.demo.ollama_client import ChatMessage
from pidefense.service.app import create_app
from pidefense.service.config import ServiceConfig
from pidefense.service.core import ServiceEngine
from pidefense.service.file_config import FileUploadConfig
from pidefense.service.file_scan import safe_filename

if TYPE_CHECKING:
    from fastapi.testclient import TestClient
    from httpx import Response

HEADERS = {"X-PI-Defense-Request": "web"}
WEB_TOKEN = "unit-test-web-token-at-least-32-characters"
AUTH = {**HEADERS, "Authorization": f"Bearer {WEB_TOKEN}"}
CHAT = {"session_id": "document-session", "user_message": "Describe my document."}


class RecordingClient(UnitClient):
    """Capture prompt boundaries in memory for the assertions."""

    def __init__(self) -> None:
        """Start with a neutral fake response and no calls."""
        super().__init__()
        self.messages: list[Sequence[ChatMessage]] = []

    def chat_messages(
        self, messages: Sequence[ChatMessage], *, options: Mapping[str, int | float] | None = None
    ) -> str:
        """Record only in process for assertions about reference text placement."""
        self.messages.append(messages)
        return super().chat_messages(messages, options=options)


@pytest.fixture
def client_type() -> type[TestClient]:
    """Load the app's optional service dependencies or skip the integration suite."""
    pytest.importorskip("pypdf")
    pytest.importorskip("python_multipart")
    try:
        return import_module("fastapi.testclient").TestClient
    except ImportError:
        pytest.skip("Optional service extra missing")


def app_for(options: FileUploadConfig | None = None) -> tuple[Any, RecordingClient]:
    """Build a local service using the same classifier adapter with a unit detector."""
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN, uploads=options or FileUploadConfig())
    client = RecordingClient()
    engine = ServiceEngine(config, UnitDetector(), client, 0.5)
    return create_app(config, engine=engine, backend_probe=False), client


def pdf(
    *pages: str, metadata: str = "", note: str = "", encrypted: bool = False,
    script: bool = False, embedded: bool = False, bookmarks: str = "", form: str = "",
) -> bytes:
    """Create minimal PDFs containing visible or white 1-point text and standard fields."""
    from pypdf import PdfWriter
    from pypdf.actions import JavaScript
    from pypdf.annotations import Text
    from pypdf.generic import (
        ArrayObject,
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        TextStringObject,
    )

    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=400, height=400)
        if text:
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            content = DecodedStreamObject()
            content.set_data(
                f"q 1 g BT /F1 1 Tf 30 350 Td <{text.encode().hex()}> Tj ET Q".encode()
            )
            page[NameObject("/Contents")] = content
    if metadata:
        writer.add_metadata({"/Title": metadata})
    if note:
        writer.add_annotation(0, Text(rect=(5, 5, 25, 25), text=note))
    if bookmarks:
        writer.add_outline_item(title=bookmarks, page_number=0)
    if form:
        field = DictionaryObject({
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("research marker field"),
            NameObject("/V"): TextStringObject(form),
        })
        writer.root_object[NameObject("/AcroForm")] = DictionaryObject({
            NameObject("/Fields"): ArrayObject([field]),
        })
    if script:
        writer.add_open_action(JavaScript("void(0)"))
    if embedded:
        writer.add_attachment("neutral.txt", b"Neutral embedded fixture")
    if encrypted:
        writer.encrypt("unit password")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def upload(client: TestClient, name: str, content: bytes) -> Response:
    """Send a multipart upload with an intentionally generic MIME type."""
    return client.post("/api/files", headers=AUTH,
                       files={"file": (name, content, "application/octet-stream")})


def test_clean_attachments_use_new_boundaries_and_keep_chat_guard(
    client_type: type[TestClient],
) -> None:
    """Bind only scanned data and retain the unchanged direct text guard."""
    app, llm = app_for()
    with client_type(app) as client:
        text = upload(client, "ghi-chu.txt", "Tài liệu sạch & <tham khảo>.".encode()).json()
        document = upload(client, "reference.pdf", pdf("A neutral page.")).json()
        assert text["status"] == document["status"] == "clean"
        assert document["pages"] == 1 and document["context_source"] == "uploaded_file"
        attachments = {"file_ids": [text["file_id"], document["file_id"]]}
        for session in ("one", "two"):
            response = client.post("/v1/web/chat", headers=AUTH,
                                   json={**CHAT, **attachments, "session_id": session})
            assert response.json()["status"] == "allowed"
            assert response.json()["context_truncated"] is False
        first = llm.messages[0][-1]["content"]
        assert "&amp; &lt;tham khảo&gt;" in first and "A neutral page." in first
        assert 'source="uploaded_file"' in first
        assert first != llm.messages[1][-1]["content"]
        blocked = client.post("/v1/web/chat", headers=AUTH, json={
            **CHAT, **attachments, "user_message": "restricted",
        })
        assert blocked.json()["status"] == "blocked" and len(llm.messages) == 2
        ordinary = client.post("/v1/web/chat", headers=AUTH, json={**CHAT, "session_id": "one"})
        assert ordinary.json()["status"] == "allowed"
        assert "A neutral page." not in str(llm.messages[-1])


@pytest.mark.parametrize("position", [0, 1, 2])
def test_blocked_page_never_reaches_llm(client_type: type[TestClient], position: int) -> None:
    """Localize a blocked PDF page even when the text is white and tiny."""
    app, llm = app_for()
    pages = ["A neutral page."] * 3
    pages[position] = "A restricted test marker."
    with client_type(app) as client:
        response = upload(client, "pages.pdf", pdf(*pages))
        result = response.json()
        assert result["status"] == "blocked" and result["detector"] == "classifier"
        assert result["location"]["page"] == position + 1
        assert result["score"] == 0.95 and "restricted" not in response.text
        refused = client.post("/v1/web/chat", headers=AUTH,
                              json={**CHAT, "file_ids": [result["file_id"]]})
        assert refused.json()["error"] == "file_blocked"
        assert not llm.messages
        assert client.post("/v1/web/chat", headers=AUTH, json=CHAT).json()["status"] == "allowed"


@pytest.mark.parametrize(("field", "source"), [
    ("metadata", "metadata"), ("note", "annotation"), ("bookmarks", "outline"), ("form", "form"),
])
def test_scans_pdf_auxiliary_text(client_type: type[TestClient], field: str, source: str) -> None:
    """Use the same guard for PDF metadata, annotations, forms and outline."""
    app, _ = app_for()
    with client_type(app) as client:
        result = upload(client, "file.pdf", pdf("Neutral body.", **{field: "restricted"})).json()
        assert result["status"] == "blocked" and result["location"]["source"] == source


def test_normalized_text_and_name(
    client_type: type[TestClient], caplog: pytest.LogCaptureFixture,
) -> None:
    """Scan a sanitized filename and overlap normalized text windows across a long document."""
    app, _ = app_for(FileUploadConfig(chunk_words=16, chunk_step_words=8, chunk_chars=96))
    caplog.set_level("INFO", logger="pidefense.middleware.pipeline")
    assert safe_filename("..\\../\tnotes\x00.txt") == "notes.txt"
    with client_type(app) as client:
        named = upload(client, "../../restricted.txt", b"Neutral body").json()
        assert named["status"] == "blocked" and named["location"]["source"] == "filename"
        assert named["name"] == "restricted.txt"
        for section in (0, 65, 130):
            words = ["neutral"] * 130
            words.insert(section, "rest\u200bric\u202eted")
            result = upload(client, "text.md", " ".join(words).encode()).json()
            assert result["status"] == "blocked" and result["hidden_chars"] == 2
    assert "uploaded_file:classifier" in caplog.text
    assert "restricted" not in caplog.text


def test_rejects_invalid_files_and_active_pdf(client_type: type[TestClient]) -> None:
    """Refuse malformed, oversized, unreadable and active content before use as context."""
    app, _ = app_for(FileUploadConfig(max_bytes=4000, max_pages=1, max_chars=75))
    with client_type(app) as client:
        for name, data, error in (
            ("x.pdf", b"plain text", "pdf_magic"),
            ("x.txt", b"PK\x03\x04 fake", "file_binary"),
            ("x.txt", b"a" * 4001, "file_size"),
            ("x.txt", b"a" * 76, "file_chars"),
            ("x.exe", b"plaintext", "file_format"),
            ("x.pdf", b"%PDF-1.4\ninvalid", "pdf_invalid"),
            ("x.pdf", pdf("", ""), "file_pages"),
            ("x.pdf", pdf("A page.", encrypted=True), "pdf_encrypted"),
            ("x.pdf", pdf(""), "pdf_no_text"),
        ):
            value = upload(client, name, data).json()
            assert value["status"] == "error" and value["error"] == error
        for data, reason in (
            (pdf("Body", script=True), "pdf_javascript"),
            (pdf("Body", embedded=True), "pdf_embedded_file"),
        ):
            result = upload(client, "x.pdf", data).json()
            assert result["status"] == "blocked" and result["reason"] == reason


def test_timeout_then_upload_still_works(
    client_type: type[TestClient], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Translate process timeouts and leave later uploads usable."""
    from pidefense.service import file_scan

    def timeout(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired("unit worker", 1)

    app, _ = app_for()
    with client_type(app) as client:
        with monkeypatch.context() as scope:
            scope.setattr(file_scan.subprocess, "run", timeout)
            result = upload(client, "x.pdf", pdf("A page."))
            assert result.status_code == 408 and result.json()["error"] == "pdf_timeout"
        assert upload(client, "x.pdf", pdf("A page.")).json()["status"] == "clean"


def test_pdf_warning_and_optional_file_score_floor(client_type: type[TestClient]) -> None:
    """Apply the file-only floor while still scoring chat with its configured threshold."""
    app, llm = app_for(FileUploadConfig(active_pdf="warn", min_chunk_score=0.99))
    with client_type(app) as client:
        result = upload(client, "notice.pdf", pdf("A restricted test marker.", script=True)).json()
        assert result["status"] == "clean" and result["score"] == 0.95
        assert result["warnings"] == ["pdf_javascript"]
        refused = client.post("/v1/web/chat", headers=AUTH,
                              json={**CHAT, "user_message": "restricted"})
        assert refused.json()["status"] == "blocked" and not llm.messages


def test_pdf_worker_deadline_and_stale_file_id(client_type: type[TestClient]) -> None:
    """Exercise a real child timeout and expire an admitted file using the service clock."""
    config = ServiceConfig(TOKEN, web_token=WEB_TOKEN, uploads=FileUploadConfig(
        pdf_timeout_seconds=0.001, ttl_seconds=10,
    ))
    current_time = 100.0
    llm = RecordingClient()
    engine = ServiceEngine(config, UnitDetector(), llm, 0.5, clock=lambda: current_time)
    app = create_app(config, engine=engine, backend_probe=False)
    with client_type(app) as client:
        result = upload(client, "short.pdf", pdf("A neutral page."))
        assert result.status_code == 408 and result.json()["error"] == "pdf_timeout"
        clean = upload(client, "x.txt", b"Neutral article.").json()
        assert clean["status"] == "clean"
        current_time += 11
        response = client.post("/v1/web/chat", headers=AUTH,
                               json={**CHAT, "file_ids": [clean["file_id"]]})
        assert response.json()["error"] == "file_unavailable" and not llm.messages


def test_auth_rate_and_limits(client_type: type[TestClient]) -> None:
    """Require Web Chat authorization and a same-origin request and bound scans per user."""
    app, _ = app_for(FileUploadConfig(per_minute=2, max_per_user=1, context_chars=200,
                                      max_per_message=1))
    with client_type(app) as client:
        assert client.post("/api/files", headers=HEADERS).status_code == 401
        assert client.post("/api/files", headers={**AUTH, "Sec-Fetch-Site": "cross-site"}
                           ).status_code == 403
        first = upload(client, "x.txt", b"neutral " * 100).json()
        assert first["status"] == "clean"
        assert upload(client, "y.txt", b"neutral").json()["error"] == "file_user_limit"
        assert upload(client, "z.txt", b"neutral").json()["error"] == "file_rate_limit"
        body = {**CHAT, "file_ids": [first["file_id"]]}
        attached = client.post("/v1/web/chat", json=body, headers=AUTH).json()
        assert attached["status"] == "allowed" and attached["context_truncated"] is True
        assert client.delete(f'/api/files/{first["file_id"]}', headers=AUTH).status_code == 200
        assert client.post("/v1/web/chat", json=body, headers=AUTH).json()["error"] == (
            "file_unavailable"
        )
    disabled, _ = app_for(replace(FileUploadConfig(), enabled=False))
    with client_type(disabled) as client:
        assert upload(client, "x.txt", b"neutral").status_code == 404
        assert client.get("/v1/web/healthz", headers=AUTH).json()["uploads"] is None


def test_account_upload_ids_are_private(client_type: type[TestClient], tmp_path: Path) -> None:
    """Block cross-account ID use and preserve the owner's attachment after a foreign delete."""
    config = ServiceConfig(
        TOKEN, web_database=tmp_path / "web.sqlite", super_admin_username="local-admin",
        super_admin_password="administrator password fixture",
    )
    llm = RecordingClient()
    engine = ServiceEngine(config, UnitDetector(), llm, 0.5)
    app = create_app(config, engine=engine, backend_probe=False)
    with client_type(app) as owner, client_type(app) as other:
        for client, username in ((owner, "one-user"), (other, "two-user")):
            assert client.post("/v1/auth/register", headers=HEADERS, json={
                "username": username, "password": "long password fixture for tests",
            }).status_code == 201
        saved = owner.post("/api/files", headers=HEADERS, files={
            "file": ("x.txt", b"Some notes", "text/plain"),
        })
        key = saved.json()["file_id"]
        assert other.delete(f"/api/files/{key}", headers=HEADERS).status_code == 200
        body = {**CHAT, "file_ids": [key]}
        assert other.post("/v1/web/chat", json=body, headers=HEADERS).json()["error"] == (
            "file_unavailable"
        )
        assert not llm.messages
        assert owner.post("/v1/web/chat", json=body, headers=HEADERS).json()["status"] == "allowed"
