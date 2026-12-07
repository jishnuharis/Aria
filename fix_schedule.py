import sqlite3, json
con = sqlite3.connect("data/companion.db")
for id_, kind, u, reply, data in con.execute(
        "SELECT id, kind, substr(user_text,1,60), substr(reply,1,90), data FROM turn_traces ORDER BY id DESC LIMIT 6"):
    print(id_, kind, "|", u, "|", reply)
    try:
        d = json.loads(data or "{}")
        for k in ("facts", "recalled", "memory", "callback", "told"):
            if k in d: print("   ", k, "=", str(d[k])[:300])
        print("    keys:", list(d.keys()))
    except Exception as e:
        print("    (no data)", e)
con.close()