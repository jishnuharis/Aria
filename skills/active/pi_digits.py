# TESTS: [{"query": "10", "expect": "3.1415926535"}, {"query": "5", "expect": "3.14159"}, {"query": "256th digit", "expect": "digit 256 of pi: 5"}, {"query": "digits 3 to 6", "expect": "digits 3 to 6 of pi: 1592"}, {"query": "the 1st digit", "expect": "digit 1 of pi: 1"}]
NAME = "pi_digits"
DESCRIPTION = "Digits of pi. In the query say a count like 50 or first 50 digits, one digit like 256th digit or digit 256, or a range like digits 100 to 110. Positions count from the first digit after the decimal point. Up to 4000 digits per call, up to position 20000."
PARAMS = {"start": "optional: with a plain count in the query, the position of the first digit to return, default 1"}

import re

_MAX_DIGITS = 4000
_MAX_POSITION = 20000
_GUARD = 12
_CHUNK = 10 ** 500
_CONTEXT = 4


def _num(text):
    return int(text) if len(text) <= 9 else 10 ** 9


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


def _parse(query, start):
    """Work out what is wanted: ('first', n, first_position), ('one', position) or ('range', a, b)."""
    q = (query or "").lower()
    if not re.search(r"\d", q):
        return None

    q = q.replace(chr(8211), "-")

    # a count from a position: "100 digits starting at 200", "20 digits from position 50"
    m = re.search(r"(\d+)\s*digits?\s*(?:starting|beginning|from)\s*(?:at|from|with)?\s*(?:position|digit|place)?\s*(\d+)", q)
    if m:
        return ("first", _num(m.group(1)), max(1, _num(m.group(2))))

    # a range: "digits 100 to 110", "100-110", "between 100 and 110"
    m = re.search(r"(\d+)\s*(?:to|-|through|thru|until|and)\s*(\d+)", q)
    if m:
        a, b = sorted((_num(m.group(1)), _num(m.group(2))))
        if a >= 1:
            return ("range", a, b)

    # one digit: "256th digit", "digit 256", "digit number 256", "position 256", "#256"
    asks_count = re.search(r"\bfirst\b|\d+\s*digits\b|\bhow many\b", q)
    m = re.search(r"(\d+)\s*(?:st|nd|rd|th)\b", q) or re.search(r"(?:digit|position|place|number|no\.?|#)\s*(?:number\s*|no\.?\s*)?(\d+)", q)
    if m and not asks_count:
        return ("one", _num(m.group(1)))

    # otherwise a plain count, optionally with a start position
    n = _num(re.search(r"\d+", q).group())
    first = 1
    if start not in (None, ""):
        sm = re.search(r"\d+", str(start))
        if sm and _num(sm.group()) >= 1:
            first = _num(sm.group())
    return ("first", n, first)


def run(query: str = "", start=None, **kwargs) -> str:
    want = _parse(str(query), start)
    if want is None:
        return "Tell me what you want, for example '50 digits', 'digit 256', or 'digits 100 to 110'."

    if want[0] == "one":
        pos = want[1]
        if pos < 1:
            return "Positions start at 1 (the first digit after the decimal point)."
        if pos > _MAX_POSITION:
            return f"I can only compute up to digit {_MAX_POSITION} (you asked for {pos})."
        lo = max(1, pos - _CONTEXT)
        hi = min(_MAX_POSITION, pos + _CONTEXT)
        text = _pi_decimals(hi)
        return (f"Decimal digit {pos} of pi: {text[pos - 1]} "
                f"(position 1 is the first digit after '3.'; digits {lo} to {hi} read {text[lo - 1:hi]})")

    if want[0] == "range":
        first, last = want[1], want[2]
        if last - first + 1 > _MAX_DIGITS:
            return f"I can return at most {_MAX_DIGITS} digits per call (you asked for {last - first + 1})."
    else:
        n, first = want[1], want[2]
        if n < 1:
            return "The number of digits must be at least 1."
        if n > _MAX_DIGITS:
            return f"I can return at most {_MAX_DIGITS} digits per call (you asked for {n})."
        last = first + n - 1
    if last > _MAX_POSITION:
        return f"I can only compute up to digit {_MAX_POSITION} (you asked for up to {last})."

    digits = _pi_decimals(last)[first - 1:]
    if want[0] == "first" and first == 1:
        return f"First {last} decimal digits of pi: 3.{digits}"
    return f"Decimal digits {first} to {last} of pi: {digits}"