import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from config import DB_PATH


def get_con():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def print_table(rows, columns, widths):
    header = " | ".join(c.ljust(w) for c, w in zip(columns, widths))
    print(header)
    print("-" * len(header))
    for row in rows:
        print(" | ".join(str(row[c])[:w].ljust(w) for c, w in zip(columns, widths)))
    print()


def show_facts(sort_by="importance", category=None, subject=None, limit=50):
    con = get_con()
    query = "SELECT id, fact, category, subject, importance, last_referenced FROM facts WHERE 1=1"
    params = []
    if category:
        query += " AND category = ?"
        params.append(category)
    if subject:
        query += " AND subject = ?"
        params.append(subject)
    query += f" ORDER BY {sort_by} DESC LIMIT ?"
    params.append(limit)

    rows = con.execute(query, params).fetchall()
    con.close()

    if not rows:
        print("No facts stored yet.\n")
        return

    label = f"FACTS ({len(rows)}, sorted by {sort_by}"
    if subject:
        label += f", subject={subject}"
    if category:
        label += f", category={category}"
    label += ")"

    print(f"=== {label} ===\n")
    print_table(
        rows,
        ["id", "subject", "fact", "category", "importance", "last_referenced"],
        [4, 8, 48, 12, 10, 20],
    )


def show_mood_history(limit=20):
    con = get_con()
    rows = con.execute(
        "SELECT id, warmth, playfulness, concern, energy, recorded_at "
        "FROM mood_history ORDER BY recorded_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    con.close()

    if not rows:
        print("No mood history yet.\n")
        return

    print(f"=== MOOD HISTORY (last {len(rows)}) ===\n")
    print_table(
        rows,
        ["id", "warmth", "playfulness", "concern", "energy", "recorded_at"],
        [4, 8, 12, 8, 8, 20],
    )

    latest = rows[0]
    print(f"Current mood → warmth {latest['warmth']:.2f}, playfulness {latest['playfulness']:.2f}, "
          f"concern {latest['concern']:.2f}, energy {latest['energy']:.2f}\n")


def show_subject_breakdown():
    con = get_con()
    rows = con.execute(
        "SELECT subject, COUNT(*) as n, AVG(importance) as avg_imp FROM facts GROUP BY subject ORDER BY n DESC"
    ).fetchall()
    con.close()
    if not rows:
        return
    print("=== SUBJECT BREAKDOWN ===\n")
    for r in rows:
        subj = r["subject"] or "(none — pre-migration row)"
        print(f"  {subj:10} {r['n']:4} facts   avg importance {r['avg_imp']:.2f}")
    print()


def show_categories(subject=None):
    con = get_con()
    query = "SELECT category, COUNT(*) as n, AVG(importance) as avg_imp FROM facts"
    params = []
    if subject:
        query += " WHERE subject = ?"
        params.append(subject)
    query += " GROUP BY category ORDER BY n DESC"

    rows = con.execute(query, params).fetchall()
    con.close()
    if not rows:
        return
    print("=== FACT CATEGORIES ===\n")
    for r in rows:
        print(f"  {r['category']:15} {r['n']:3} facts   avg importance {r['avg_imp']:.2f}")
    print()


def show_conversation(limit=30):
    con = get_con()
    rows = con.execute(
        "SELECT id, role, content, created_at FROM conversation_log ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    con.close()
    if not rows:
        print("No conversation history yet.\n")
        return

    print(f"=== CONVERSATION (last {len(rows)}, oldest first) ===\n")
    for r in reversed(rows):
        print(f"[{r['created_at']}] {r['role']:>9}: {r['content']}")
    print()


def show_state():
    con = get_con()
    rows = con.execute("SELECT key, value FROM companion_state").fetchall()
    con.close()
    if not rows:
        print("No companion_state entries yet.\n")
        return

    print("=== COMPANION STATE ===\n")
    for r in rows:
        print(f"  {r['key']:20} {r['value']}")
    print()


def search_all(keyword: str, limit=30):
    con = get_con()
    kw = f"%{keyword}%"

    facts = con.execute(
        "SELECT id, subject, fact, category, importance FROM facts WHERE fact LIKE ? LIMIT ?",
        (kw, limit),
    ).fetchall()
    convo = con.execute(
        "SELECT id, role, content, created_at FROM conversation_log WHERE content LIKE ? "
        "ORDER BY id DESC LIMIT ?",
        (kw, limit),
    ).fetchall()
    con.close()

    print(f"=== SEARCH RESULTS for '{keyword}' ===\n")
    if facts:
        print(f"-- {len(facts)} matching fact(s) --")
        print_table(facts, ["id", "subject", "fact", "category", "importance"], [4, 8, 48, 12, 10])
    else:
        print("No matching facts.\n")

    if convo:
        print(f"-- {len(convo)} matching message(s) --")
        for r in reversed(convo):
            print(f"[{r['created_at']}] {r['role']:>9}: {r['content']}")
        print()
    else:
        print("No matching messages.\n")


def clear_facts(category=None, subject=None):
    con = get_con()
    query = "SELECT COUNT(*) FROM facts WHERE 1=1"
    del_query = "DELETE FROM facts WHERE 1=1"
    params = []
    if category:
        query += " AND category = ?"
        del_query += " AND category = ?"
        params.append(category)
    if subject:
        query += " AND subject = ?"
        del_query += " AND subject = ?"
        params.append(subject)

    n = con.execute(query, params).fetchone()[0]
    con.execute(del_query, params)
    con.commit()
    con.close()
    return n


def delete_fact(fact_id: int) -> int:
    con = get_con()
    n = con.execute("DELETE FROM facts WHERE id = ?", (fact_id,)).rowcount
    con.commit()
    con.close()
    return n


def clear_mood_history():
    con = get_con()
    n = con.execute("SELECT COUNT(*) FROM mood_history").fetchone()[0]
    con.execute("DELETE FROM mood_history")
    con.commit()
    con.close()
    return n


def clear_conversation_history():
    con = get_con()
    n = con.execute("SELECT COUNT(*) FROM conversation_log").fetchone()[0]
    con.execute("DELETE FROM conversation_log")
    con.commit()
    con.close()
    return n


def confirm(prompt: str) -> bool:
    resp = input(f"{prompt} Type 'yes' to confirm: ").strip().lower()
    return resp == "yes"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Inspect or clear Aria's memory database")
    parser.add_argument("--sort", default="importance", choices=["importance", "created_at", "last_referenced"])
    parser.add_argument("--category", default=None, help="filter facts, or target for --clear-facts")
    parser.add_argument("--subject", default=None, choices=["user", "aria"], help="filter facts, or target for --clear-facts")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--mood-only", action="store_true")
    parser.add_argument("--facts-only", action="store_true")
    parser.add_argument("--clear-facts", action="store_true", help="delete facts (all, or filtered by --category/--subject)")
    parser.add_argument("--clear-mood", action="store_true", help="delete mood_history (mood resets to default next load)")
    parser.add_argument("--clear-history", action="store_true", help="delete conversation log history")
    parser.add_argument("--clear-all", action="store_true", help="delete both facts and mood_history")
    parser.add_argument("--delete-fact", type=int, metavar="ID", help="delete a single fact by its id (find ids with --search)")
    parser.add_argument("--yes", action="store_true", help="skip confirmation prompt")
    parser.add_argument("--history", action="store_true", help="show recent conversation log")
    parser.add_argument("--history-limit", type=int, default=30)
    parser.add_argument("--state", action="store_true", help="show companion_state (sleep, activity, research cap, etc.)")
    parser.add_argument("--search", default=None, help="keyword search across facts and conversation history")
    args = parser.parse_args()

    if args.delete_fact is not None:
        con = get_con()
        row = con.execute("SELECT id, subject, fact FROM facts WHERE id = ?", (args.delete_fact,)).fetchone()
        con.close()
        if not row:
            print(f"No fact with id {args.delete_fact}.\n")
        elif args.yes or confirm(f"Delete fact [{row['id']}] ({row['subject']}): {row['fact']!r}?"):
            delete_fact(row["id"])
            print("Deleted.\n")
        else:
            print("Cancelled.\n")
        sys.exit(0)

    did_clear = False

    if args.clear_all or args.clear_facts:
        target_bits = []
        if args.subject:
            target_bits.append(f"subject={args.subject}")
        if args.category:
            target_bits.append(f"category={args.category}")
        target = ", ".join(target_bits) if target_bits else "ALL facts"

        if args.yes or confirm(f"This will permanently delete facts matching: {target}."):
            n = clear_facts(category=args.category, subject=args.subject)
            print(f"Deleted {n} fact(s).\n")
        else:
            print("Cancelled.\n")
        did_clear = True

    if args.clear_all or args.clear_mood:
        if args.yes or confirm("This will permanently delete ALL mood history."):
            n = clear_mood_history()
            print(f"Deleted {n} mood entr(y/ies). Mood will reset to DEFAULT_MOOD next load.\n")
        else:
            print("Cancelled.\n")
        did_clear = True

    if args.clear_all or args.clear_history:
        if args.yes or confirm("This will permanently delete ALL conversation history."):
            n = clear_conversation_history()
            print(f"Deleted {n} conversation message(s).\n")
        else:
            print("Cancelled.\n")
        did_clear = True

    if did_clear:
        sys.exit(0)

    if args.search:
        search_all(args.search, limit=args.limit)
        sys.exit(0)

    if args.history:
        show_conversation(limit=args.history_limit)
        sys.exit(0)

    if args.state:
        show_state()
        sys.exit(0)

    if not args.mood_only:
        show_subject_breakdown()
        show_categories(subject=args.subject)
        show_facts(sort_by=args.sort, category=args.category, subject=args.subject, limit=args.limit)
    if not args.facts_only:
        show_mood_history()