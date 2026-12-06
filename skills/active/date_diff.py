# SELF-TEST (automatic, not a guarantee): ran 4 checks in a subprocess, 0 fix round(s)
NAME = "date_diff"
DESCRIPTION = "Calculate the number of days between two dates provided in the query."

import re
from datetime import datetime

def _parse_dates(text: str):
    # Find dates in ISO format YYYY-MM-DD
    pattern = r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b"
    matches = re.findall(pattern, text)
    dates = []
    for y, m, d in matches:
        try:
            dates.append(datetime(int(y), int(m), int(d)).date())
        except ValueError:
            continue
    return dates

def run(query: str = "", **kwargs) -> str:
    query = query.strip()
    if not query:
        return "Please provide two dates in YYYY-MM-DD format."
    
    dates = _parse_dates(query)
    if len(dates) < 2:
        return f"Could not find two valid dates in the input. Input was: {query}"
    
    d1, d2 = dates[0], dates[1]
    diff = abs((d2 - d1).days)
    return f"Input: {query}\nDays between {d1.isoformat()} and {d2.isoformat()}: {diff}"
