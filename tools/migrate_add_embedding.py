import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DB_PATH
from core import embeddings

con = sqlite3.connect(DB_PATH)
cols = [row[1] for row in con.execute("PRAGMA table_info(facts)").fetchall()]

if "embedding" not in cols:
    con.execute("ALTER TABLE facts ADD COLUMN embedding BLOB")
    con.commit()
    print("embedding column added.")

rows = con.execute("SELECT id, fact FROM facts WHERE embedding IS NULL").fetchall()
if rows:
    vecs = embeddings.embed([r[1] for r in rows])
    if vecs is None:
        print("embedding model unavailable, backfill skipped.")
    else:
        con.executemany(
            "UPDATE facts SET embedding = ? WHERE id = ?",
            [(embeddings.to_blob(v), r[0]) for v, r in zip(vecs, rows)],
        )
        con.commit()
        print(f"backfilled {len(rows)} facts.")
else:
    print("nothing to backfill.")

con.close()
