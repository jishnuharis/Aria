import sqlite3, sys, shutil
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db

_ACTIVE_DIR = Path(__file__).resolve().parent.parent / "skills" / "active"
_ACTIVE_DIR.mkdir(parents=True, exist_ok=True)


def get_con():
    return db.connect()


def list_pending():
    con = get_con()
    rows = con.execute(
        "SELECT id, name, description, need, created_at FROM skill_proposals WHERE status = 'pending'"
    ).fetchall()
    con.close()
    if not rows:
        print("No pending skill proposals.\n")
        return
    for r in rows:
        print(f"[{r['id']}] {r['name']} - {r['description']}\n\t(need: {r['need']}, drafted {r['created_at']})\n")


def show(proposal_id: int):
    con = get_con()
    row = con.execute("SELECT * FROM skill_proposals WHERE id = ?", (proposal_id,)).fetchone()
    con.close()
    if not row:
        print("No such proposal.\n")
        return
    print(f"=== {row['name']} ===\n{Path(row['code_path']).read_text(encoding='utf-8')}\n")


def approve(proposal_id: int):
    con = get_con()
    row = con.execute("SELECT * FROM skill_proposals WHERE id = ?", (proposal_id,)).fetchone()
    if not row:
        print("No such proposal.\n")
        return
    src = Path(row["code_path"])

    from core import skill_sandbox
    ok, reason = skill_sandbox.vet_code(src.read_text(encoding="utf-8"))
    if not ok:
        print(f"Refusing to approve '{row['name']}': {reason}\n")
        con.close()
        return False

    dest = _ACTIVE_DIR / src.name
    shutil.move(str(src), str(dest))
    con.execute("UPDATE skill_proposals SET status = 'approved', code_path = ? WHERE id = ?", (str(dest), proposal_id))
    con.commit()
    con.close()

    from core.skills import registry
    registry.load_skills()

    print(f"Approved '{row['name']}' -> {dest}\n")
    return True


def reject(proposal_id: int):
    con = get_con()
    row = con.execute("SELECT * FROM skill_proposals WHERE id = ?", (proposal_id,)).fetchone()
    if row:
        Path(row["code_path"]).unlink(missing_ok=True)
        con.execute("UPDATE skill_proposals SET status = 'rejected' WHERE id = ?", (proposal_id,))
        con.commit()
        print(f"Rejected '{row['name']}'.\n")
    con.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--show", type=int)
    parser.add_argument("--approve", type=int)
    parser.add_argument("--reject", type=int)
    args = parser.parse_args()

    if args.show:
        show(args.show)
    elif args.approve:
        approve(args.approve)
    elif args.reject:
        reject(args.reject)
    else:
        list_pending()
