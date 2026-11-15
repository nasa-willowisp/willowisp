"""Ask one Goal A question on the Mir page's /api/ask (goal context, default targets) and save the answer and cards.

    .venv/bin/python scripts/goal_a_ask.py http://127.0.0.1:8022 "Which agent ...?" out.md
"""
import json
import sys
import time
import urllib.request

base, question, out = sys.argv[1], sys.argv[2], sys.argv[3]
setup = {"spot": "P2", "agent": "CO2", "flow": 20, "fan": True, "hatch": "open", "fire": 20, "discharge": "continuous", "nozzle": None}
body = json.dumps({"question": question, "include_tests": True, "context": "setup P2 · CO2 · 20 L/s · fan on",
                   "goal": {"goal": "A", "targets": {"knockdown_pct": 50, "crew_co2_pct": 3, "crew_min_o2_pct": 17}, "setup": setup}}).encode()
t = time.time()
req = urllib.request.Request(base + "/api/ask", data=body, headers={"Content-Type": "application/json"})
text, cards, errors = "", [], []
with urllib.request.urlopen(req, timeout=900) as r:
    for raw in r.read().decode().split("\n\n"):
        ev = next((l[7:] for l in raw.splitlines() if l.startswith("event: ")), None)
        data = next((l[6:] for l in raw.splitlines() if l.startswith("data: ")), "null")
        if ev == "delta":
            text += json.loads(data)
        elif ev == "setup_runs":
            cards = json.loads(data)
        elif ev == "error":
            errors.append(json.loads(data))
lines = [f"Q: {question}", f"seconds: {time.time() - t:.0f}", "", text, "", "## Cards (validated by the server)"]
for c in cards:
    lines.append(f"- **{c['name']}** · {c.get('describe') or ''} · " + (f"{c['card_library']}" + (f" ({c['library']['run']})" if c['card_library'] == 'exists' else f", nearest {c['library']['run']}: {', '.join(c['library']['differences'])}")
                 if c["accepted"] else f"REFUSED: {c['reason']}") + f"\n  edits: `{json.dumps(c.get('edits'))}`\n  why: {c.get('why')}")
if errors:
    lines.append("errors: " + "; ".join(errors))
open(out, "w").write("\n".join(lines) + "\n")
print(out, len(cards), "cards", errors)
