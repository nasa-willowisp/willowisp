"""Step 4: retrieved chunks + question -> Claude -> grounded, cited answer.

Usage:
    python -m rag.answer "How does oxygen concentration affect flame spread over PMMA?"
    python -m rag.answer --inv PSI-69 "What suppressants did FLEX test?"
"""
import argparse
import sys

import anthropic

from . import config
from .retrieve import TABLE_TYPES, Hit, Retriever

SYSTEM = """You answer questions about NASA microgravity combustion and spacecraft fire-safety research, using excerpts retrieved from NASA's Physical Science Informatics (PSI) database: papers, final reports, requirements documents, data-interpretation guides, per-test data sheets, and PSI investigation records.

Ground every factual claim in the excerpts and cite them inline as [n], using the excerpt numbers given. If several excerpts support a claim, cite each. If the excerpts do not contain the answer, or only partly do, say what they do show and what is missing rather than filling the gap from general knowledge (lead with what they show, not with the gap); you may add clearly labelled general background when it helps, but never present it as a PSI finding.

The readers are aerospace researchers, engineers and students. Be precise about test conditions (oxygen concentration, pressure, flow velocity, fuel and sample geometry, gravity level) and about which investigation a result comes from. When results from different investigations differ, point out the differing conditions. Per-test data sheets are often fragmentary tables; interpret them cautiously."""


def format_context(hits: list[Hit]) -> str:
    blocks = []
    for n, h in enumerate(hits, 1):
        m = h.meta
        where = ("PSI metadata record" if m["doc_type"] == "profile"
                 else f"official PSI experimental table {m['filename']}, part {m['page']}" if m["doc_type"] in TABLE_TYPES
                 else f"{m['filename']}, page {m['page']}")
        blocks.append(f'<excerpt n="{n}" investigation="{", ".join(m["acronyms"])}" '
                      f'type="{m["doc_type"]}" source="{where}">\n{h.text}\n</excerpt>')
    return "\n\n".join(blocks)


def sources_list(hits: list[Hit]) -> str:
    lines = []
    for n, h in enumerate(hits, 1):
        m = h.meta
        loc = "PSI record" if m["doc_type"] == "profile" else f"{m['path']} p.{m['page']}"
        rel = f"{h.sim:.2f}" if h.sim is not None else f"bm25 {h.score:.1f}"
        lines.append(f"[{n}] (sim {rel}) {', '.join(m['accessions'])} {m['title'][:90]} - {loc}")
    return "\n".join(lines)


def stream_answer(client: anthropic.Anthropic, question: str, hits: list[Hit], model: str = config.LLM_MODEL):
    """Yield answer text as it streams from Claude."""
    user = f"<excerpts>\n{format_context(hits)}\n</excerpts>\n\nQuestion: {question}"
    with client.beta.messages.stream(
        model=model,
        max_tokens=config.LLM_MAX_TOKENS,
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": config.LLM_EFFORT},
        # Server-side refusal fallback: if a request is declined by a safety
        # classifier, the API re-runs it on Anthropic's recommended fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        for text in stream.text_stream:
            yield text
        final = stream.get_final_message()
    if final.stop_reason == "refusal":
        yield "\n\n[The model declined to answer this question.]"
    elif final.stop_reason == "max_tokens":
        yield "\n\n[Answer truncated at max_tokens.]"


def main():
    ap = argparse.ArgumentParser(description="Ask the PSI combustion RAG a question.")
    ap.add_argument("question", nargs="+")
    ap.add_argument("--inv", help="restrict to one investigation, e.g. PSI-69")
    ap.add_argument("--no-tests", action="store_true", help="exclude per-test data sheets")
    args = ap.parse_args()
    question = " ".join(args.question)

    hits = Retriever().search(question, accession=args.inv, k_tests=0 if args.no_tests else config.TOP_K_TESTS)
    if not hits:
        sys.exit("No matching excerpts found.")
    client = anthropic.Anthropic()
    try:
        for text in stream_answer(client, question, hits):
            print(text, end="", flush=True)
    except anthropic.AuthenticationError:
        sys.exit("\nNo valid Anthropic credentials: set ANTHROPIC_API_KEY or run `ant auth login`.")
    except anthropic.RateLimitError:
        sys.exit("\nRate limited by the Anthropic API; try again shortly.")
    except anthropic.APIStatusError as e:
        sys.exit(f"\nAnthropic API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("\nCould not reach the Anthropic API.")
    print("\n\nSources:\n" + sources_list(hits))


if __name__ == "__main__":
    main()
