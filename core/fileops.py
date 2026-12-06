import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from core import db, state

CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".tiff"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".ppt", ".pptx", ".xls", ".xlsx", ".csv"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi", ".msix"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".java", ".c", ".cpp", ".json", ".ipynb"},
}
SKIP_SUFFIXES = {".crdownload", ".part", ".tmp", ".download", ".partial", ".lnk", ".ini"}
SKIP_NAMES = {"desktop.ini", "thumbs.db"}
MIN_AGE_MINUTES = 10
MAX_MOVES = 300
TRUST_AFTER = 3
PLAN_TTL_HOURS = 24
MAX_LIST = 80


def roots() -> list:
    raw = os.getenv("ARIA_ORGANIZE_ROOTS")
    if raw:
        parts = [p.strip().strip('"') for p in raw.split(os.pathsep) if p.strip()]
    else:
        home = Path.home()
        parts = [str(home / "Downloads"), str(home / "Desktop")]
    out = []
    for p in parts:
        path = Path(p).expanduser()
        if path.is_dir():
            out.append(path.resolve())
    return out


def resolve_folder(folder: str):
    rs = roots()
    if not rs:
        return None, "No folders are set up for organizing. The user can set ARIA_ORGANIZE_ROOTS."
    folder = (folder or "").strip().strip('"')
    if not folder:
        return rs[0], None
    parts = Path(folder.replace("\\", "/")).parts
    for r in rs:
        if parts and parts[0].lower() == r.name.lower():
            p = r.joinpath(*parts[1:]).resolve()
            if p == r or p.is_relative_to(r):
                return p, None
    try:
        p = Path(folder).expanduser().resolve()
    except (OSError, RuntimeError):
        return None, "Refused: that is not a valid path."
    for r in rs:
        if p == r or p.is_relative_to(r):
            return p, None
    return None, f"Refused: I only work in these folders: {', '.join(r.name for r in rs)}."


def _root_of(p: Path):
    for r in roots():
        if p == r or p.is_relative_to(r):
            return r
    return None


def _size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def list_folder(folder: str = "Downloads") -> str:
    p, err = resolve_folder(folder)
    if err:
        return err
    if not p.is_dir():
        return "That is not a folder."
    try:
        entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError as e:
        return f"Couldn't read that folder: {e}"
    lines = []
    for e in entries[:MAX_LIST]:
        try:
            if e.is_dir():
                lines.append(f"{e.name}/")
            else:
                st = e.stat()
                lines.append(f"{e.name} ({_size(st.st_size)}, {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d})")
        except OSError:
            continue
    if not lines:
        return f"{p.name} is empty."
    more = f"\n...and {len(entries) - MAX_LIST} more" if len(entries) > MAX_LIST else ""
    return f"{p.name}: {len(entries)} items\n" + "\n".join(lines) + more


def _category(path: Path):
    ext = path.suffix.lower()
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return None


def _eligible(entry: Path, now: datetime) -> bool:
    try:
        if entry.is_symlink() or not entry.is_file():
            return False
        if entry.name.startswith(".") or entry.name.lower() in SKIP_NAMES:
            return False
        if entry.suffix.lower() in SKIP_SUFFIXES:
            return False
        return now - datetime.fromtimestamp(entry.stat().st_mtime) >= timedelta(minutes=MIN_AGE_MINUTES)
    except OSError:
        return False


def _free_name(dest_dir: Path, name: str, taken: set) -> Path:
    target = dest_dir / name
    stem, suffix, n = target.stem, target.suffix, 1
    while target.exists() or str(target) in taken:
        target = dest_dir / f"{stem} ({n}){suffix}"
        n += 1
    return target


def organize_folder(folder: str = "Downloads") -> str:
    p, err = resolve_folder(folder)
    if err:
        return err
    if not p.is_dir():
        return "That is not a folder."
    now = datetime.now()
    moves, taken = [], set()
    try:
        entries = sorted(p.iterdir(), key=lambda e: e.name.lower())
    except OSError as e:
        return f"Couldn't read that folder: {e}"
    for entry in entries:
        cat = _category(entry)
        if cat and _eligible(entry, now):
            dst = _free_name(p / cat, entry.name, taken)
            taken.add(str(dst))
            moves.append((str(entry), str(dst)))
        if len(moves) >= MAX_MOVES:
            break
    if not moves:
        return f"Nothing to organize in {p.name}: no loose files of a known type, or they are too new."
    con = db.connect()
    cur = con.execute("INSERT INTO file_plans (folder) VALUES (?)", (str(p),))
    plan_id = cur.lastrowid
    con.executemany("INSERT INTO file_moves (plan_id, src, dst) VALUES (?, ?, ?)",
                    [(plan_id, s, d) for s, d in moves])
    con.commit()
    con.close()
    counts = {}
    for _, d in moves:
        counts[Path(d).parent.name] = counts.get(Path(d).parent.name, 0) + 1
    summary = ", ".join(f"{c} {k}" for k, c in sorted(counts.items(), key=lambda kv: -kv[1]))
    examples = "; ".join(f"{Path(s).name} -> {Path(d).parent.name}/" for s, d in moves[:3])
    return (f"Plan #{plan_id} for {p.name}: {len(moves)} files would move ({summary}). Examples: {examples}. "
            f"Nothing has moved yet; it only happens with apply_file_plan({plan_id}). "
            f"Files are never deleted or overwritten, and it can be undone.")


