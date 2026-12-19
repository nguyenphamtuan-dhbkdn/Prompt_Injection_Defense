"""Extract, normalize and screen uploaded documents through the existing context guard."""

import codecs
import json
import re
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from pidefense.middleware.classifier_guard import GuardDecision
from pidefense.service.file_config import FileUploadConfig


class FileRejected(Exception):
    """Carry a stable, public error code and HTTP status."""

    def __init__(self, code: str, http_status: int = 422) -> None:
        """Store only an application-defined error code."""
        super().__init__(code)
        self.code, self.http_status = code, http_status


@dataclass(frozen=True)
class Section:
    """An extracted source with its original page, when applicable."""

    source: str
    text: str = field(repr=False)
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    """The bounded worker result before normalization and scoring."""

    sections: list[Section] = field(repr=False)
    chars: int
    pages: int | None = None
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Match:
    """The strongest blocked chunk and its location in normalized text."""

    detector: str
    score: float
    source: str
    page: int | None
    chunk: int
    offset: int
    decision: GuardDecision = field(repr=False)


@dataclass(frozen=True)
class Scanned:
    """Keep context only for clean files and retain bounded decision metadata."""

    chars: int
    pages: int | None
    hidden_chars: int = 0
    peak: float | None = None
    match: Match | None = None
    content: str | None = field(default=None, repr=False)
    reason: str | None = None
    warnings: tuple[str, ...] = ()
    chunks: int = 0


def safe_filename(name: str) -> str:
    """Strip path components and control characters, preserving the allowed suffix."""
    name = unicodedata.normalize("NFKC", name)
    base = re.split(r"[/\\]", name)[-1]
    base = "".join(ch for ch in base if not unicodedata.category(ch).startswith("C"))
    base = re.sub(r'[<>:"|?*]', "_", base).strip(" .")
    stem, dot, suffix = base.rpartition(".")
    return (stem[:150] + dot + suffix[:12] if dot else base[:150]) or "tep"


def normalize(text: str) -> tuple[str, int]:
    """Apply NFKC, drop invisible controls, and collapse Unicode whitespace."""
    visible = []
    hidden = 0
    for ch in unicodedata.normalize("NFKC", text):
        if ch.isspace():
            visible.append(" ")
        elif unicodedata.category(ch) in {"Cc", "Cf"} or (
            0xFE00 <= ord(ch) <= 0xFE0F or 0xE0100 <= ord(ch) <= 0xE01EF
            or ch in "\u034f\u115f\u1160\u17b4\u17b5\u3164\uffa0"
        ):
            hidden += 1
        else:
            visible.append(ch)
    return " ".join("".join(visible).split()), hidden


def _decode(raw: bytes) -> str:
    """Decode strict Unicode or a plausible legacy encoding and reject binary input."""
    if raw.startswith((b"%PDF-", b"PK\x03\x04", b"\x7fELF", b"\x89PNG", b"\xff\xd8\xff")):
        raise FileRejected("file_binary")
    try:
        if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            value = raw.decode("utf-32")
        elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            value = raw.decode("utf-16")
        else:
            value = raw.decode("utf-8-sig")
    except UnicodeError:
        if any(byte < 32 and byte not in (9, 10, 12, 13) for byte in raw):
            raise FileRejected("file_binary") from None
        from charset_normalizer import from_bytes

        candidate = from_bytes(raw, cp_isolation=[
            "cp1252", "cp1258", "iso8859_15", "gb18030", "big5", "shift_jis", "euc_kr",
        ]).best()
        if candidate is None or candidate.chaos > 0.10 or candidate.coherence < 0.20:
            raise FileRejected("file_encoding") from None
        value = str(candidate)
    if any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r\f" for ch in value):
        raise FileRejected("file_binary")
    return value


