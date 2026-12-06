import re

NAME = "base_converter"
DESCRIPTION = "Converts an integer between number bases (binary, octal, decimal, hex, or base 2-36), e.g. '255 to binary and hex' or '777 octal to decimal'."

_NAMES = {"binary": 2, "bin": 2, "octal": 8, "oct": 8, "decimal": 10, "dec": 10, "hexadecimal": 16, "hex": 16}
_LABELS = {2: "binary", 8: "octal", 10: "decimal", 16: "hex"}
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
_USAGE = "Give me a whole number and what to convert it to, e.g. '255 to binary and hex'."


def _allowed(base):
    return f"0-{base - 1}" if base <= 10 else f"0-9 and a-{_DIGITS[base - 1]}"


def _to_base(n, base):
    if n == 0:
        return "0"
    sign = "-" if n < 0 else ""
    n = abs(n)
    out = []
    while n:
        out.append(_DIGITS[n % base])
        n //= base
    return sign + "".join(reversed(out))


def run(query: str = "", **kwargs) -> str:
    text = (query or "").strip().lower()
    if not text:
        return _USAGE
    words = re.findall(r"-?[0-9a-z_]+", text[:300])

    # Before "to"/"in"/"as", a base name or "base N" describes the NUMBER (its source base).
    # After "to"/"in"/"as", it is a TARGET.
    src, targets, candidates, mode = None, [], [], "num"
    i = 0
    while i < len(words):
        w = words[i]
        if w == "from":
            mode = "from"
        elif w in ("to", "into", "in", "as"):
            mode = "to"
        elif w == "base" and i + 1 < len(words) and words[i + 1].isdigit():
            b = int(words[i + 1])
            i += 1
            if mode == "to":
                targets.append(b)
            else:
                src = b
        elif w in _NAMES:
            if mode == "to":
                targets.append(_NAMES[w])
            else:
                src = _NAMES[w]
        elif mode != "to" and len(w) <= 200:
            candidates.append(w)
        i += 1

    base = src or 10
    if not 2 <= base <= 36:
        return f"Source base {base} is not supported (use 2-36)."
    value = token = first_bad = None
    for tok in candidates:
        prefix = tok.lstrip("-")[:2]
        try:
            if prefix in ("0x", "0b", "0o"):
                value, base = int(tok, 0), {"0x": 16, "0b": 2, "0o": 8}[prefix]
            else:
                value = int(tok, base)
            token = tok
            break
        except ValueError:
            if first_bad is None and any(c.isdigit() for c in tok):
                first_bad = tok
    if value is None:
        if first_bad:
            return (f"{first_bad!r} is not a valid base-{base} number "
                    f"(allowed digits: {_allowed(base)}).")
        return f"Could not find a whole number in {query[:60]!r}. " + _USAGE

    targets = [t for t in dict.fromkeys(targets) if 2 <= t <= 36] or [2, 8, 10, 16]
    parts = [f"{_LABELS.get(t, 'base ' + str(t))}: {_to_base(value, t)}" for t in targets]
    return f"{token} (base {base}) -> " + ", ".join(parts)