import functools
import sqlite3
import json

from datetime import datetime, timedelta
from pathlib import Path

from config import DB_PATH
from core import db, memory, state

SORTABLE = {"importance", "created_at", "last_referenced", "id", "category"}
BACKUP_DIR = Path(DB_PATH).parent / "backups"


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
    return wrapper


def _clamp01(v) -> float:
    return max(0.0, min(1.0, float(v)))


def backup_db(keep: int = 10, prefix: str = "companion") -> str:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUP_DIR / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}.db"
    src, dst = db.connect(), sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in sorted(BACKUP_DIR.glob(f"{prefix}_*.db"))[:-keep]:
        old.unlink(missing_ok=True)
    return str(dest)


def _fact_where(subject, category, q, expiring_days=None):
    where, params = ["1=1"], []
    if expiring_days:
        now = datetime.now()
        where.append("valid_until IS NOT NULL AND valid_until >= ? AND valid_until <= ?")
        params += [now.strftime("%Y-%m-%d %H:%M:%S"), (now + timedelta(days=int(expiring_days))).strftime("%Y-%m-%d %H:%M:%S")]
    if subject:
        where.append("subject = ?")
        params.append(subject)
    if category:
        where.append("category = ?")
        params.append(category)
    if q:
        where.append("fact LIKE ?")
        params.append(f"%{q}%")
    return " AND ".join(where), params


def list_facts(subject=None, category=None, q=None, sort="importance", desc=True, limit=100, offset=0, expiring_days=None) -> dict:
    sort = sort if sort in SORTABLE else "importance"
    w, params = _fact_where(subject, category, q, expiring_days)
    con = db.connect()
    total = con.execute(f"SELECT COUNT(*) FROM facts WHERE {w}", params).fetchone()[0]
    rows = con.execute(
        f"SELECT id, fact, category, subject, importance, created_at, last_referenced, valid_until, kind, pinned, source_id FROM facts "
        f"WHERE {w} ORDER BY {sort} {'DESC' if desc else 'ASC'}, id DESC LIMIT ? OFFSET ?",
        params + [int(limit), int(offset)],
    ).fetchall()
    con.close()
    return {"total": total, "rows": [dict(r) for r in rows]}


def fact_source(fact_id, max_messages: int = 8) -> dict:
    con = db.connect()
    row = con.execute("SELECT source_id FROM facts WHERE id = ?", (int(fact_id),)).fetchone()
    if not row or not row["source_id"]:
        con.close()
        return {"ok": False, "error": "No source recorded (an older fact, or one added by hand)."}
    end = row["source_id"]
    start_row = con.execute("SELECT MAX(id) FROM conversation_log WHERE id <= ? AND role = 'user'", (end,)).fetchone()
    start = start_row[0] or end
    rows = con.execute("SELECT id, role, content, created_at FROM conversation_log "
                       "WHERE id BETWEEN ? AND ? ORDER BY id LIMIT ?", (start, end, max_messages)).fetchall()
    con.close()
    return {"ok": True, "rows": [dict(r) for r in rows]}


def explain_recall(query: str = "") -> dict:
    from core import mood
    query = (query or "").strip()
    if not query:
        con = db.connect()
        row = con.execute("SELECT content FROM conversation_log WHERE role = 'user' ORDER BY id DESC LIMIT 1").fetchone()
        con.close()
        query = row["content"] if row else ""
    return memory.explain_recall(query, mood=mood.load_mood_with_time_delay())


def facts_summary() -> dict:
    con = db.connect()
    subjects = con.execute("SELECT subject, COUNT(*) AS n, AVG(importance) AS avg_imp FROM facts GROUP BY subject ORDER BY n DESC").fetchall()
    cats = con.execute("SELECT category, COUNT(*) AS n, AVG(importance) AS avg_imp FROM facts GROUP BY category ORDER BY n DESC").fetchall()
    con.close()
    return {"subjects": [dict(r) for r in subjects], "categories": [dict(r) for r in cats]}


