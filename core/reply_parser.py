import re

_MARKER_LINE = re.compile(r"(?m)^[ \t]*-{3,}|-{3,}[ \t]*$")
_EDGE = re.compile(r"^\s*-{3,}\s*|\s*-{3,}\s*$")
_INLINE = re.compile(r"(?<=\S)[ \t]*-{3,}[ \t]*(?=\S)")


def _tidy(p: str) -> str:
    return _INLINE.sub(" - ", _EDGE.sub("", p.strip())).strip()


def split_reply(text: str, allow_split: bool = True, tool_used: bool = False, max_parts: int = 4) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if tool_used:
        return [p for p in [_EDGE.sub("", _MARKER_LINE.sub("", text)).strip()] if p]
    parts = [p for p in (_tidy(p) for p in _MARKER_LINE.split(text)) if p]
    if not allow_split:
        parts = parts[:1]
    return parts[:max_parts]
