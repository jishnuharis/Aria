import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import trace

limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10
for t in reversed(trace.recent(limit)):
    d = t["data"]
    print(f"#{t['id']} {t['created_at']}  [{t['kind']}]  answered by {d.get('provider')}  total {d.get('total_ms')}ms")
    print(f"  user:     {t['user_text']!r}")
    for a in d.get("attempts", []):
        print(f"  attempt:  {a['provider']:7} {'ok ' if a['ok'] else 'FAIL'} {a['ms']}ms {a.get('error') or ''}")
    print(f"  tools:    {[x['name'] for x in d.get('tools', [])]}")
    print(f"  facts:    {d.get('facts')}")
    print(f"  mood:     {d.get('mood_before')} -> {d.get('mood_after')}")
    print(f"  reply:    {t['reply']!r}")
    print()