def _check_text(text):
    text = " ".join((text or "").split())
    subject, text = memory._derive_subject(text)
    if subject is None or len(text.split()) < 3:
        raise ValueError("A fact must start with \"User\" or \"Aria\" and be at least 3 words.")
    return subject, text


@_safe
def update_fact(fact_id, text=None, category=None, importance=None) -> dict:
    sets, params = [], []
    if text is not None:
        subject, text = _check_text(text)
        sets += ["fact = ?", "subject = ?", "embedding = NULL"]
        params += [text, subject]
    if category is not None:
        sets.append("category = ?")
        params.append(category.strip() or "general")
    if importance is not None:
        sets.append("importance = ?")
        params.append(_clamp01(importance))
    if not sets:
        return {"ok": False, "error": "Nothing to update."}
    con = db.connect()
    try:
        n = con.execute(f"UPDATE facts SET {', '.join(sets)} WHERE id = ?", params + [int(fact_id)]).rowcount
        con.commit()
        if n and text is not None:
            memory._store_embeddings(con, [(int(fact_id), text)])
    finally:
        con.close()
    return {"ok": bool(n)}


@_safe
def add_fact(text, category="general", importance=None) -> dict:
    subject, text = _check_text(text)
    category = (category or "").strip() or "general"
    if importance is None:
        importance = 0.9 if category in memory.CORE_CATEGORIES else 0.5
    con = db.connect()
    try:
        dup = memory._find_duplicate(con, subject, text)
        if dup is not None:
            return {"ok": False, "error": f"A very similar fact already exists (id {dup})."}
        cur = con.execute(
            "INSERT INTO facts (fact, category, subject, last_referenced, importance) VALUES (?, ?, ?, ?, ?)",
            (text, category, subject, datetime.now(), _clamp01(importance)),
        )
        con.commit()
        memory._store_embeddings(con, [(cur.lastrowid, text)])
        return {"ok": True, "id": cur.lastrowid}
    finally:
        con.close()


def delete_facts(ids) -> dict:
    ids = [int(i) for i in ids]
    if not ids:
        return {"ok": True, "deleted": 0}
    con = db.connect()
    n = con.execute(f"DELETE FROM facts WHERE id IN ({', '.join('?' * len(ids))})", ids).rowcount
    con.commit()
    con.close()
    return {"ok": True, "deleted": n}


@_safe
def pin_fact(fact_id, pinned=True) -> dict:
    con = db.connect()
    try:
        if pinned:
            n = con.execute("UPDATE facts SET pinned = 1, importance = 1.0, valid_until = NULL WHERE id = ?", (int(fact_id),)).rowcount
        else:
            n = con.execute("UPDATE facts SET pinned = 0 WHERE id = ?", (int(fact_id),)).rowcount
        con.commit()
    finally:
        con.close()
    return {"ok": bool(n)}


def clear_facts(subject=None, category=None, q=None) -> dict:
    backup_db()
    w, params = _fact_where(subject, category, q)
    con = db.connect()
    n = con.execute(f"DELETE FROM facts WHERE {w} AND pinned = 0", params).rowcount
    con.commit()
    con.close()
    return {"ok": True, "deleted": n}


def _embedding(blob):
    try:
        from core import embeddings
        return embeddings.from_blob(blob) if blob is not None else None
    except Exception:
        return None


