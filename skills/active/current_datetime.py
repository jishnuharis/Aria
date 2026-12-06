from datetime import datetime

NAME = "current_datetime"
DESCRIPTION = "Returns the current local date, weekday and time."

def run(query: str = "", **kwargs) -> str:
    return datetime.now().strftime("%A, %d %B %Y, %I:%M %p")