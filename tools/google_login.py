import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import gcal

if __name__ == "__main__":
    gcal.login(sys.argv[1].lower() if len(sys.argv) > 1 else "aria")
