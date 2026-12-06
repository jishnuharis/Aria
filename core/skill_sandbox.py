import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ALLOWED_IMPORTS = {
    "math", "cmath", "decimal", "fractions", "statistics", "random", "re", "string", "textwrap",
    "itertools", "functools", "collections", "difflib", "heapq", "bisect", "datetime", "time",
    "calendar", "json", "hashlib", "hmac", "base64", "binascii", "uuid", "unicodedata", "typing",
    "dataclasses", "enum", "html", "zlib",
}
_BAD_NAMES = {"eval", "exec", "open", "compile", "getattr", "setattr", "delattr", "globals", "locals",
              "vars", "breakpoint", "input", "help", "exit", "quit", "memoryview"}
_BAD_ATTRS = {"os", "sys", "subprocess", "builtins", "importlib", "shutil", "socket", "pathlib",
              "attrgetter", "methodcaller", "itemgetter"}


def vet_code(code: str):
    try:
        tree = ast.parse(code)
    except Exception as e:
        return False, f"syntax error: {e}"
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    return False, f"import not allowed: {a.name}"
        elif isinstance(n, ast.ImportFrom):
            if n.level or (n.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                return False, f"import not allowed: {n.module or '.'}"
        elif isinstance(n, ast.Name):
            if n.id in _BAD_NAMES:
                return False, f"banned name {n.id}"
            if n.id.startswith("__") and n.id != "__name__":
                return False, f"banned name {n.id}"
        elif isinstance(n, ast.Attribute):
            if n.attr.startswith("_") or n.attr in _BAD_ATTRS:
                return False, f"banned attributes {n.attr}"
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "__" in n.value:
            return False, "suspicious string containing '__'"
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body):
        return False, "no run() function"
    return True, ""


_RUNNER = r'''
import importlib.util, json, sys
path, queries = sys.argv[1], json.loads(sys.argv[2])
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 300
spec = importlib.util.spec_from_file_location("skill_under_test", path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
out = []
for q in queries:
    try:
        r = mod.run(**q) if isinstance(q, dict) else mod.run(q)
        good = isinstance(r, str)
        out.append({"query": q, "ok": good, "result": str(r)[:limit],
                    "error": None if good else "returned " + type(r).__name__ + ", expected str"})
    except Exception as e:
        out.append({"query": q, "ok": False, "result": "", "error": type(e).__name__ + ": " + str(e)})
print("@@RESULTS@@" + json.dumps(out))
'''


def _limits():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    except Exception:
        pass


def _win_job(proc, mem_bytes=512 * 1024 * 1024, cpu_seconds=8):
    import ctypes
    from ctypes import wintypes
    u32, u64, sz = ctypes.c_uint32, ctypes.c_int64, ctypes.c_size_t

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r_ops", "w_ops", "o_ops", "r_bytes", "w_bytes", "o_bytes")]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", u64), ("PerJobUserTimeLimit", u64), ("LimitFlags", u32),
                    ("MinimumWorkingSetSize", sz), ("MaximumWorkingSetSize", sz), ("ActiveProcessLimit", u32),
                    ("Affinity", sz), ("PriorityClass", u32), ("SchedulingClass", u32)]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", sz), ("JobMemoryLimit", sz),
                    ("PeakProcessMemoryUsed", sz), ("PeakJobMemoryUsed", sz)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, u32]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    info = EXTENDED()
    PROCESS_TIME, ACTIVE_PROCESS, PROCESS_MEMORY, KILL_ON_CLOSE = 0x2, 0x8, 0x100, 0x2000
    info.Basic.LimitFlags = PROCESS_TIME | ACTIVE_PROCESS | PROCESS_MEMORY | KILL_ON_CLOSE
    info.Basic.PerProcessUserTimeLimit = cpu_seconds * 10_000_000
    info.Basic.ActiveProcessLimit = 2
    info.ProcessMemoryLimit = mem_bytes
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    if not k32.AssignProcessToJobObject(job, int(proc._handle)):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
    return job, k32


def run_skill_tests(code_path: str, queries: list, timeout: float = 8.0, max_chars: int = 300):
    env = {k: v for k, v in os.environ.items() if k in ("SYSTEMROOT", "TEMP", "TMP")}
    job = None
    with tempfile.TemporaryDirectory() as tmp:
        runner = Path(tmp) / "runner.py"
        runner.write_text(_RUNNER, encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, "-I", str(runner), str(code_path), json.dumps(queries), str(max_chars)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=tmp, env=env,
            preexec_fn=_limits if os.name == "posix" else None,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if os.name == "nt":
            try:
                job = _win_job(proc)
            except Exception as e:
                print(f"[sandbox] could not apply Windows job limits, only the timeout protects you: {e}")
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return [], f"timed out after {timeout:.0f}s (infinite loop or far too slow?)"
        finally:
            if job:
                job[1].CloseHandle(job[0])
    p = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    if p.returncode != 0:
        tail = (p.stderr or "").strip().splitlines()[-3:]
        return [], "failed to load/run: " + " | ".join(tail)
    for line in reversed(p.stdout.splitlines()):
        if line.startswith("@@RESULTS@@"):
            return json.loads(line[len("@@RESULTS@@"):]), None
    return [], "skill printed nothing usuable"


def run_skill_once(code_path: str, query: str, timeout: float = 8.0, max_chars: int = 4096) -> str:
    results, fatal = run_skill_tests(code_path, [query], timeout=timeout, max_chars=max_chars)
    if fatal:
        raise RuntimeError(fatal)
    if not results[0]["ok"]:
        raise RuntimeError(results[0]["error"])
    return results[0]["result"]
