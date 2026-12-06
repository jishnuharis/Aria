import re
import json
import tempfile
from pathlib import Path
from core import db, skill_sandbox
from core.inference import get_reply, call_ollama, call_groq, call_gemini
from core.skills import registry    

_SKILLS_ROOT = Path(__file__).resolve().parent.parent / "skills"
_PENDING_DIR = _SKILLS_ROOT / "pending"
_PENDING_DIR.mkdir(parents=True, exist_ok=True)

_DRAFT_PROVIDER_ORDER = [call_groq, call_gemini, call_ollama]

_SLUG_RE = re.compile(r"[^a-z0-9_]+")

MAX_FIX_ROUNDS = 2
_PROBES = ["", "    ", "zzz ???", "x" * 3000]

_SPEC_PROMPT = """You are designing a tiny Python skill for a personal assistant.
Capability needed: "NEED"

Reply with ONLY a JSON object, no markdown:
{"name": "short_snake_case_slug",
 "description": "one sentence for a tool registry",
 "input_format": "what the query string will contain, e.g. 'the exact text to hash'",
 "edge_cases": ["empty input", "..."],
 "params": {},
 "examples": [{"query": "...", "expect": "a substring the output must contain"}]}

Rules: at most 3 examples. Include an example ONLY if you are certain of the exact expected
output (small numbers, universally known values). Never guess hashes or long numbers.
params: leave {} unless the skill truly needs more than one input; otherwise at most 3 entries of "argument_name": "what it holds" """

_CODE_PROMPT = """Write a single self-contained Python skill module for a personal AI assistant.
Capability: "NEED"
Input format: INPUT_FORMAT
Edge cases to handle gracefully (return a short helpful message, never raise): EDGE_CASES

Requirements:
- Define exactly one function: def run(query: str = "", **kwargs) -> str   (always return a str)
- You may import ONLY from: ALLOWED_MODULES. Nothing else (no os, pathlib, sys, requests, ...).
- Include module-level NAME (short snake_case slug) and DESCRIPTION (one sentence)
- Echo the exact input you used in the returned string, so the user can verify it
- No explanations, no markdown fences: output ONLY the raw Python code
- PARAMS_RULE"""


def _vet(code: str):
    return skill_sandbox.vet_code(code)


def _slug(text: str) -> str:
    return _SLUG_RE.sub("_", text.lower()).strip("_")[:40]


def _clean_code(text: str) -> str:
    return text.strip().removeprefix("```python").removeprefix("```").removesuffix("```").strip()


def _json_from(text: str) -> dict:
    text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    for candidate in (text, (re.search(r"\{.*\}", text, re.S) or [None])[0]):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
            return data if isinstance(data, dict) else {}
        except Exception:
            continue
    return {}


def _llm(messages, temperature=0.2, max_tokens=1500):
    return get_reply(messages, temperature=temperature, provider_chain=_DRAFT_PROVIDER_ORDER, max_tokens=max_tokens)


def _make_spec(need: str) -> dict:
    spec = _json_from(_llm([{"role": "user", "content": _SPEC_PROMPT.replace("NEED", need)}], max_tokens=600))
    examples = [e for e in (spec.get("examples") or [])[:3] if isinstance(e, dict) and  e.get("query") and e.get("expect")]
    return {
        "name": str(spec.get("name") or ""),
        "description": str(spec.get("description") or need),
        "input_format": str(spec.get("input_format") or "plain text"),
        "edge_cases": [str(x) for x in (spec.get("edge_cases") or [])[:5]] or ["empty input"],
        "examples": examples,
        "params": ({str(k): str(v) for k, v in list(spec["params"].items())[:3]}
                   if isinstance(spec.get("params"), dict) else {}),
    }


def _code_messages(need: str, spec: dict) -> list:
    prompt = (_CODE_PROMPT.replace("NEED", need)
              .replace("INPUT_FORMAT", spec["input_format"])
              .replace("EDGE_CASES", "; ".join(spec["edge_cases"]))
              .replace("ALLOWED_MODULES", ", ".join(sorted(skill_sandbox.ALLOWED_IMPORTS)))
              .replace("PARAMS_RULE", ("Also define module-level PARAMS = " + repr(spec["params"]) +
                                       " and accept those names as keyword arguments of run()")
                       if spec["params"] else "Do not define PARAMS"))
    return [{"role": "user", "content": prompt}]


