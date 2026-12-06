import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests

from config import GROQ_KEYS, GROQ_MODEL
from core import mood, prompt_builder, toolbox

if not GROQ_KEYS:
    sys.exit("No GROQ_API_KEY_1..3 found in .env")

print(f"model: {GROQ_MODEL!r} | keys configured: {len(GROQ_KEYS)}")
tools = toolbox.get_schemas()
print("your tools:", [t["function"]["name"] for t in tools], "\n")


def send(label, messages, **extra):
    payload = {"model": GROQ_MODEL, "messages": messages, "max_tokens": 50, **extra}
    r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                      headers={"Authorization": f"Bearer {GROQ_KEYS[0]}"}, json=payload, timeout=30)
    print(f"{label}: HTTP {r.status_code}")
    if r.status_code != 200:
        print("   ", r.text[:600])
        return
    choice = r.json()["choices"][0]
    msg = choice["message"]
    calls = [c["function"]["name"] for c in (msg.get("tool_calls") or [])]
    print(f"    finish_reason={choice['finish_reason']} | tool_calls={calls} | "
          f"content={(msg.get('content') or '')[:80]!r}")


hello = [{"role": "user", "content": "say hi"}]
send("1. plain chat", hello)
send("2. one tiny tool", hello, tools=tools[:1], tool_choice="auto")
send("3. your real tools", hello, tools=tools, tool_choice="auto")

print()
chat = prompt_builder.build_prompt("hey, long day at uni ngl", [], mood.DEFAULT_MOOD, [])
math = prompt_builder.build_prompt("what's 847 * 39", [], mood.DEFAULT_MOOD, [])
prod = {"temperature": 0.9, "max_tokens": 500}
send("4. real persona + tools, casual chat", chat, tools=tools, tool_choice="auto", **prod)
send("5. real persona + tools, math", math, tools=tools, tool_choice="auto", **prod)
send("6. real persona, NO tools, casual chat", chat, **prod)