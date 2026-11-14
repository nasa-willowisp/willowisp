"""Step 1: PDFs -> page text -> chunks (data/chunks.jsonl).

- Identical PDFs attached to several investigations are processed once and
  tagged with every investigation they belong to.
- Chunks never cross page boundaries, so every chunk cites one exact page.
- Each investigation also gets a synthetic "profile" chunk built from its PSI
  metadata (objectives, hypothesis, hardware...), which is often the best
  single answer to "which investigation studied X?".
"""
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import pymupdf

from . import config
from .doctypes import classify

pymupdf.TOOLS.mupdf_display_errors(False)


def _clean(text: str) -> str:
    text = text.replace("­", "")                 # soft hyphens
    text = re.sub(r"-\n(?=[a-z])", "", text)          # re-join hyphenated line breaks
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def split_text(text: str, size: int = config.CHUNK_CHARS, overlap: int = config.CHUNK_OVERLAP):
    """Split into ~size-char windows, preferring paragraph/sentence boundaries."""
    if len(text) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("\n"))
            if cut > size * 0.5:
                end = start + cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def _title(entry: dict, filename: str) -> str:
    sub = (entry.get("subcategory") or "").split("/", 1)[-1].strip() if "/" in (entry.get("subcategory") or "") else ""
    return sub if len(sub) > 15 else filename.rsplit(".", 1)[0].replace("_", " ")


def _sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


def _extract_pages(path: str):
    try:
        with pymupdf.open(path) as doc:
            return [_clean(page.get_text("text")) for page in doc]
    except Exception as e:
        print(f"  ! cannot read {path}: {e}", file=sys.stderr)
        return []


def load_documents():
    """Group manifest entries into unique documents (by content hash)."""
    entries = [json.loads(l) for l in open(config.MANIFEST)]
    docs = {}
    for e in entries:
        path = config.ROOT / e["path"]
        if not path.exists():
            continue
        sha = _sha(path)
        filename = path.name
        d = docs.setdefault(sha, {
            "doc_id": sha, "path": e["path"], "filename": filename,
            "title": _title(e, filename),
            "doc_type": classify(e["source_key"].rsplit("/", 1)[-1], _title(e, filename)),
            "accessions": [], "acronyms": [],
        })
        if e["accession"] not in d["accessions"]:
            d["accessions"].append(e["accession"])
            d["acronyms"].append(e["acronym"] or e["accession"])
    return list(docs.values())


def profile_chunks():
    """One chunk per investigation from its PSI metadata record."""
    fields = ["Objectives", "Hypothesis", "Approach", "Experiment Hardware", "Flight Platform",
              "Research Impacts/Earth Benefits", "Keywords", "SubResearch Area", "Project Type",
              "Related Investigations", "Publication Title"]
    out = []
    for inv in json.load(open(config.INVESTIGATIONS)):
        acc, acr = inv["Accession"], inv.get("Acronym") or inv["Accession"]
        p = inv.get("Person") or {}
        lines = [f"Investigation {acc} ({acr}): {inv['Title']}",
                 f"Principal investigator: {p.get('First Name', '')} {p.get('Last Name', '')}".strip()]
        for f in fields:
            v = inv.get(f)
            if v and str(v).strip():
                lines.append(f"{f}: {re.sub(r'\s{3,}', '; ', str(v)).strip()}")
        text = "\n".join(lines)
        for i, part in enumerate(split_text(text)):
            out.append({
                "id": f"profile:{acc}:{i}", "text": part,
                "meta": {"doc_id": f"profile:{acc}", "path": "", "filename": "",
                         "title": f"PSI investigation record {acc} ({acr})", "doc_type": "profile",
                         "page": 0, "accessions": [acc], "acronyms": [acr]},
            })
    return out


# Large one-row-per-test tables go to the test pool (like scanned test sheets); small per-day / summary
# tables (ACME BRE/CLD/E-FIELD/s-Flame days, SLICE dates, DAFT sessions, FLEX-2 ranges, Saffire samples, ...)
# go to the document pool, where they can answer questions directly.
PER_TEST_TABLES = {"PSI-10", "PSI-25", "PSI-26", "PSI-39", "PSI-69", "PSI-101", "PSI-107", "PSI-159"}
TABLE_CHUNK_CHARS = 1400


