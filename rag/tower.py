"""The team's PSI Control Tower, as data for the site (tower/data/tower.json, exported from the claude.ai artifact).

It holds what the 24 combustion investigations are in plain words (what, why, what was varied and measured), where each
sits on a 4 x 5 grid (fuel lane x physics column), and typed links between them (data reuse, series, analog, same
phenomenon; some confirmed, some only proposed). The chat tool show_answer_path uses it to draw how an answer was
built: question -> the investigations used -> bottom line. tower/artifacts/ keeps a copy of each study's data
teardown page, served at /tower/<accession>.
"""
import json
import re
from functools import lru_cache

from . import config

DIR = config.ROOT / "tower"
ROLES = ("direct", "supporting", "context")


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads((DIR / "data" / "tower.json").read_text(encoding="utf-8"))


def available() -> bool:
    return (DIR / "data" / "tower.json").exists()


def teardown_file(acc: str):
    """The saved teardown page for an accession such as PSI-159, or None."""
    if not re.fullmatch(r"PSI-\d{1,3}", acc or ""):
        return None
    p = DIR / "artifacts" / f"{acc}.html"
    return p if p.is_file() else None


def resolve(name: str):
    """A study by accession ('PSI-159') or acronym, also as the test database spells it ('ACME CFI-G', 'ACME/Flame Design')."""
    g = re.sub(r"[/_]+", " ", str(name or "")).strip().lower()
    studies = load()["studies"]
    for s in studies:
        if g == s["id"].lower():
            return s
    for s in studies:
        a = s["acr"].lower()
        if g == a or g.endswith(" " + a) or g.startswith(a + " ("):
            return s
    return None


def catalog_line() -> str:
    return "; ".join(f"{s['id']} {s['acr']}" for s in load()["studies"])


def path_spec(args: dict, question: str, tally) -> tuple[dict, dict]:
    """-> (result for the model, spec for the browser). tally(accession, test_ids) -> {outcome: count} from the test database."""
    T = load()
    used, unknown = [], []
    for item in (args.get("studies") or [])[:7]:
        if not isinstance(item, dict):
            continue
        s = resolve(item.get("investigation"))
        if not s:
            unknown.append(str(item.get("investigation")))
            continue
        if any(u["id"] == s["id"] for u in used):
            continue
        ids = [str(i) for i in (item.get("tests") or [])][:60]
        used.append({
            "id": s["id"], "acr": s["acr"], "title": s["title"], "what": s.get("what"), "why": s.get("why"), "lane": s["lane"], "col": s["col"],
            "kind": s.get("kind"), "family": s.get("family"), "url": s.get("url"), "teardown": s.get("teardown"),
            "vars": (s.get("vars") or [])[:6], "outs": (s.get("outs") or [])[:6],
            "issues": ((s.get("flags") or []) + [f["text"] for f in s.get("findings") or []])[:4],
            "role": item.get("role") if item.get("role") in ROLES else "supporting",
            "takeaway": " ".join(str(item.get("takeaway") or "").split())[:220],
            "cites": [int(c) for c in (item.get("cites") or []) if isinstance(c, int)][:8],
            "tests": tally(s["id"], ids) if ids else None, "n_tests": len(ids), "test_ids": ids,
        })
    ids = {u["id"] for u in used}
    name = {s["id"]: s["acr"] for s in T["studies"]}
    for u in used:   # every link of a used study, so its card can list the neighbours that were not used too
        u["links"] = [{"other": r["to"] if r["from"] == u["id"] else r["from"], "other_acr": name.get(r["to"] if r["from"] == u["id"] else r["from"]),
                       "dir": "out" if r["from"] == u["id"] else "in", "type": r["type"], "status": r["status"], "claim": r["claim"]}
                      for r in T["relations"] if u["id"] in (r["from"], r["to"])]
    links = [{"from": r["from"], "to": r["to"], "type": r["type"], "status": r["status"], "claim": r["claim"]}
             for r in T["relations"] if r["from"] in ids and r["to"] in ids]
    spec = {"type": "answer_path", "question": question[:300], "bottom_line": " ".join(str(args.get("bottom_line") or "").split())[:320],
            "studies": used, "links": links, "lanes": T["lanes"], "cols": T["cols"], "relation_types": T["relation_types"],
            "grid": [{"id": s["id"], "acr": s["acr"], "lane": s["lane"], "col": s["col"], "what": s.get("what")} for s in T["studies"]]}
    result = {"drawn": [f"{u['acr']} ({u['id']}, {u['role']})" for u in used], "unknown_investigations": unknown,
              "links_between_them": [f"{name[l['from']]} -> {name[l['to']]}: {l['claim']} [{l['status']}]" for l in links],
              "note": "The reader now sees this as a diagram above your answer: question -> experiments -> bottom line. "
                      "Write the answer; do not describe the diagram."}
    return result, spec
