"""Extract bounded PDF text in a disposable subprocess and emit one private JSON reply."""

import json
import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pidefense.service.pdf_limits import restrict_memory


class PdfRejected(Exception):
    """Carry only a fixed error code out of the PDF parser."""


def _strings(value: object) -> Iterator[str]:
    """Read text-valued fields or arrays without stringifying whole PDF objects."""
    from pypdf.generic import IndirectObject

    if isinstance(value, IndirectObject):
        value = value.get_object()
    if isinstance(value, str) and value.strip():
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _dictionaries(root: object) -> Iterator[dict[Any, Any]]:
    """Visit each reachable indirect object once, without decoding attached streams."""
    from pypdf.generic import IndirectObject

    pending = [root]
    seen = set()
    while pending:
        item = pending.pop()
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key in seen:
                continue
            seen.add(key)
            item = item.get_object()
        if isinstance(item, dict):
            yield item
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def _activity(root: object) -> list[str]:
    """Find active actions and file specifications in reachable PDF dictionaries."""
    flags: set[str] = set()
    for item in _dictionaries(root):
        if item.get("/S") == "/JavaScript" or "/JS" in item or "/JavaScript" in item:
            flags.add("pdf_javascript")
        if (
            item.get("/Subtype") == "/FileAttachment"
            or item.get("/Type") == "/EmbeddedFile"
            or any(key in item for key in ("/EF", "/EmbeddedFiles", "/AF"))
        ):
            flags.add("pdf_embedded_file")
    return sorted(flags)


def extract(path: Path, page_limit: int, char_limit: int, block_active: bool) -> dict[str, Any]:
    """Collect page text, annotations, document info, XMP, forms and outlines."""
    from pypdf import PdfReader

    result: dict[str, Any] = {"status": "ok", "sections": [], "chars": 0}

    def add(source: str, value: str, page: int | None = None) -> None:
        if not value.strip():
            return
        result["chars"] += len(value)
        if result["chars"] > char_limit:
            raise PdfRejected("file_chars")
        result["sections"].append({"source": source, "text": value, "page": page})

    with path.open("rb") as stream:
        reader = PdfReader(stream, strict=True)
        if reader.is_encrypted:
            raise PdfRejected("pdf_encrypted")
        pages = len(reader.pages)
        if pages > page_limit:
            raise PdfRejected("file_pages")
        result["pages"] = pages
        result["flags"] = _activity(reader.root_object)
        if result["flags"] and block_active:
            return result
        for number, page in enumerate(reader.pages, start=1):
            add("page", page.extract_text(), number)
            annotations: object = page["/Annots"] if "/Annots" in page else []
            if not isinstance(annotations, list):
                raise PdfRejected("pdf_invalid")
            for ref in annotations:
                annotation = ref.get_object()
                for key in ("/Contents", "/T", "/Subj", "/RC", "/TU", "/V", "/DV"):
                    for value in _strings(annotation.get(key)):
                        add("annotation", value, number)
        for raw in (reader.metadata or {}).values():
            for value in _strings(raw):
                add("metadata", value)
        xmp = reader.xmp_metadata
        if xmp is not None:
            for attribute in ("dc_title", "dc_creator", "dc_description", "dc_subject",
                              "pdf_keywords", "pdf_producer"):
                raw = getattr(xmp, attribute)
                values = list(raw.values()) if isinstance(raw, dict) else raw
                for value in _strings(values):
                    add("metadata", value)
        if "/AcroForm" in reader.root_object:
            form = reader.root_object["/AcroForm"]
            if not isinstance(form, dict):
                raise PdfRejected("pdf_invalid")
            # Follow the field tree without relying on its field names being unique.
            fields = [form["/Fields"]] if "/Fields" in form else []
            seen: set[int] = set()
            while fields:
                field = fields.pop().get_object()
                if id(field) in seen:
                    continue
                seen.add(id(field))
                if isinstance(field, list):
                    fields.extend(field)
                elif isinstance(field, dict):
                    if "/Kids" in field:
                        fields.append(field["/Kids"])
                    for key in ("/T", "/TU", "/TM", "/V", "/DV", "/Opt"):
                        for value in _strings(field.get(key)):
                            add("form", value)
        bookmarks: list[object] = list(reader.outline)
        while bookmarks:
            bookmark = bookmarks.pop()
            if isinstance(bookmark, list):
                bookmarks.extend(bookmark)
            elif isinstance(bookmark, dict):
                for value in _strings(bookmark.get("/Title")):
                    add("outline", value)
    return result


def main() -> None:
    """Start with a memory limit and silence parser diagnostics containing PDF data."""
    logging.disable(logging.CRITICAL)
    try:
        restrict_memory(int(sys.argv[4]) * 1024 * 1024)
    except (ImportError, OSError, ValueError):
        _send_to_parent({"status": "error", "error": "pdf_isolation"})
        return
    try:
        result = extract(
            Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[5] == "block",
        )
    except PdfRejected as exc:
        result = {"status": "error", "error": str(exc)}
    except MemoryError:
        result = {"status": "error", "error": "pdf_memory"}
    except Exception:
        result = {"status": "error", "error": "pdf_invalid"}
    _send_to_parent(result)


def _send_to_parent(result: dict[str, Any]) -> None:
    """Write the worker response to the parent's captured pipe without a logging sink."""
    response = json.JSONEncoder(ensure_ascii=True).encode(result)
    sys.stdout.buffer.write(response.encode("ascii"))


if __name__ == "__main__":
    main()