def plan_summary(plan_id) -> str:
    try:
        con = db.connect()
        plan = con.execute("SELECT folder FROM file_plans WHERE id = ?", (int(plan_id),)).fetchone()
        n = con.execute("SELECT COUNT(*) FROM file_moves WHERE plan_id = ?", (int(plan_id),)).fetchone()[0]
        con.close()
    except Exception:
        return f"apply file plan #{plan_id}"
    if not plan:
        return f"apply file plan #{plan_id}"
    return f"move {n} files in {Path(plan['folder']).name} into category folders (plan #{plan_id}, undoable)"


def trusted() -> bool:
    try:
        return int(state._get("organizer_applied", "0")) >= TRUST_AFTER
    except ValueError:
        return False


def apply_file_plan(plan_id) -> str:
    try:
        pid = int(plan_id)
    except (TypeError, ValueError):
        return "Refused: plan_id must be a number."
    con = db.connect()
    try:
        plan = con.execute("SELECT folder, status, created_at FROM file_plans WHERE id = ?", (pid,)).fetchone()
        if not plan:
            return f"There is no plan #{pid}"
        if plan["status"] != "planned":
            return f"Plan #{pid} was already {plan['status']}"
        age = con.execute("SELECT created_at < datetime('now', ?) FROM file_plans WHERE id = ?",
                          (f"-{PLAN_TTL_HOURS} hours", pid)).fetchone()[0]
        if age:
            return f"Plan #{pid} is too old. Make a fresh one with organize_folder."
        folder = Path(plan["folder"]).resolve()
        root = _root_of(folder)
        if root is None:
            return "Refused: that folder is not one of the allowed ones anymore."
        moves = con.execute("SELECT id, src, dst FROM file_moves WHERE plan_id = ? ORDER BY id", (pid,)).fetchall()
        done = skipped = 0
        for m in moves:
            src, dst = Path(m["src"]), Path(m["dst"])
            status = "skipped"
            try:
                if (src.exists() and not src.is_symlink() and src.resolve().parent == folder
                    and dst.parent.parent == folder):
                    dst.parent.mkdir(exist_ok=True)
                    final = _free_name(dst.parent, dst.name, set()) if dst.exists() else dst
                    shutil.move(str(src), str(final))
                    status = "done"
                    if final != dst:
                        con.execute("UPDATE file_moves SET dst = ? WHERE id = ?", (str(final), m["id"]))
            except OSError as e:
                status = "failed"
                print(f"[fileops] could not move {src.name}: {e}")
            con.execute("UPDATE file_moves SET status = ? WHERE id = ?", (status, m["id"]))
            done += status == "done"
            skipped += status != "done"
        con.execute("UPDATE file_plans SET status = 'applied', applied_at = CURRENT_TIMESTAMP WHERE id = ?", (pid,))
        con.commit()
    finally:
        con.close()
    if done:
        state._set("organizer_applied", int(state._get("organizer_applied", "0") or 0) + 1)
    extra = f", skipped {skipped} (in use, changed, or missing)" if skipped else ""
    return f"Plan #{pid} applied: moved {done}{extra}. Undo with undo_file_plan({pid})."


def undo_file_plan(plan_id) -> str:
    try:
        pid = int(plan_id)
    except (TypeError, ValueError):
        return "Refused: plan_id must be a number."
    con = db.connect()
    try:
        plan = con.execute("SELECT status FROM file_plans WHERE id = ?", (pid,)).fetchone()
        if not plan:
            return f"There is no plan #{pid}."
        if plan["status"] != "applied":
            return f"Plan #{pid} is {plan['status']}, so there is nothing to undo."
        moves = con.execute("SELECT id, src, dst FROM file_moves WHERE plan_id = ? AND status = 'done' "
                            "ORDER BY id DESC", (pid,)).fetchall()
        back = left = 0
        for m in moves:
            src, dst = Path(m["src"]), Path(m["dst"])
            try:
                if dst.exists() and not src.exists():
                    shutil.move(str(dst), str(src))
                    con.execute("UPDATE file_moves SET status = 'undone' WHERE id = ?", (m["id"],))
                    back += 1
                    try:
                        dst.parent.rmdir()
                    except OSError:
                        pass
                else:
                    left += 1
            except OSError:
                left += 1
        con.execute("UPDATE file_plans SET status = 'undone' WHERE id = ?", (pid,))
        con.commit()
    finally:
        con.close()
    extra = f"; {left} could not go back (moved or changed since)" if left else ""
    return f"Plan #{pid} undone: put {back} files back{extra}."
