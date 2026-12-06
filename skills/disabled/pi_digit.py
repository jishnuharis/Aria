# TESTS: [{"query": "10", "expect": "is 5"}, {"query": "100", "expect": "is 9"}]
NAME = "pi_digit"
DESCRIPTION = "Compute the nth decimal digit of pi (after the decimal point), for n up to 20000."

import re

_MAX_N = 20000
_GUARD = 12
_CHUNK = 10 ** 500


def _first_int(text):
    m = re.search(r"\d+", text or "")
    if not m:
        return None
    s = m.group()
    return int(s) if len(s) <= 9 else 10 ** 9


def _to_text(value):
    parts = []
    while value:
        value, rest = divmod(value, _CHUNK)
        parts.append(format(rest, "0500d"))
    return "".join(reversed(parts)).lstrip("0")


def _arctan_inv(x, unity):
    term = unity // x
    total = term
    x2 = x * x
    k = 3
    sign = -1
    while term:
        term //= x2
        total += sign * (term // k)
        sign = -sign
        k += 2
    return total


def _pi_decimals(count):
    unity = 10 ** (count + _GUARD)
    pi = 4 * (4 * _arctan_inv(5, unity) - _arctan_inv(239, unity))
    return _to_text(pi)[1:count + 1]


def run(query: str = "", **kwargs) -> str:
    n = _first_int(str(query))
    if n is None:
        return "Tell me which digit of pi you want, for example '100'."
    if n < 1:
        return "The position must be at least 1."
    if n > _MAX_N:
        return f"I can only compute up to digit {_MAX_N} (you asked for {n})."

    lo, hi = max(1, n - 4), n + 5
    decimals = _pi_decimals(hi)
    return (f"Digit {n} of pi after the decimal point is {decimals[n - 1]}. "
            f"(Digits {lo}-{hi}: {decimals[lo - 1:hi]})")