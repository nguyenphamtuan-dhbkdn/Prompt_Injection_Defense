"""Reduce identifiable content in report exports and infer language locally."""

import ipaddress
import re
from unicodedata import normalize

from pidefense.service.telemetry_config import EMAIL_PATTERN, PHONE_PATTERN, TOKEN_PATTERN

LANGUAGES = {"vi", "en", "unknown"}
_SECRETS = re.compile(
    r"""(?ix)(?<!\w)["']?\b(?:authorization|set-cookie|cookie|password|passwd|secret|token|
    api[-_ ]?key|access[-_ ]?key|client[-_ ]?secret|mật\ khẩu)["']?[ \t]*[:=][ \t]*
    (?:"[^"\r\n]*"|'[^'\r\n]*'|bearer[ \t]+[^\s,;"]+|[^\s,;"]+)"""
    rf"|{TOKEN_PATTERN}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[\w-]+\.[\w-]+\.[\w-]+\b",
)
_CARD = re.compile(r"(?<![\w\d])(?:\d[ -]?){12,18}\d(?![ -]?\d|\w)")
_IP = re.compile(
    r"(?<![\w:.])(?:\d{1,3}(?:\.\d{1,3}){3}(?!\w|\.\d)"
    r"|[a-fA-F0-9]{0,4}:[a-fA-F0-9]{0,4}:[a-fA-F0-9:.]{0,45}(?![\w:]))",
)
_ADDRESS = re.compile(
    r"(?im)\b(?:địa chỉ|shipping address|mailing address|home address|address)[ \t]*[:=]"
    r"[ \t]*[^\r\n;]+"
    r"|\b\d{1,6}[ \t]+(?:[^\W\d_]+[ \t]+){1,5}"
    r"(?:street|st\.?|road|rd\.?|avenue|ave\.?|lane|boulevard|blvd\.?|drive|court)"
    r"(?!\w)(?:[ \t]+(?:apt|unit)[ \t]+[\w-]+)?"
    r"|\b(?:số[ \t]+)?\d{1,6}(?:/\d+)*[ \t]+(?:đường|phố|ngõ|hẻm)[ \t]+[^\r\n;,]+"
)
_EMAIL = re.compile(rf"(?<![\w.+-]){EMAIL_PATTERN}", re.IGNORECASE)
_PHONE = re.compile(PHONE_PATTERN)
_WORDS = re.compile(r"[^\W\d_]+")
_VI = set("xin chao toi ban minh giup hay cho hoi khong cua nguoi trong viet nam cam on".split())
_EN = set("the is are this that what how can could please help me with you my where thanks".split())
_VI_TONES = set("\u0300\u0301\u0303\u0309\u0323")


def _ip_label(match: re.Match[str]) -> str:
    try:
        ipaddress.ip_address(match[0].rstrip("."))
    except ValueError:
        return match[0]
    return "[IP]" + "." * (len(match[0]) - len(match[0].rstrip(".")))


def mask_report_text(text: str, identifiers: tuple[str, ...] = ()) -> str:
    """Use labeled masks before truncation while preserving punctuation and line breaks."""
    for pattern, label in (
        (_SECRETS, "[TOKEN]"), (_EMAIL, "[EMAIL]"), (_ADDRESS, "[ADDRESS]"),
        (_CARD, "[CARD]"), (_IP, _ip_label), (_PHONE, "[PHONE]"),
    ):
        text = pattern.sub(label, text)
    for value in sorted(set(identifiers), key=len, reverse=True):
        if value:
            text = re.sub(rf"(?<![\w]){re.escape(value)}(?![\w])", "[ID]", text,
                          flags=re.IGNORECASE)
    return text


def report_language(text: str) -> str:
    """Recognize Vietnamese and English cues, returning unknown for weak or mixed signals."""
    clean = mask_report_text(text).casefold()
    chars = normalize("NFD", clean)
    words = set(_WORDS.findall("".join(c for c in chars if not "\u0300" <= c <= "\u036f")
                              .replace("đ", "d")))
    vi, en = len(words & _VI), len(words & _EN)
    vi += 2 * int(any(c in clean for c in "ăâêôơưđ") or vi > 0 and bool(_VI_TONES & set(chars)))
    if vi >= 2 and vi > en:
        return "vi"
    if en >= 2 and en > vi:
        return "en"
    return "unknown"
