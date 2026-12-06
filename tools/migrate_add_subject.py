import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from config import DB_PATH

sys.path.insert(0, ".")

con = sqlite3.connect(DB_PATH)

existing_cols = [row[1] for row in con.execute("PRAGMA table_info(facts)").fetchall()]

if "subject" in existing_cols:
    print("subject column already exists, nothing to do.")
else:
    con.execute("ALTER TABLE facts ADD COLUMN subject TEXT DEFAULT 'user'")
    con.commit()
    print("subject column added.")

con.close()
