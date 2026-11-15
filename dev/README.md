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
