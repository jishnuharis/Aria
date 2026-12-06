import tempfile
from datetime import date, timedelta
from pathlib import Path

from core import db, embeddings, engagement, goals, memory, toolbox, triggers

embeddings.ENABLED = False


def fresh():
    db.DB_PATH = str(Path(tempfile.mkdtemp()) / "t.db")
    db._ready.clear()
    db.connect().close()


def sql(query, args=()):
    con = db.connect()
    rows = con.execute(query, args).fetchall()
    con.commit()
    con.close()
    return rows


def test_goals():
    fresh()
    soon = (date.today() + timedelta(days=2)).isoformat()
    assert "saved" in goals.add_goal("finish the report", soon)
    assert "already" in goals.add_goal("Finish the report")
    assert "Refused" in goals.add_goal("old thing", "2020-01-01")
    t = triggers._goal()
    assert t["kind"] == "goal" and "finish the report" in t["reason"]
    triggers.mark_done(t)
    assert triggers._goal() is None
    goals.update_goal(1, status="done")
    assert not goals.active()
    assert "add_goal" in {s["function"]["name"] for s in toolbox.get_schemas(text="i want to finish it")}


def test_recall_is_read_only_and_matches():
    fresh()
    memory.save_facts([{"fact": "User loves hiking in the hills", "category": "general", "subject": "user"},
                       {"fact": "User is learning the guitar", "category": "general", "subject": "user"}])
    before = sql("SELECT importance FROM facts ORDER BY id")
    res = memory.explain_recall("how is the guitar going")
    assert [tuple(r) for r in before] == [tuple(r) for r in sql("SELECT importance FROM facts ORDER BY id")]
    shown = [n["fact"] for n in res["nodes"] if n["picked"]]
    assert shown == memory.retrieve_relevant_facts("how is the guitar going")


def test_engagement():
    fresh()
    memory.save_facts([{"fact": "Aria thinks rainy evenings suit slow music", "category": "reflection", "subject": "aria"}])
    start = sql("SELECT importance FROM facts")[0][0]
    engagement.note_surfaced("honestly rainy evenings suit slow music")
    engagement.score_reply("haha true")
    assert engagement.stats()[0]["hits"] == 1
    assert engagement.apply_to_memory() == 1 and engagement.apply_to_memory() == 0
    assert sql("SELECT importance FROM facts")[0][0] > start
    sql("DELETE FROM surfaced")
    for _ in range(2):
        engagement.note_surfaced("rainy evenings suit slow music")
        engagement.score_reply("ok")
    assert "passed over" in engagement.to_reflection_block()


if __name__ == "__main__":
    for test in (test_goals, test_recall_is_read_only_and_matches, test_engagement):
        test()
        print("PASS", test.__name__)
