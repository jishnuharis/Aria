import sqlite3
import threading

from config import DB_PATH

_schema_lock = threading.Lock()
_ready = set()

_TABLES = [
    """CREATE TABLE IF NOT EXISTS facts (
        id INTEGER PRIMARY KEY, fact TEXT NOT NULL, category TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_referenced TIMESTAMP,
        importance REAL DEFAULT 0.5, subject TEXT DEFAULT 'user', embedding BLOB,
        valid_until TIMESTAMP, kind TEXT DEFAULT 'fact', pinned INTEGER DEFAULT 0,
        source_id INTEGER, valence REAL, salience REAL)""",
    """CREATE TABLE IF NOT EXISTS conversation_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, content TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        trace_id INTEGER, source TEXT DEFAULT 'app')""",
    """CREATE TABLE IF NOT EXISTS mood_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, warmth REAL, playfulness REAL, concern REAL, energy REAL,
        recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, curiosity REAL, cause TEXT)""",
    """CREATE TABLE IF NOT EXISTS skill_proposals (
        id INTEGER PRIMARY KEY, name TEXT, description TEXT, need TEXT, code_path TEXT,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS proactive_log (
        id INTEGER PRIMARY KEY,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        kind TEXT, text TEXT, replied_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS reply_feedback (
        id INTEGER PRIMARY KEY,
        trace_id INTEGER UNIQUE,
        user_text TEXT, reply TEXT, note TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_at TIMESTAMP NOT NULL,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, fired_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, status TEXT DEFAULT 'open',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, done_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS journal (
        id INTEGER PRIMARY KEY, day TEXT UNIQUE, text TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS curiosity_log (
        id INTEGER PRIMARY KEY, query TEXT, kind TEXT, summary TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS skill_stats (
        name TEXT PRIMARY KEY, runs INTEGER DEFAULT 0, failures INTEGER DEFAULT 0,
        consecutive_failures INTEGER DEFAULT 0, last_error TEXT, last_run_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        goal TEXT NOT NULL,
        status TEXT DEFAULT 'queued',
        run_at TIMESTAMP, repeat_daily_at TEXT,
        started_at TIMESTAMP, finished_at TIMESTAMP,
        result TEXT, error TEXT, fail_count INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS approvals (
        id INTEGER PRIMARY KEY,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        tool TEXT NOT NULL, args TEXT, summary TEXT,
        status TEXT DEFAULT 'pending',
        decided_at TIMESTAMP, result TEXT, job_id INTEGER)""",
    """CREATE TABLE IF NOT EXISTS action_log (
        id INTEGER PRIMARY KEY,
        at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        tool TEXT, args TEXT, result TEXT, tier TEXT, ok INTEGER, job_id INTEGER)""",
    """CREATE TABLE IF NOT EXISTS wake_events (
        id INTEGER PRIMARY KEY, at TIMESTAMP NOT NULL, via TEXT)""",
    """CREATE TABLE IF NOT EXISTS file_plans (
        id INTEGER PRIMARY KEY, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        folder TEXT NOT NULL, status TEXT DEFAULT 'planned', applied_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS file_moves (
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL,
        status TEXT DEFAULT 'planned')""",
    """CREATE TABLE IF NOT EXISTS mail_seen (
        id TEXT PRIMARY KEY, seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        sender TEXT, subject TEXT, snippet TEXT,
        important INTEGER DEFAULT 0, notified INTEGER DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS goals (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_on TEXT, status TEXT DEFAULT 'active', progress TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_checkin_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS surfaced (
        id INTEGER PRIMARY KEY, fact_id INTEGER NOT NULL, trace_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, engaged INTEGER, applied INTEGER DEFAULT 0)""",
]

_FACT_COLUMNS = {"valid_until": "TIMESTAMP", "kind": "TEXT DEFAULT 'fact'", "pinned": "INTEGER DEFAULT 0",
                 "source_id": "INTEGER", "valence": "REAL", "salience": "REAL"}

_LOG_COLUMNS = {"trace_id": "INTEGER", "source": "TEXT DEFAULT 'app'"}
_MOOD_COULUMNS = {"curiosity": "REAL", "cause": "TEXT"}
_PROACTIVE_COLUMNS = {"reason": "TEXT"}
_JOB_COLUMNS = {"kind": "TEXT"}


def _add_missing(con, table, wanted) -> bool:
    cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, decl in wanted.items():
        if cols and name not in cols:
            try:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass
    return bool(cols)


def _ensure_schema(con) -> bool:
    for ddl in _TABLES:
        con.execute(ddl)
    has_facts = _add_missing(con, "facts", _FACT_COLUMNS)
    _add_missing(con, "conversation_log", _LOG_COLUMNS)
    _add_missing(con, "mood_history", _MOOD_COULUMNS)
    _add_missing(con, "proactive_log", _PROACTIVE_COLUMNS)
    _add_missing(con, "jobs", _JOB_COLUMNS)
    con.commit()
    return has_facts


def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=15000")
    if DB_PATH not in _ready:
        with _schema_lock:
            if DB_PATH not in _ready and _ensure_schema(con):
                _ready.add(DB_PATH)
    return con