def find_duplicates(cos_threshold: float = 0.9, jaccard_threshold: float = 0.6, max_groups: int = 30) -> dict:
    con = db.connect()
    rows = [dict(r) for r in con.execute("SELECT id, fact, subject, category, importance, pinned, kind, embedding FROM facts "
        "WHERE COALESCE(kind, 'fact') != 'episode'")]
    con.close()
    for r in rows:
        r["_tok"] = memory._tokens(r["fact"], skip_first=True)
        r["_vec"] = _embedding(r.pop("embedding"))
    parent = {r["id"]: r["id"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_subject = {}
    for r in rows:
        by_subject.setdefault(r["subject"], []).append(r)
    for group in by_subject.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                same = memory._jaccard(a["_tok"], b["_tok"]) >= jaccard_threshold
                if not same and a["_vec"] is not None and b["_vec"] is not None:
                    same = float(a["_vec"] @ b["_vec"]) >= cos_threshold
                if same:
                    parent[find(a["id"])] = find(b["id"])
    clusters = {}
    for r in rows:
        clusters.setdefault(find(r["id"]), []).append(r)
    groups = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda r: (-int(r["pinned"] or 0), -float(r["importance"] or 0), r["id"]))
        clean = [{k: v for k, v in m.items() if not k.startswith("_")} for m in members]
        groups.append({"keep_id": clean[0]["id"], "facts": clean})
    groups.sort(key=lambda g: -len(g["facts"]))
    return {"total_groups": len(groups), "groups": groups[:max_groups]}


@_safe
def merge_facts(keep_id, drop_ids) -> dict:
    keep_id = int(keep_id)
    drop = [int(i) for i in drop_ids if int(i) != keep_id]
    if not drop:
        return {"ok": True, "merged": 0}
    q = ", ".join("?" * len(drop))
    con = db.connect()
    try:
        keep = con.execute("SELECT id, importance, pinned, valid_until FROM facts WHERE id = ?", (keep_id,)).fetchone()
        if not keep:
            raise ValueError("The fact to keep no longer exists.")
        others = con.execute(f"SELECT importance, pinned, valid_until FROM facts WHERE id IN ({q})", drop).fetchall()
        everyone = [keep, *others]
        importance = max(float(r["importance"] or 0) for r in everyone)
        pinned = int(any(r["pinned"] for r in everyone))
        untils = [r["valid_until"] for r in everyone]
        valid_until = None if any(u is None for u in untils) else max(untils)
        con.execute("UPDATE facts SET importance = ?, pinned = ?, valid_until = ? WHERE id = ?",
                    (importance, pinned, valid_until, keep_id))
        n = con.execute(f"DELETE FROM facts WHERE id IN ({q})", drop).rowcount
        con.commit()
    finally:
        con.close()
    return {"ok": True, "merged": n}


def _reviewed() -> set:
    try:
        return {int(i) for i in json.loads(state._get("facts_reviewed", "[]"))}
    except (ValueError, TypeError):
        return set()


def review_queue(hours: int = 48) -> dict:
    seen = _reviewed()
    con = db.connect()
    rows = [dict(r) for r in con.execute(
        "SELECT id, fact, category, subject, importance, created_at, kind, source_id FROM facts "
        "WHERE created_at >= datetime('now', ?) AND pinned = 0 ORDER BY id DESC", (f"-{int(hours)} hours",)
    )]
    con.close()
    rows = [r for r in rows if r["id"] not in seen]
    return {"total": len(rows), "rows": rows}


def review_keep(ids) -> dict:
    seen = _reviewed() | {int(i) for i in ids}
    state._set("facts_reviewed", json.dumps(sorted(seen)[-500:]))
    return {"ok": True, "kept": len(ids)}


def _invalidate_summary(min_changed_id=0):
    if min_changed_id <= int(state._get("conv_summary_upto", "0")):
        state._set("conv_summary", "")
        state._set("conv_summary_upto", "0")


def list_messages(limit=50, before_id=None, q=None) -> dict:
    where, params = ["1=1"], []
    if before_id:
        where.append("id < ?")
        params.append(int(before_id))
    if q:
        where.append("content LIKE ?")
        params.append(f"%{q}%")
    w = " AND ".join(where)
    con = db.connect()
    total = con.execute(f"SELECT COUNT(*) FROM conversation_log WHERE {w}", params).fetchone()[0]
    rows = con.execute(
        f"SELECT id, role, content, created_at FROM conversation_log WHERE {w} ORDER BY id DESC LIMIT ?",
        params + [int(limit)],
    ).fetchall()
    con.close()
    return {"total": total, "rows": [dict(r) for r in reversed(rows)]}


@_safe
def update_message(msg_id, content) -> dict:
    content = (content or "").strip()
    if not content:
        raise ValueError("Message can't be empty.")
    con = db.connect()
    n = con.execute("UPDATE conversation_log SET content = ? WHERE id = ?", (content, int(msg_id))).rowcount
    con.commit()
    con.close()
    _invalidate_summary(int(msg_id))
    return {"ok": bool(n)}


def delete_messages(ids) -> dict:
    ids = [int(i) for i in ids]
    if not ids:
        return {"ok": True, "deleted": 0}
    con = db.connect()
    n = con.execute(f"DELETE FROM conversation_log WHERE id IN ({', '.join('?' * len(ids))})", ids).rowcount
    con.commit()
    con.close()
    _invalidate_summary(min(ids))
    return {"ok": True, "deleted": n}


def delete_messages_from(msg_id) -> dict:
    con = db.connect()
    n = con.execute("DELETE FROM conversation_log WHERE id >= ?", (int(msg_id),)).rowcount
    con.commit()
    con.close()
    _invalidate_summary(int(msg_id))
    return {"ok": True, "deleted": n}


def clear_messages() -> dict:
    backup_db()
    con = db.connect()
    n = con.execute("DELETE FROM conversation_log").rowcount
    con.commit()
    con.close()
    _invalidate_summary(0)
    return {"ok": True, "deleted": n}


def list_mood(limit=30) -> list:
    con = db.connect()
    rows = con.execute(
        "SELECT id, warmth, playfulness, concern, energy, curiosity, cause, recorded_at FROM mood_history "
        "ORDER BY recorded_at DESC, id DESC LIMIT ?", (int(limit),)).fetchall()
    con.close()
    return [dict(r) for r in rows]


def set_mood(warmth, playfulness, concern, energy, curiosity=0.5) -> dict:
    memory.save_mood({"warmth": _clamp01(warmth), "playfulness": _clamp01(playfulness),
                      "concern": _clamp01(concern), "energy": _clamp01(energy),
                      "curiosity": _clamp01(curiosity)})
    return {"ok": True}


def clear_mood() -> dict:
    backup_db()
    con = db.connect()
    n = con.execute("DELETE FROM mood_history").rowcount
    con.commit()
    con.close()
    return {"ok": True, "deleted": n}


def list_state() -> list:
    con = db.connect()
    state._ensure_table(con)
    rows = con.execute("SELECT key, value FROM companion_state ORDER BY key").fetchall()
    con.close()
    return [dict(r) for r in rows]


@_safe
def set_state(key, value) -> dict:
    key = (key or "").strip()
    if not key:
        raise ValueError("Key can't be empty.")
    state._set(key, value)
    return {"ok": True}


def delete_state(key) -> dict:
    con = db.connect()
    n = con.execute("DELETE FROM companion_state WHERE key = ?", (key,)).rowcount
    con.commit()
    con.close()
    return {"ok": bool(n)}


def counts() -> dict:
    con = db.connect()
    out = {
        "facts": con.execute("SELECT COUNT(*) FROM facts").fetchone()[0],
        "messages": con.execute('SELECT COUNT(*) FROM conversation_log').fetchone()[0],
        "mood_entries": con.execute("SELECT COUNT(*) FROM mood_history").fetchone()[0],
    }
    con.close()
    out["db_mb"] = round(Path(DB_PATH).stat().st_size / 1e6, 2)
    return out


def export_all() -> dict:
    con = db.connect()
    state._ensure_table(con)
    data = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "facts": [dict(r) for r in con.execute("SELECT id, fact, category, subject, importance, created_at, last_referenced FROM facts ORDER BY id")],
        "conversation": [dict(r) for r in con.execute("SELECT id, role, content, created_at FROM conversation_log ORDER BY id")],
        "mood_history": [dict(r) for r in con.execute("SELECT * FROM mood_history ORDER by id")],
        "state": {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM companion_state")},
    }
    con.close()
    return data