def table_chunks():
    """Chunks from NASA's official PSI experimental tables (data/psi_tables, scripts/download_psi_tables.py)."""
    from .psi_tables import TABLES, read
    if not TABLES.exists():
        return []
    acr = {i["Accession"]: i.get("Acronym") or i["Accession"] for i in json.load(open(config.INVESTIGATIONS))}
    out = []
    for d in sorted(p for p in TABLES.iterdir() if p.is_dir()):
        acc = d.name
        for name, rows in read(acc):
            lines, seen = [], set()
            for r in rows:
                cells = tuple((k, v) for k, v in r.items() if v)
                if cells and cells not in seen:  # some tables repeat rows verbatim
                    seen.add(cells)
                    lines.append("; ".join(f"{k}: {v}" for k, v in cells))
            parts, cur, first = [], [], 1
            for i, line in enumerate(lines, 1):
                if cur and sum(len(x) + 1 for x in cur) + len(line) > TABLE_CHUNK_CHARS:
                    parts.append((first, i - 1, cur)); cur, first = [], i
                cur.append(line)
            if cur:
                parts.append((first, len(lines), cur))
            doc_type = "test_table" if acc in PER_TEST_TABLES else "data_table"
            short = re.sub(r"^PSI-\d+_Experimental table_", "", name).rsplit(".", 1)[0]
            slug = re.sub(r"[^A-Za-z0-9]+", "-", short).strip("-")
            for p, (a, b, body) in enumerate(parts, 1):
                head = (f"[{acr.get(acc, acc)} | official PSI experimental table | {short}]\n"
                        f"NASA PSI experimental table '{short}' for {acc} ({acr.get(acc, acc)}), rows {a}-{b} of {len(lines)}:")
                out.append({
                    "id": f"table:{acc}:{slug}:p{p}:c0", "text": head + "\n" + "\n".join(body),
                    "meta": {"doc_id": f"table:{acc}:{slug}", "path": f"data/psi_tables/{acc}/{name}", "filename": name,
                             "title": f"PSI experimental table: {short}", "doc_type": doc_type, "page": p,
                             "n_pages": len(parts), "accessions": [acc], "acronyms": [acr.get(acc, acc)]},
                })
    return out


def main():
    docs = load_documents()
    print(f"{len(docs)} unique PDFs")
    todo = [d for d in docs if d["doc_type"] not in config.SKIP_DOC_TYPES]
    print(f"{len(todo)} to extract (skipping {len(docs) - len(todo)} drawings)")

    chunks, stats = profile_chunks() + table_chunks(), Counter()
    empty_docs = []
    with ProcessPoolExecutor() as ex:
        for d, pages in zip(todo, ex.map(_extract_pages, [str(config.ROOT / d["path"]) for d in todo], chunksize=4)):
            kept = 0
            header = f"[{', '.join(d['acronyms'])} | {config_label(d['doc_type'])} | {d['title']}]"
            for pno, text in enumerate(pages, 1):
                if len(text) < config.MIN_PAGE_CHARS:
                    stats["pages_skipped_low_text"] += 1
                    continue
                kept += 1
                for i, part in enumerate(split_text(text)):
                    chunks.append({
                        "id": f"{d['doc_id']}:p{pno}:c{i}",
                        "text": f"{header}\n{part}",
                        "meta": {k: d[k] for k in ("doc_id", "path", "filename", "title", "doc_type", "accessions", "acronyms")}
                                | {"page": pno, "n_pages": len(pages)},
                    })
            stats["pages_total"] += len(pages)
            stats["pages_kept"] += kept
            if kept == 0:
                empty_docs.append(d["path"])

    with open(config.CHUNKS, "w") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    by_type = Counter(c["meta"]["doc_type"] for c in chunks)
    print(f"{len(chunks)} chunks -> {config.CHUNKS.relative_to(config.ROOT)}")
    print(f"pages: {dict(stats)}")
    print(f"chunks by doc type: {dict(by_type.most_common())}")
    if empty_docs:
        print(f"{len(empty_docs)} PDFs had no extractable text (likely scanned; would need OCR):")
        for p in empty_docs[:15]:
            print("   ", p)
        if len(empty_docs) > 15:
            print(f"    ... and {len(empty_docs) - 15} more")
    (config.DATA / "no_text_pdfs.txt").write_text("\n".join(empty_docs))


def config_label(doc_type):
    from .doctypes import DOC_TYPES
    return DOC_TYPES.get(doc_type, doc_type)


if __name__ == "__main__":
    main()