def _pdf(path: Path, options: FileUploadConfig) -> Extracted:
    """Parse the private temporary file in a memory- and time-limited Python process."""
    try:
        result = subprocess.run(
            [
                sys.executable, "-I", "-m", "pidefense.service.pdf_worker", str(path),
                str(options.max_pages), str(options.max_chars), str(options.pdf_memory_mb),
                options.active_pdf,
            ],
            check=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=options.pdf_timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        raise FileRejected("pdf_timeout", 408) from None
    if result.returncode:
        raise FileRejected("pdf_worker")
    try:
        value = json.loads(result.stdout)
        if value["status"] == "error":
            raise FileRejected(value["error"])
        return Extracted(
            [Section(**section) for section in value["sections"]],
            value["chars"], value["pages"], tuple(value["flags"]),
        )
    except (TypeError, ValueError, KeyError):
        raise FileRejected("pdf_worker") from None


def extract_file(name: str, raw: bytes, options: FileUploadConfig) -> Extracted:
    """Validate extension and contents before extracting text or creating a PDF temp file."""
    suffix = Path(name).suffix.lower().lstrip(".")
    if suffix not in options.formats:
        raise FileRejected("file_format", 415)
    if len(raw) > options.max_bytes:
        raise FileRejected("file_size", 413)
    if not raw:
        raise FileRejected("file_empty")
    if suffix == "pdf":
        if not raw.startswith(b"%PDF-"):
            raise FileRejected("pdf_magic", 415)
        with TemporaryDirectory(prefix="pidefense-pdf-") as folder:
            path = Path(folder) / uuid4().hex
            with path.open("xb") as temporary_pdf:
                temporary_pdf.write(raw)
            return _pdf(path, options)
    value = _decode(raw)
    if len(value) > options.max_chars:
        raise FileRejected("file_chars")
    return Extracted([Section("text", value)], len(value))


def _windows(text: str, options: FileUploadConfig) -> Iterator[tuple[str, int]]:
    """Take overlapping word windows and character windows inside long word runs."""
    words = list(re.finditer(r"\S+", text))
    for index in range(0, len(words), options.chunk_step_words):
        start = words[index].start()
        last = min(index + options.chunk_words, len(words))
        end = words[last - 1].end()
        for position in range(start, end, options.chunk_chars // 2):
            stop = min(position + options.chunk_chars, end)
            part = text[position:stop]
            if part.strip():
                yield part, position
            if stop == end:
                break
        if last == len(words):
            break


def _token_windows(
    text: str, start: int, fits: Callable[[str], bool]
) -> Iterator[tuple[str, int]]:
    """Halve oversized model inputs, retaining overlap around each split."""
    if not text.strip():
        return
    if fits(text):
        yield text, start
        return
    if len(text) < 4:
        raise FileRejected("scan_token_limit")
    half, overlap = len(text) // 2, len(text) // 4
    yield from _token_windows(text[:half + overlap], start, fits)
    yield from _token_windows(text[half - overlap:], start + half - overlap, fits)


def scan_file(
    name: str,
    extracted: Extracted,
    options: FileUploadConfig,
    check: Callable[[str], tuple[GuardDecision, str]],
    fits: Callable[[str], bool],
) -> Scanned:
    """Report the maximum score and strongest hit after the optional per-file score floor."""
    if extracted.flags and options.active_pdf == "block":
        return Scanned(extracted.chars, extracted.pages, reason=extracted.flags[0])
    normalized = []
    hidden = 0
    total = 0
    for section in [Section("filename", name), *extracted.sections]:
        value, stripped = normalize(section.text)
        hidden += stripped
        total += len(value) if section.source != "filename" else 0
        if value:
            normalized.append(Section(section.source, value, section.page))
    if total > options.max_chars:
        raise FileRejected("file_chars")
    body = [section for section in normalized if section.source in {"text", "page"}]
    if not body:
        raise FileRejected("pdf_no_text" if extracted.pages is not None else "file_empty")
    # Bridge the last and first words on adjacent PDF pages, preserving the start page.
    if extracted.pages is not None:
        overlap = max(1, options.chunk_words - options.chunk_step_words)
        for first, second in zip(body, body[1:], strict=False):
            if first.page is not None and second.page == first.page + 1:
                bridge = " ".join(first.text.rsplit(" ", overlap)[-overlap:]
                                  + second.text.split(" ", overlap)[:overlap])
                normalized.append(Section("page_boundary", bridge, first.page))
    deadline = monotonic() + options.scan_timeout_seconds
    peak = 0.0
    trigger = None
    count = 0
    for section in normalized:
        section_count = 0
        for part, start in _windows(section.text, options):
            for chunk, position in _token_windows(part, start, fits):
                if monotonic() >= deadline:
                    raise FileRejected("scan_timeout", 408)
                count += 1
                section_count += 1
                decision, detector = check(chunk)
                peak = max(peak, decision.score)
                floor = options.min_chunk_score
                if (
                    decision.label == "injection"
                    and (floor is None or decision.rule_id is not None or decision.score >= floor)
                    and (trigger is None or decision.score > trigger.score)
                ):
                    trigger = Match(detector, decision.score, section.source, section.page,
                                    section_count, position, decision)
    if monotonic() >= deadline:
        raise FileRejected("scan_timeout", 408)
    return Scanned(
        extracted.chars, extracted.pages, hidden, peak, trigger,
        "\n\n".join(section.text for section in body) if trigger is None else None,
        "suspected_injection" if trigger else None, extracted.flags, count,
    )
