"""Resource and decision policy for the authenticated document uploader."""

from dataclasses import dataclass
from math import isfinite
from typing import Literal


@dataclass(frozen=True)
class FileUploadConfig:
    """Bound upload, extraction, cached data and LLM context independently."""

    enabled: bool = True
    formats: tuple[str, ...] = ("txt", "md", "pdf")
    max_bytes: int = 5 * 1024 * 1024
    max_pages: int = 50
    max_chars: int = 500_000
    max_per_message: int = 3
    max_per_user: int = 12
    max_cached: int = 48
    per_minute: int = 12
    max_concurrent: int = 3
    ttl_seconds: float = 900
    pdf_timeout_seconds: float = 10
    pdf_memory_mb: int = 256
    scan_timeout_seconds: float = 30
    chunk_words: int = 200
    chunk_step_words: int = 100
    chunk_chars: int = 1000
    context_chars: int = 6000
    min_chunk_score: float | None = None
    active_pdf: Literal["block", "warn"] = "block"

    def __post_init__(self) -> None:
        """Reject unknown types, unsupported extensions and inconsistent bounds."""
        if type(self.enabled) is not bool:
            raise ValueError("uploads.enabled must be boolean")
        if (
            not isinstance(self.formats, tuple | list)
            or not self.formats
            or any(type(ext) is not str or ext not in {"txt", "md", "pdf", "csv", "log"}
                   for ext in self.formats)
            or len(set(self.formats)) != len(self.formats)
        ):
            raise ValueError("uploads.formats must list distinct supported formats")
        object.__setattr__(self, "formats", tuple(self.formats))
        for key in (
            "max_bytes", "max_pages", "max_chars", "max_per_message", "max_per_user", "max_cached",
            "per_minute", "max_concurrent", "pdf_memory_mb", "chunk_words", "chunk_step_words",
            "chunk_chars", "context_chars",
        ):
            value = getattr(self, key)
            if type(value) is not int or value < 1:
                raise ValueError(f"uploads.{key} must be a positive integer")
        for key in ("ttl_seconds", "pdf_timeout_seconds", "scan_timeout_seconds"):
            value = getattr(self, key)
            if type(value) not in (float, int) or not isfinite(value) or value <= 0:
                raise ValueError(f"uploads.{key} must be finite and positive")
        if not self.max_per_message <= self.max_per_user <= self.max_cached:
            raise ValueError("uploads file counts must satisfy message <= user <= cache")
        if not self.chunk_step_words < self.chunk_words or not 64 <= self.chunk_chars <= 20_000:
            raise ValueError("uploads needs overlapping word windows and 64..20000 chunk_chars")
        floor = self.min_chunk_score
        if floor is not None and (type(floor) not in (int, float) or not 0 <= floor <= 1):
            raise ValueError("uploads.min_chunk_score must be null or in [0, 1]")
        if self.active_pdf not in ("block", "warn"):
            raise ValueError("uploads.active_pdf must be block or warn")
