"""Central settings for the PSI combustion RAG pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Load secrets (ANTHROPIC_API_KEY) from <project>/.env without overriding the real environment.
import os
if (ROOT / ".env").exists():
    for _line in (ROOT / ".env").read_text().splitlines():
        if "=" in _line and not _line.lstrip().startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip().removeprefix("export ").strip(), _v.strip().strip("'\""))
DATA = ROOT / "data"
PDF_DIR = DATA / "pdfs"
MANIFEST = DATA / "manifest.jsonl"
INVESTIGATIONS = DATA / "investigations.json"
CHUNKS = DATA / "chunks.jsonl"
CHROMA_DIR = DATA / "chroma"
BM25_DIR = DATA / "bm25"
EVAL_DIR = DATA / "eval"

# Embedding models (local, CPU). Each gets its own Chroma collection so they can
# be compared side by side. Query prompts follow each model's training recipe;
# documents are embedded without a prompt for all of them.
EMBEDDERS = {
    "bge-base": {
        "hf": "BAAI/bge-base-en-v1.5", "collection": "psi_combustion", "max_seq": 512,
        "query_prompt": "Represent this sentence for searching relevant passages: ",
    },
    "bge-large": {
        "hf": "BAAI/bge-large-en-v1.5", "collection": "psi_combustion_bge_large", "max_seq": 512,
        "query_prompt": "Represent this sentence for searching relevant passages: ",
    },
    "arctic-l-v2": {
        "hf": "Snowflake/snowflake-arctic-embed-l-v2.0", "collection": "psi_combustion_arctic_l", "max_seq": 1024,
        "query_prompt": "query: ",
    },
    "qwen3-0.6b": {
        "hf": "Qwen/Qwen3-Embedding-0.6B", "collection": "psi_combustion_qwen3_06b", "max_seq": 1024,
        "query_prompt": ("Instruct: Given a question about NASA microgravity combustion and spacecraft "
                         "fire safety research, retrieve passages that answer the question\nQuery: "),
    },
    # Hosted API (rag/voyage.py), needs VOYAGE_API_KEY in .env. "hf" holds the Voyage model name.
    # No query_prompt: Voyage adds its own query/document instructions via input_type.
    "voyage-4": {
        "api": "voyage", "hf": "voyage-4", "collection": "psi_combustion_voyage4",
        "query_prompt": "", "output_dimension": 1024,
    },
}
EMBEDDER = "voyage-4"  # active model for rag.retrieve / rag.answer: right page reaches Claude 33/38 vs 29/38 for arctic-l-v2 (data/eval/report.md)
EMBED_BATCH = 8

# Retrieval mode: "dense" (vectors only), "bm25" (keywords only) or "hybrid" (both, fused by RRF)
RETRIEVAL_MODE = os.environ.get("WILLOWISP_RETRIEVAL", "hybrid")  # local.sh sets "bm25" when there is no VOYAGE_API_KEY
RRF_K = 60            # reciprocal-rank-fusion constant
HYBRID_CANDIDATES = 50  # per method, before fusion

# Chunking (characters). Technical PDF text runs ~3.3 chars/token, so 1500 chars
# (+ the ~30-token source header) stays under bge's 512-token limit.
CHUNK_CHARS = 1500
CHUNK_OVERLAP = 250
MIN_PAGE_CHARS = 80  # pages with less text are skipped (scans, drawings, image pages)

# Document types that are not indexed: almost no extractable prose.
SKIP_DOC_TYPES = {"drawing"}
# Retrieval: knowledge documents vs. per-test data sheets are searched separately
# so the ~900 near-identical test sheets cannot crowd out papers and reports.
TOP_K_DOCS = 10
TEST_MIN_SIM_RATIO = 1.0  # keep a test-sheet hit only if it is at least as similar as the weakest document hit
TOP_K_TESTS = 3

# Answering LLM
LLM_MODEL = "claude-sonnet-5-5"  # claude-opus-5-5 for the final demo
LLM_EFFORT = "medium"
LLM_MAX_TOKENS = 16000
