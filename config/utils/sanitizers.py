"""Shared output and URL sanitizers used across apps."""

from urllib.parse import urlsplit

_FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@")
_LEADING_CONTROL_CHARS = ("\t", "\r", "\n")


def sanitize_spreadsheet_cell(value):
    """Neutralize spreadsheet formula injection including leading whitespace/newlines."""
    if not isinstance(value, str) or not value:
        return value
    if value.startswith(_LEADING_CONTROL_CHARS) or value.lstrip().startswith(
        _FORMULA_TRIGGER_CHARS
    ):
        return f"'{value}"
    return value


def normalize_facebook_url(raw: str | None) -> str:
    """Return a safe https://facebook.com/ or http(s) URL, or '' for unsafe values."""
    if not isinstance(raw, str):
        return ""
    value = raw.strip()
    if not value or any(ord(ch) < 32 for ch in value) or value.startswith("//"):
        return ""

    parsed = urlsplit(value)
    if parsed.scheme:
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            return value
        return ""

    if ":" in value:
        return ""

    username = value.lstrip("@/")
    return f"https://facebook.com/{username}" if username else ""
