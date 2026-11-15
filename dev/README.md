# dev/: development fixtures (never shown to users)

Files here are for working on the app without an AI model. The app never reads them on its own.

## `sim_ask_replay.json`: a recorded Sim assistant answer

This is one full answer from `/api/sim/ask`, the assistant on `/mir/main`, recorded on 2026-11-15. It holds:
- the status lines from the three agents;
- the final event: summary, answer, answer path, 4 candidates and 13 sources.

The question was "How should I design my fire extinguisher?". It is a sample situation, not a validated result.

To make every Sim assistant question on your machine replay it, with no Claude API key, local CLI or Voyage key needed:

```bash
WILLOWISP_DEV_SIM_REPLAY=dev/sim_ask_replay.json scripts/local.sh
```

Then ask anything on `/mir/main`. You get this answer, with its candidates to put in 3D.

**How the switch behaves**
- Only requests from this machine (127.0.0.1, with no Cloudflare header) get the replay. A remote visitor never sees it, even when the variable is set.
- With `WILLOWISP_DEV_SIM_REPLAY` unset (the default, and on willowisp.app), nothing changes.
- The path may be relative to the repo root, or absolute. Any file in the same `{question, saved, events}` format works. The answer cache writes that format to `data/answer_cache/sim/`.

## Committed demo answer (not a dev fixture)

`rag/demo_answers/how_should_i_design_my_fire_extinguisher.json` is a recorded `/api/sim/ask` answer (same `{question, saved, events}` format) that ships with the app, so the deployed site replays it too.
- `sim_ask` looks in `rag/demo_answers/*.json` for a file whose `question` matches the asked one (same normalisation as `_sim_qkey`: case, spaces and punctuation ignored).
- A match is replayed with the usual pacing (status lines, then final, then `done`), with no model call. It wins over a recording in `data/answer_cache/sim/`.
- It is the first example question in the empty chat on `/mir/main`.
- To change it, replace the JSON file (a copy of a recorded answer) and keep its `question` the same.
