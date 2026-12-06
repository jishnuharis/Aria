import sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH

con = sqlite3.connect(DB_PATH)
con.execute("""CREATE TABLE IF NOT EXISTS skill_proposals (
    id INTEGER PRIMARY KEY,
    name TEXT, description TEXT, need TEXT, code_path TEXT,
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)""")
con.commit()
con.close()
print("done.")