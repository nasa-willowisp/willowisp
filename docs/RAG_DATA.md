# RAG data: onboarding

The RAG database (Chroma vectors, BM25 index, chunks) is too big and too
generated for normal git, so `data/` is gitignored. A read-only snapshot lives
in **`rag-data/`**, stored with Git LFS (about 800 MB). You copy it into `data/`
once, then run the server as usual.

## What is in the snapshot

| Path | What it is |
|---|---|
| `rag-data/chroma/` | Chroma vector DB, collection `psi_combustion_voyage4` (Voyage `voyage-4` embeddings) |
| `rag-data/bm25/` | BM25 keyword index (hybrid retrieval fuses it with the vectors) |
| `rag-data/embeddings/` | Cached chunk embeddings (`voyage-4.npz`) |
| `rag-data/chunks.jsonl` | The 17,193 text chunks the indexes were built from |
| `rag-data/investigations.json`, `manifest.jsonl` | Experiment and PDF metadata |
| `rag-data/tests.db` | Per-experiment test tables |

Not included: the source PDFs (1.5 GB) and **any API keys**.

## Setup

1. **Install Git LFS** (once per machine).
   - Mac: `brew install git-lfs`
   - Ubuntu: `sudo apt install git-lfs`
   - Then run `git lfs install`.
2. **Get the data.** Check out the branch/commit that has `rag-data/` and run
   `git lfs pull`, then `scripts/setup_rag_data.sh`. It copies the snapshot into
   `data/`. If you see small text files starting with `version https://git-lfs...`
   you have pointer files, so run `git lfs pull` again.
3. **Create your own `.env`** in the repo root. It is gitignored. Never commit
   it and never paste keys in chat or issues:
   ```
   ANTHROPIC_API_KEY=...
   VOYAGE_API_KEY=...
   ```
   Retrieval embeds every question with the Voyage API, so without
   `VOYAGE_API_KEY` search will fail even though the database is present.
   Ask the team lead for a key or create your own at voyage.ai and console.anthropic.com.
4. **Run it.**
   ```
   python -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/python -m rag.server --host 127.0.0.1 --port 8095
   ```
   Use a spare port. 8091 is the shared dev server and 8080 is production.

## Rules

- **Treat `rag-data/` as read-only.** Work in `data/`, which is your private copy.
  Editing the tracked files makes a new 500 MB LFS upload.
- **Never run the setup script in `willowisp-prod`.** Its `data/` is a symlink to
  the live database, and the script refuses to touch it.
- **Don't run one Chroma store from a shared or network folder.** Chroma is not
  safe for several writers. Everyone uses their own copy.
- **Changing the index** (re-chunking, re-embedding, new PDFs) means rebuilding
  `data/`, then telling the team. To publish it, replace `rag-data/` on a branch
  and tell everyone to pull. Do this rarely, because LFS storage and bandwidth are
  limited (GitHub free: about 10 GB each) and every new version counts against them.

## Quick check

```
.venv/bin/python -m rag.retrieve "How does gravity affect flame spread?"
```
It should print ranked passages. If it fails, check `data/chroma` exists and
`VOYAGE_API_KEY` is set.
