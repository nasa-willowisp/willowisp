"""Download every PSI "Experimental table" CSV for the combustion investigations.

    .venv/bin/python scripts/download_psi_tables.py
    -> data/psi_tables/<ACC>/<file_name>.csv   (+ data/psi_tables/index.json)

These are the official per-test condition/outcome tables NASA publishes with each investigation.
They are open: the presign endpoint needs no login. `file=` must be the bare manifest file_name.
Re-runnable: files already present are skipped.
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://psi.nasa.gov/geode-py/ws"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "psi_tables"
UA = {"User-Agent": "psi-rag-downloader"}


def get(url: str, raw=False, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                body = r.read()
            return body if raw else json.loads(body)
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print(f"  retry {url[:80]}: {e}", file=sys.stderr)
            time.sleep(2 ** i)


def main():
    invs = json.load(open(ROOT / "data" / "investigations.json"))
    index = []
    for inv in invs:
        acc = inv["Accession"]
        rec = get(f"{BASE}/repo/investigations/{acc}")
        for t in rec.get("experimentalTable") or []:
            name = t.get("file_name")
            if not name:
                continue
            dest = OUT / acc / name
            if not dest.exists():
                q = urllib.parse.urlencode({"file": name, "version": 1, "redirect": "false"})
                url = get(f"{BASE}/studies/{acc}/download?{q}", raw=True).decode().strip().strip('"')
                if not url.startswith("https://"):
                    print(f"  FAIL {acc} {name}: {url[:200]}", file=sys.stderr)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(get(url, raw=True))
            index.append({"accession": acc, "acronym": inv.get("Acronym") or acc, "file": name,
                          "path": str(dest.relative_to(ROOT)), "bytes": dest.stat().st_size})
            print(f"{acc:8} {dest.stat().st_size:>8} B  {name}")
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(index)} tables -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
