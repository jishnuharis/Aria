import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db, reply_parser

shutil.copy(db.DB_PATH, db.DB_PATH + ".bak")
con = db.connect()
changed = 0
for row in con.execute("SELECT id, content FROM conversation_log WHERE role = 'assistant'").fetchall():
    cleaned = " ".join(reply_parser.split_reply(row["content"], allow_split=True, max_parts=8))
    if cleaned and cleaned != row["content"].strip():
        con.execute("UPDATE conversation_log SET content = ? WHERE id = ?", (cleaned, row["id"]))
        changed += 1
con.commit()
con.close()
print(f"cleaned {changed} message(s); backup at {db.DB_PATH}.bak")