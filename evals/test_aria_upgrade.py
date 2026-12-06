"""Smoke tests for the upgrade. Run from the project root:  python -m evals.test_aria_upgrade"""
import json, sqlite3, sys, tempfile, types
from datetime import datetime, timedelta
from pathlib import Path

# stub heavy audio/UI deps so the core modules import on any machine
for name in ("soundfile", "edge_tts", "edge_tts.exceptions", "gradio_client", "emoji", "webview"):
    if name not in sys.modules:
        try:
            __import__(name)
        except Exception:
            m = types.ModuleType(name); sys.modules[name] = m
            if name == "gradio_client": m.Client = object
            if name == "edge_tts": m.Communicate = object; m.exceptions = types.SimpleNamespace(NoAudioReceived=Exception)
            if name == "emoji": m.replace_emoji = lambda t, replace="": t

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db, memory, mood, state, relationship, triggers, proactive, reflection, curiosity, prompt_builder

RESULTS = []
def check(name, ok, detail=""):
    RESULTS.append(bool(ok)); print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if detail and not ok else ""))

FACTS_DDL = """CREATE TABLE facts (id INTEGER PRIMARY KEY, fact TEXT NOT NULL, category TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_referenced TIMESTAMP, importance REAL DEFAULT 0.5,
    subject TEXT DEFAULT 'user', embedding BLOB)"""

