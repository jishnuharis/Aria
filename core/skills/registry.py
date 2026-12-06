import ast
import re
import shutil
import json
from pathlib import Path

from core import db, skill_sandbox

MAX_CONSECUTIVE_FAILURES = 3
_PARAM_NAME = re.compile(r"[a-z_][a-z0-9_]{0,30}")

_ACTIVE_DIR = Path(__file__).resolve().parent.parent.parent / "skills" / "active"
_ACTIVE_DIR.mkdir(parents=True, exist_ok=True)
_DISABLED_DIR = _ACTIVE_DIR.parent / "disabled"
_DISABLED_DIR.mkdir(parents=True, exist_ok=True)
_STEM_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_registry: dict[str, dict] = {}


def _read_meta(path: Path) -> dict:
    code = path.read_text(encoding="utf-8", errors="replace")
    ok, reason = skill_sandbox.vet_code(code)
    if not ok:
        raise ValueError(f"failed the safety check: {reason}")
    meta = {}
    for node in ast.parse(code).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("NAME", "DESCRIPTION", "PARAMS")):
            try:
                value = ast.literal_eval(node.value)
                meta[node.targets[0].id] = value if node.targets[0].id == "PARAMS" else str(value)
            except Exception:
                pass
    return meta


def _clean_params(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in list(raw.items())[:4]:
        if isinstance(k, str) and _PARAM_NAME.fullmatch(k) and k != "query":
            out[k] = str(v)[:120]
    return out


def load_skills() -> dict:
    global _registry
    new = {}
    for path in sorted(_ACTIVE_DIR.glob("*.py")):
        try:
            meta = _read_meta(path)

            new[meta.get("NAME", path.stem)] = {
                "description": meta.get("DESCRIPTION", "no description"),
                "path": str(path),
                "params": _clean_params(meta.get("PARAMS")),
            }
        except Exception as e:
            print(f"[registry] failed to load {path.name}: {e}")
    _registry = new
    return _registry


def list_skills() -> dict:
    return _registry


def _record(key: str, ok: bool, error: str = "") -> int:
    try:
        con = db.connect()
        con.execute("INSERT OR IGNORE INTO skill_stats (name) VALUES (?)", (key,))
        if ok:
            con.execute("UPDATE skill_stats SET runs = runs + 1, consecutive_failures = 0, "
                        "last_run_at = CURRENT_TIMESTAMP WHERE name = ?", (key,))
        else:
            con.execute("UPDATE skill_stats SET runs = runs + 1, failures = failures + 1, "
                        "consecutive_failures = consecutive_failures + 1, last_error = ?, "
                        "last_run_at = CURRENT_TIMESTAMP WHERE name = ?", (error[:200], key))
        row = con.execute("SELECT consecutive_failures FROM skill_stats WHERE name = ?", (key,)).fetchone()
        con.commit()
        con.close()
        return row[0]
    except Exception as e:
        print(f"[registry] could not record stats: {e}")
        return 0


def run_skill(name: str, **kwargs) -> str:
    if name not in _registry:
        raise KeyError(f"no such skill: {name}")
    info = _registry[name]
    key = Path(info["path"]).stem
    extra = {k: v for k, v in kwargs.items() if k in info.get("params", {})}
    query = str(kwargs.get("query", ""))
    arg = {"query": query, **extra} if extra else query
    try:
        result = skill_sandbox.run_skill_once(info["path"], arg)
    except Exception as e:
        if _record(key, False, str(e)) >= MAX_CONSECUTIVE_FAILURES:
            try:
                set_enabled(key, False)
                print(f"[registry] auto-disabled '{key}' after repeated failures")
            except (OSError, ValueError) as err:
                print(f"[registry] could not auto-disable '{key}': {err}")
        raise
    _record(key, True)
    return result


def skills_prompt_block() -> str:
    if not _registry:
        return ""
    lines = [f"- {name}: {info['description']}" for name, info in _registry.items()]
    return "You have these learned skills available:\n" + "\n".join(lines)


def _path(stem: str, disabled: bool) -> Path:
    if not _STEM_RE.fullmatch(stem or ""):
        raise ValueError("invalid skill name")
    return (_DISABLED_DIR if disabled else _ACTIVE_DIR) / f"{stem}.py"


def _describe(path: Path) -> str:
    m = re.search(r'^DESCRIPTION\s*=\s*["\'](.+?)["\']', path.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1) if m else ""


def _stats() -> dict:
    try:
        con = db.connect()
        rows = con.execute("SELECT name, runs, failures, last_error FROM skill_stats").fetchall()
        con.close()
        return {r["name"]: dict(r) for r in rows}
    except Exception:
        return {}


def list_all() -> list:
    stats = _stats()
    rows = []
    for enabled, folder in ((True, _ACTIVE_DIR), (False, _DISABLED_DIR)):
        for p in sorted(folder.glob("*.py")):
            s = stats.get(p.stem, {})
            rows.append({"file": p.stem, "enabled": enabled, "description": _describe(p),
                         "runs": s.get("runs", 0), "failures": s.get("failures", 0),
                         "last_error": s.get("last_error")})
    return rows


def selftest(stem: str) -> dict:
    for disabled in (False, True):
        p = _path(stem, disabled)
        if p.is_file():
            break
    else:
        raise FileNotFoundError("skill file not found")
    code = p.read_text(encoding="utf-8", errors="replace")
    cases = []
    m = re.search(r"^# TESTS: (.+)$", code, re.M)
    if m:
        try:
            cases = [c for c in json.loads(m.group(1))
                     if isinstance(c, dict) and c.get("query") is not None and c.get("expect") is not None]
        except ValueError:
            pass
    queries = [str(c["query"]) for c in cases] + ["", "zzz ???"]
    results, fatal = skill_sandbox.run_skill_tests(str(p), queries)
    if fatal:
        return {"ok": False, "error": fatal}
    failed = []
    for i, r in enumerate(results):
        if not r["ok"]:
            failed.append(f"run({r['query'][:30]!r}) -> {r['error']}")
        elif i < len(cases) and str(cases[i]["expect"]).lower() not in r["result"].lower():
            failed.append(f"run({r['query']!r}) gave {r['result'][:60]!r}, expected {cases[i]['expect']!r}")
    return {"ok": not failed, "checked": len(queries), "failed": failed}


def set_enabled(stem: str, enabled: bool):
    src, dst = _path(stem, disabled=enabled), _path(stem, disabled=not enabled)
    if not src.is_file():
        raise FileNotFoundError("skill file not found")
    if dst.exists():
        raise FileExistsError("a skill with that name already exists on the other side")
    shutil.move(str(src), str(dst))
    if enabled:
        _record(stem, True)
    load_skills()


def delete_skill(stem: str):
    for disabled in (False, True):
        p = _path(stem, disabled)
        if p.is_file():
            p.unlink()
            load_skills()
            return
    raise FileNotFoundError("skill file not found")
