"""Download all PDFs from NASA PSI Combustion Science investigations.

Uses the public PSI (Physical Science Informatics) repository API:
  - search:  GET  https://psi.nasa.gov/geode-py/ws/repo/search?data_source=psi&data_type=investigation
  - files:   POST https://psi.nasa.gov/geode-py/ws/files/v2  {"studyId", "folder", "fileType": "study", "version": 1}
  - fetch:   GET  https://psi.nasa.gov/geode-py/ws/studies/{PSI-ID}/download?file=<name>&version=1

Output:
  data/pdfs/<PSI-ID>_<ACRONYM>/<file>.pdf
  data/investigations.json   investigation metadata (objectives, hardware, keywords...)
  data/manifest.jsonl        one line per PDF: accession, acronym, path, source key, subcategory, bytes

Re-runnable: files already present with the expected size are skipped.
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = "https://psi.nasa.gov/geode-py/ws"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PDF_DIR = DATA / "pdfs"


def get_json(url, body=None):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json", "User-Agent": "psi-rag-downloader"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def safe(name):
    return re.sub(r"[^\w.\- ]+", "_", name).strip().replace(" ", "_")


def walk(node, out):
    for f in node.get("files", []):
        if f.get("directory") is False and f.get("key"):
            out.append(f)
        walk(f, out)


def list_combustion_investigations():
    d = get_json(f"{BASE}/repo/search?data_source=psi&data_type=investigation&size=500")
    hits = [h["_source"] for h in d["hits"]["hits"]]
    comb = [h for h in hits if h.get("Research Area") == "Combustion Science"]
    return sorted(comb, key=lambda h: int(h["Accession"].split("-")[1]))


def list_pdfs(accession):
    d = get_json(f"{BASE}/files/v2", {"studyId": accession, "folder": "", "fileType": "study", "version": 1})
    files = []
    walk(d, files)
    seen, pdfs = set(), []
    for f in files:
        if f["key"].lower().endswith(".pdf") and f["key"] not in seen:
            seen.add(f["key"])
            pdfs.append(f)
    return pdfs


def download(accession, f, dest):
    expected = int(f.get("bytes_size") or 0)
    if dest.exists() and (not expected or dest.stat().st_size == expected):
        return "skip"
    name = f["key"].rsplit("/", 1)[-1]
    url = f"{BASE}/studies/{accession}/download?" + urllib.parse.urlencode(
        {"file": name, "version": f.get("version") or 1}, quote_via=urllib.parse.quote
    )
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "psi-rag-downloader"})
            with urllib.request.urlopen(req, timeout=300) as r:
                data = r.read()
            if not data.startswith(b"%PDF"):
                raise ValueError(f"not a PDF ({data[:60]!r})")
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.rename(dest)
            return "ok"
        except Exception as e:  # retry with backoff
            err = e
            time.sleep(2 ** attempt)
    return f"fail: {err}"


def main():
    only = set(sys.argv[1:])  # optional: restrict to given PSI IDs
    DATA.mkdir(exist_ok=True)
    invs = list_combustion_investigations()
    if only:
        invs = [i for i in invs if i["Accession"] in only]
    (DATA / "investigations.json").write_text(json.dumps(invs, indent=1, ensure_ascii=False))
    print(f"{len(invs)} combustion investigations")

    jobs = []
    for inv in invs:
        acc, acr = inv["Accession"], inv.get("Acronym") or ""
        folder = PDF_DIR / safe(f"{acc}_{acr}" if acr else acc)
        folder.mkdir(parents=True, exist_ok=True)
        pdfs = list_pdfs(acc)
        print(f"  {acc:8} {acr or '-':22} {len(pdfs)} PDFs")
        for f in pdfs:
            dest = folder / safe(f["key"].rsplit("/", 1)[-1])
            jobs.append((inv, f, dest))

    manifest, failed = [], []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(download, inv["Accession"], f, dest): (inv, f, dest) for inv, f, dest in jobs}
        for n, fut in enumerate(as_completed(futs), 1):
            inv, f, dest = futs[fut]
            status = fut.result()
            if status.startswith("fail"):
                failed.append((dest.name, status))
            else:
                manifest.append({
                    "accession": inv["Accession"],
                    "acronym": inv.get("Acronym") or "",
                    "investigation_title": inv["Title"],
                    "path": str(dest.relative_to(ROOT)),
                    "source_key": f["key"],
                    "subcategory": html.unescape(f.get("subcategory") or ""),
                    "category": f.get("sortingCategory"),
                    "bytes": dest.stat().st_size,
                })
            if n % 50 == 0 or n == len(jobs):
                print(f"  [{n}/{len(jobs)}] ok={len(manifest)} failed={len(failed)}", flush=True)

    manifest.sort(key=lambda m: m["path"])
    with open(DATA / "manifest.jsonl", "w") as fh:
        for m in manifest:
            fh.write(json.dumps(m, ensure_ascii=False) + "\n")
    print(f"done: {len(manifest)} PDFs, {sum(m['bytes'] for m in manifest)/1e6:.0f} MB, {len(failed)} failed")
    for name, s in failed:
        print("  FAILED", name, s)


if __name__ == "__main__":
    main()
