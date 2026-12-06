import sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH

con = sqlite3.connect(DB_PATH)
con.execute("""CREATE TABLE IF NOT EXISTS conversation_log (
id INTEGER PRIMARY KEY,
role TEXT, content TEXT,
created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)""")

con.commit()
con.close()
print("conversation_log table ready...")
