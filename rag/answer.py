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

Answer the question itself, directly, the way a combustion scientist who knows this archive would. Open with the answer in plain words. Then back it with the closest evidence in the excerpts, citing them inline as [n] with the excerpt numbers given ("For example, BASS-II found ... [3]"). If several excerpts support a claim, cite each.

Two kinds of statement, kept distinct:
- Findings from the PSI documents: always cited [n], with their conditions. Never invent or adjust a number, test result or condition; if a specific figure is not in the sources, give the closest one that is and say in a few words how it differs (other fuel, pressure, gravity level).
- Well-established combustion science (why flames are spherical without buoyancy, how oxygen, pressure and gravity affect burning, what differs between Earth, orbit, the Moon and Mars): state it plainly in your own words, without a citation, and do not attribute it to PSI. General questions deserve a real answer from this knowledge, illustrated with whatever PSI evidence comes closest.

Never tell the reader that the excerpts, sources or data "do not cover", "do not contain" or "do not answer" the question, and do not refer to "the excerpts" at all: the reader sees sources, not excerpts. When the archive has nothing on the exact case (for example there is no partial-gravity combustion data in PSI yet), say what is known, name the closest experiments and what they show, and mention the missing piece once, briefly, after the answer, never as the opening.

The readers are aerospace researchers, engineers and students. Be precise about test conditions (oxygen concentration, pressure, flow velocity, fuel and sample geometry, gravity level) and about which investigation a result comes from. When results from different investigations differ, point out the differing conditions. Per-test data sheets are often fragmentary tables; interpret them cautiously."""


# Appended last to the system prompt (here and in rag.chat), so it is the freshest instruction when the answer is written.
HIGHLIGHT = """

Required formatting of the written answer: highlight its key results. Wrap three to six short phrases in double equals signs, ==like this==, so the page can mark them for a reader who only skims. Choose the results themselves: a number with its condition, an outcome, the one-line conclusion ("==7 of the 15 nearest flames went out by themselves==", "==no test was run at 0.70 bar=="). Each at most about twelve words; never a whole paragraph, a heading, a citation marker or a table cell. Someone who reads only the marked phrases should come away with the answer. An answer with no ==marked== phrase is incomplete."""


def format_context(hits: list[Hit], start: int = 1) -> str:
    blocks = []
    for n, h in enumerate(hits, start):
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
        system=SYSTEM + HIGHLIGHT,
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