def fresh():
    db.DB_PATH = str(Path(tempfile.mkdtemp()) / "t.db"); db._ready.clear()
    con = sqlite3.connect(db.DB_PATH)
    con.execute(FACTS_DDL)
    con.execute("CREATE TABLE conversation_log (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, content TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    con.execute("CREATE TABLE mood_history (id INTEGER PRIMARY KEY AUTOINCREMENT, warmth REAL, playfulness REAL, concern REAL, energy REAL, recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    con.commit(); con.close()
    db.connect().close()

def test_migration_and_memory():
    print("migration + memory")
    fresh()
    con = db.connect()
    cols = {r[1] for r in con.execute("PRAGMA table_info(facts)")}
    mcols = {r[1] for r in con.execute("PRAGMA table_info(mood_history)")}
    pcols = {r[1] for r in con.execute("PRAGMA table_info(proactive_log)")}
    con.close()
    check("new columns added to an existing DB", {"valence", "salience"} <= cols and {"curiosity", "cause"} <= mcols and "reason" in pcols)
    f = {"fact": "User loves hiking in the hills", "category": "general", "subject": "user", "salience": 0.9, "valence": 0.8}
    memory.save_facts([f])
    memory.save_facts([{**f, "expires": "2026-12-01"}])           # duplicate: used to raise TypeError
    con = db.connect(); rows = con.execute("SELECT importance, valence, salience, valid_until FROM facts").fetchall(); con.close()
    check("duplicate fact no longer crashes; still one row", len(rows) == 1, str(len(rows)))
    check("salience drives importance, valence stored", abs(rows[0]["valence"] - 0.8) < 1e-6 and rows[0]["importance"] >= 0.8, str(dict(rows[0])))
    check("duplicate updated valid_until", rows[0]["valid_until"] is not None)
    memory.save_facts([{"fact": "User likes tea in the evening hours", "category": "general", "subject": "user"}])
    got = memory.retrieve_relevant_facts("tea tonight", mark_vague=True)
    check("retrieval works, strong match not vague", any("tea" in g and not g.startswith("[vague]") for g in got), str(got))
    memory.save_mood({"warmth": .5, "playfulness": .5, "concern": .2, "energy": .5})   # 4 keys, like memory_admin
    mood.set_cause("they were joking around with you"); memory.save_mood({"warmth": .5, "playfulness": .5, "concern": .2, "energy": .5, "curiosity": .7})
    con = db.connect(); last = con.execute("SELECT curiosity, cause FROM mood_history ORDER BY id DESC LIMIT 1").fetchone(); con.close()
    check("mood saved with curiosity + cause", last["curiosity"] == .7 and last["cause"], str(dict(last)))
    m = mood.load_mood_with_time_delay()
    check("mood loads with curiosity", "curiosity" in m)
    con = db.connect(); con.execute("INSERT INTO mood_history (warmth, playfulness, concern, energy) VALUES (.5,.5,.5,.5)"); con.commit(); con.close()
    check("old rows without curiosity load fine", mood.load_mood_with_time_delay()["curiosity"] == mood.DEFAULT_MOOD["curiosity"])

def test_mood_and_relationship():
    print("mood + relationship")
    fresh(); m0 = dict(mood.DEFAULT_MOOD)
    m1 = mood.update_mood(m0, "i'm so tired and stressed, long day")
    check("stress raises concern and records a cause", m1["concern"] > m0["concern"] and mood.current_cause() == "they sounded tired or stressed", str(mood.current_cause()))
    check("cause appears in the prompt", "tired or stressed" in mood.mood_to_prompt(m1))
    m2 = mood.update_mood(m0, "hello", voice={"stress_hint": 0.9})
    check("voice hint can raise concern", m2["concern"] > m0["concern"] and "voice" in (mood.current_cause() or ""), str(mood.current_cause()))
    mood.update_mood(m0, "shut up, you're useless")
    relationship.react(mood.last_signals())
    check("hostile message opens tension", relationship.get()["tension"] >= 0.45)
    check("tension shows up in the prompt without sulking instructions", "snapped" in relationship.to_prompt() and "never punish" in relationship.to_prompt())
    mood.update_mood(m0, "i'm sorry about that, you mean a lot to me")
    relationship.react(mood.last_signals())
    check("apology reduces tension", relationship.get()["tension"] < 0.3, str(relationship.get()))
    relationship.apply_delta({"closeness": 0.5, "trust": -0.5, "tension_resolved": True})
    r = relationship.get()
    check("deltas are clamped to +/-0.03", abs(r["closeness"] - (0.2 + 0.03)) < 0.011 and r["tension"] == 0.0, str(r))
    n = mood.nudge(m0, "found something cool", curiosity=0.3)
    check("nudge raises curiosity and sets cause", n["curiosity"] > m0["curiosity"] and mood.current_cause() == "found something cool")

def test_triggers():
    print("triggers")
    fresh()
    check("nothing to say -> no trigger", triggers.next_trigger() is None)
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    memory.save_facts([{"fact": "User has a driving exam tomorrow morning", "category": "general", "subject": "user", "expires": tomorrow}])
    t = triggers.next_trigger()
    check("expiring fact -> 'upcoming' trigger", t and t["kind"] == "upcoming", str(t))
    triggers.mark_done(t)
    check("fires only once per fact", triggers.next_trigger() is None)
    # repair: tension older than 10h
    state._set("relationship", json.dumps({"closeness": .4, "trust": .5, "tension": .5, "cause": "they snapped at you",
                                          "tension_at": (datetime.now() - timedelta(hours=12)).isoformat()}))
    t = triggers.next_trigger()
    check("old tension -> 'repair' trigger, highest priority", t and t["kind"] == "repair", str(t))
    check("repair reason says not to make it heavy", "heavy" in t["reason"])
    # per-kind learning: ignored kinds stop firing
    con = db.connect()
    for _ in range(6):
        con.execute("INSERT INTO proactive_log (kind, text, created_at) VALUES ('repair','x', datetime('now','-20 hours'))")
    con.commit(); con.close()
    check("a kind the user always ignores is suppressed", not proactive.kind_ok("repair") and triggers.next_trigger() is None)
    check("reply_rates reports per kind", proactive.reply_rates().get("repair", {}).get("rate") == 0.0)

def test_reflection_stance():
    print("reflection helpers")
    fresh()
    memory.save_facts([{"fact": "Aria thinks pineapple belongs on pizza", "category": "reflection", "subject": "aria"}])
    con = db.connect(); oid = con.execute("SELECT id FROM facts").fetchone()[0]; con.close()
    ch = reflection._stance_changes([{"id": oid, "now": "Aria now thinks pineapple pizza is overrated"}], {oid})
    memory.save_facts(ch)
    con = db.connect(); rows = [r[0] for r in con.execute("SELECT fact FROM facts WHERE subject='aria'")]; con.close()
    check("changed mind replaces the old opinion", rows == ["Aria now thinks pineapple pizza is overrated"], str(rows))
    check("second change inside a week is refused", reflection._stance_changes([{"id": 1, "now": "Aria x y z"}], {1}) == [])
    memory.save_facts([{"fact": "User and Aria joke about the sleepy cat", "category": "relationship", "subject": "user", "kind": "moment", "salience": .8}])
    got = memory.retrieve_relevant_facts("how is the cat doing")
    check("moments are retrievable like normal memories", any("sleepy cat" in g for g in got), str(got))

def test_curiosity_project():
    print("curiosity projects")
    fresh()
    curiosity._project_update({"kind": "own", "query": "deep sea vents"}, "tube worms live there")
    import random; random.seed(1)
    p = curiosity.project_active()
    if p is None:                       # 30% roll: force it
        state._set("project", json.dumps({"topic": "deep sea vents", "started": datetime.now().isoformat(), "notes": ["a"]}))
    curiosity._project_update({"kind": "project", "query": "deep sea vents"}, "they eat chemicals")
    p = curiosity.project_active()
    check("project keeps notes", p and p["topic"] == "deep sea vents" and len(p["notes"]) >= 2, str(p))
    con = db.connect(); con.execute("INSERT INTO curiosity_log (query, kind, summary) VALUES ('deep sea vents','own','x')"); con.commit(); con.close()
    check("recent_activity lists real lookups", curiosity.recent_activity() == ["deep sea vents"])

def test_prompt():
    print("prompt")
    fresh()
    import core.persona as persona
    persona.load_persona = lambda: {"name": "Aria", "core_rule": "be kind"}
    prompt_builder.load_persona = persona.load_persona
    curiosity.recent_activity = lambda *a, **k: ["deep sea vents"]
    memory.save_facts([{"fact": "User studies marine biology at night", "category": "general", "subject": "user", "salience": .2}])
    text = prompt_builder.build_prompt("tell me about marine life", [], dict(mood.DEFAULT_MOOD), ["[vague] User likes seals"])[0]["content"]
    check("relationship block present", "Your relationship with them" in text)
    check("real activity present", "deep sea vents" in text)
    check("honesty + vague handling present", "You are an AI" in text and "[vague]" in text)
    check("leaked tag is stripped from replies", "[vague]" not in prompt_builder.strip_note_leaks("[vague] yeah i think so"))

if __name__ == "__main__":
    for t in (test_migration_and_memory, test_mood_and_relationship, test_triggers, test_reflection_stance, test_curiosity_project, test_prompt):
        t()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed"); sys.exit(0 if all(RESULTS) else 1)