def _check(code: str, spec: dict):
    ok, reason = _vet(code)
    if not ok:
        return [f"safety/syntax check failed: {reason}"], []
    examples = spec["examples"]
    queries = [str(e["query"]) for e in examples] + _PROBES
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "skill.py"
        path.write_text(code, encoding="utf-8")
        results, fatal = skill_sandbox.run_skill_tests(str(path), queries)
    if fatal:
        return [fatal], []
    hard, soft = [], []
    for i, r in enumerate(results):
        if not r["ok"]:
            hard.append(f"run({r['query'][:40]!r}) -> {r['error']}")
        elif i < len(examples) and str(examples[i]["expect"]).lower() not in r["result"].lower():
            soft.append(f"run({r['query']!r}) returned {r['result'][:80]!r}, "
                        f"expected it to contain {str(examples[i]['expect'])!r}")

    return hard, soft


def build_skill(need: str) -> dict | None:
    spec = _make_spec(need)
    messages = _code_messages(need, spec)
    code = _clean_code(_llm(messages, max_tokens=1500))

    hard, soft = _check(code, spec)
    rounds = 0
    while (hard or soft) and rounds < MAX_FIX_ROUNDS:
        rounds += 1
        print(f"[skill_forge] self-test round {rounds}: {len(hard)} hard, {len(soft)} soft failure(s)")
        messages = messages + [
            {"role": "assistant", "content": code},
            {"role": "user", "content": "Your skill failed these automatic checks:\n- "
             + "\n- ".join(hard + soft) + "\nFix the problem. Output ONLY the full corrected Python code."},
        ]
        code = _clean_code(_llm(messages, max_tokens=1500))
        hard, soft = _check(code, spec)

    if hard:
        print(f"[skill_forge] rejected draft for '{need}' after {rounds} fix round(s): {hard[0]}")
        return None

    name_match = re.search(r'NAME\s*=\s*["\'](.+?)["\']', code)
    desc_match = re.search(r'DESCRIPTION\s*=\s*["\'](.+?)["\']', code)
    slug = _slug(name_match.group(1) if name_match else spec["name"]) or _slug(spec["name"]) or _slug(need) or "skill"
    if name_match:
        code = re.sub(r'NAME\s*=\s*["\'].+?["\']', f'NAME = "{slug}"', code, count=1)

    header = [f"# SELF-TEST (automatic, not a guarantee): ran {len(_PROBES) + len(spec['examples'])} checks "
              f"in a subprocess, {rounds} fix round(s)"]

    if soft:
        header.append("# UNVERIFIED: " + "; ".join(soft))
    elif spec["examples"]:
        header.append(f"# {len(spec['examples'])} example(s) matched")
    if spec["examples"]:
        header.append("# TESTS: " + json.dumps(spec["examples"]))
    return {
        "name": slug,
        "description": desc_match.group(1) if desc_match else spec["description"],
        "code": "\n".join(header) + "\n" + code + "\n",
        "unverified": bool(soft),
    }


def draft_skill(need: str) -> dict | None:
    existing = registry.skills_prompt_block()
    if existing:
        check_prompt = f"""Available skills:
{existing}

Does any of these already cover this need: "{need}"? Answer with exactly one word: yes or no."""
        answer = get_reply(
            [{"role": "user", "content": check_prompt}],
            temperature=0,
            provider_chain=_DRAFT_PROVIDER_ORDER,
        ).strip().lower()
        if "yes" in answer:
            print(f"[skill_forge] skipping draft, need already covered: {need}")
            return None

    built = build_skill(need)
    if built is None:
        return None

    path = _PENDING_DIR / f"{built['name']}.py"
    if path.exists() or (registry._ACTIVE_DIR / f"{built['name']}.py").exists() or (registry._DISABLED_DIR / f"{built['name']}.py").exists():
        print(f"[skill_forge] skipping: a skill named '{built['name']}' is already pending or active")
        return None
    path.write_text(built["code"], encoding="utf-8")

    con = db.connect()
    con.execute(
        "INSERT INTO skill_proposals (name, description, need, code_path) VALUES (?, ?, ?, ?)",
        (built["name"], built["description"], need, str(path))
    )
    con.commit()
    con.close()

    return {"name": built["name"], "description": built["description"], "path": str(path), "unverified": built["unverified"]}