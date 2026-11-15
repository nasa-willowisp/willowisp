"""Local LLM backend for prototyping: answers through this machine's `claude` (or `codex`) CLI
instead of the Anthropic API, so the app runs on a laptop without an ANTHROPIC_API_KEY.

It mimics the small part of the anthropic client the app uses:
    client.messages.create(model=, max_tokens=, messages=, system=?)          -> .content[0].text
    client.beta.messages.stream(model=, system=, messages=, tools=?, ...)     -> .text_stream, .get_final_message()

Tool use is emulated in the prompt: the tool schemas go into the system prompt, the model answers
with a <tool_calls>[...]</tool_calls> block when it wants tools, and that block comes back as
tool_use content blocks so rag.chat's loop runs unchanged. The CLI keeps no session; every call
replays the whole conversation as text.

Settings (environment):
    WILLOWISP_LLM=cli            use this backend (rag.server also picks it when no ANTHROPIC_API_KEY)
    WILLOWISP_CLI=claude|codex   which CLI (default claude)
    WILLOWISP_CLI_MODEL=sonnet   model passed to the CLI (default: sonnet for claude, CLI default for codex)
    WILLOWISP_CLI_EFFORT=medium  effort / reasoning level (default medium)
"""
import json
import os
import re
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field

CLI = os.environ.get("WILLOWISP_CLI", "claude")
MODEL = os.environ.get("WILLOWISP_CLI_MODEL", "sonnet" if CLI == "claude" else "")
EFFORT = os.environ.get("WILLOWISP_CLI_EFFORT", "medium")
TIMEOUT = 600
MARK = "<tool_calls>"
INVALID = "invalid_tool_call"   # a <tool_calls> block that was not valid JSON (see rag.chat)

TOOL_GUIDE = """

# Tools (text protocol)
You cannot call tools natively here. To use tools, end your reply with exactly one block:
<tool_calls>[{"name": "<tool name>", "input": {...}}, ...]</tool_calls>
with valid JSON and nothing after it. Text before the block is shown to the reader, so keep it
short or empty. The results come back in the next user turn as <tool_result> blocks. When you
need no more tools, write the final answer with no <tool_calls> block.
Available tools (JSON Schema of each input):
"""


@dataclass
class Block:
    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)


@dataclass
class Message:
    content: list
    stop_reason: str = "end_turn"
    model: str = ""


def _block_text(b) -> str:
    """One content block (dict or SDK/Block object) as transcript text."""
    get = (lambda k, d=None: b.get(k, d)) if isinstance(b, dict) else (lambda k, d=None: getattr(b, k, d))
    t = get("type")
    if t == "text":
        return get("text", "")
    if t == "tool_use":
        return f'{MARK}[{json.dumps({"name": get("name"), "input": get("input")})}]</tool_calls>'
    if t == "tool_result":
        c = get("content", "")
        if isinstance(c, list):
            c = "\n".join(_block_text(x) for x in c)
        err = ' is_error="true"' if get("is_error") else ""
        return f'<tool_result id="{get("tool_use_id")}"{err}>\n{c}\n</tool_result>'
    return ""


def _transcript(messages) -> str:
    """The whole conversation as one prompt: the CLI has no message list of its own."""
    if len(messages) == 1 and isinstance(messages[0]["content"], str):
        return messages[0]["content"]
    parts = []
    for m in messages:
        c = m["content"]
        text = c if isinstance(c, str) else "\n".join(_block_text(b) for b in c)
        parts.append(f"<{m['role']}>\n{text}\n</{m['role']}>")
    parts.append("Continue as the assistant: write only the next assistant turn.")
    return "\n\n".join(parts)


def _system(system, tools) -> str:
    if isinstance(system, list):
        system = "\n".join(s.get("text", "") for s in system)
    system = system or ""
    if tools:
        spec = [{"name": t["name"], "description": t.get("description", ""), "input_schema": t.get("input_schema", {})}
                for t in tools]
        system += TOOL_GUIDE + json.dumps(spec, indent=1)
    return system


def _split_tools(text: str):
    """(visible text, [tool_use Block]) from a reply that may end in a <tool_calls> block."""
    i = text.find(MARK)
    if i < 0:
        return text, []
    body = text[i + len(MARK):]
    body = body[:body.find("</tool_calls>")] if "</tool_calls>" in body else body
    try:
        calls = json.loads(body.strip())
    except json.JSONDecodeError as e:
        m = re.search(r"\[.*\]", body, re.S)
        try:
            calls = json.loads(m.group(0)) if m else []
        except json.JSONDecodeError:
            # hand the error back as a tool call the loop answers with an error, so the model resends valid JSON
            return text[:i].rstrip(), [Block(type="tool_use", id=f"toolu_{uuid.uuid4().hex[:16]}", name=INVALID,
                                             input={"error": f"{e.msg} at char {e.pos}", "near": body[max(0, e.pos - 60):e.pos + 20]})]
    if isinstance(calls, dict):
        calls = [calls]
    uses = [Block(type="tool_use", id=f"toolu_{uuid.uuid4().hex[:16]}", name=str(c.get("name")),
                  input=c.get("input") if isinstance(c.get("input"), dict) else {})
            for c in calls if isinstance(c, dict) and c.get("name")]
    return text[:i].rstrip(), uses


def _env():
    env = dict(os.environ)
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "ANTHROPIC_API_KEY"):  # use the CLI's own login
        env.pop(k, None)
    return env


def _claude_cmd(system: str):
    cmd = ["claude", "-p", "--system-prompt", system, "--tools", "", "--strict-mcp-config",
           "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
           "--output-format", "stream-json", "--include-partial-messages", "--verbose"]
    if MODEL:
        cmd += ["--model", MODEL]
    if EFFORT:
        cmd += ["--effort", EFFORT]
    return cmd


def _claude_deltas(system: str, prompt: str):
    """Text deltas from `claude -p` as they stream."""
    p = subprocess.Popen(_claude_cmd(system), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=_env(), cwd=tempfile.gettempdir())
    p.stdin.write(prompt)
    p.stdin.close()
    got, err = False, None
    for line in p.stdout:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "stream_event":
            e = ev["event"]
            if e.get("type") == "content_block_delta" and e["delta"].get("type") == "text_delta":
                got = True
                yield e["delta"]["text"]
        elif ev.get("type") == "result" and ev.get("is_error"):
            err = ev.get("result") or "claude CLI error"
    p.wait(timeout=TIMEOUT)
    if err or (p.returncode and not got):
        raise RuntimeError(f"claude CLI: {err or p.stderr.read()[-400:]}")


def _codex_deltas(system: str, prompt: str):
    """`codex exec` has no token stream here: run it, yield the final message once."""
    with tempfile.NamedTemporaryFile("r", suffix=".txt", delete=False) as f:
        out = f.name
    cmd = ["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--output-last-message", out]
    if MODEL:
        cmd += ["-m", MODEL]
    if EFFORT:
        cmd += ["-c", f"model_reasoning_effort={EFFORT}"]
    full = f"<system>\n{system}\n</system>\n\n{prompt}" if system else prompt
    r = subprocess.run(cmd + ["-"], input=full, capture_output=True, text=True, env=_env(),
                       cwd=tempfile.gettempdir(), timeout=TIMEOUT)
    text = open(out).read()
    os.unlink(out)
    if r.returncode and not text:
        raise RuntimeError(f"codex CLI: {r.stderr[-400:]}")
    yield text


def _deltas(system, prompt):
    return (_codex_deltas if CLI == "codex" else _claude_deltas)(system, prompt)


class _Stream:
    def __init__(self, system, messages, tools):
        self._system, self._prompt, self._tools = _system(system, tools), _transcript(messages), bool(tools)
        self._text = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def text_stream(self):
        """Visible text only: everything from <tool_calls> on is held back."""
        shown = 0
        for d in _deltas(self._system, self._prompt):
            self._text += d
            if not self._tools:
                yield d
                continue
            i = self._text.find(MARK)
            stop = i if i >= 0 else max(shown, len(self._text) - len(MARK))  # keep a tail that may start the mark
            if stop > shown:
                yield self._text[shown:stop]
                shown = stop
        if self._tools and MARK not in self._text and shown < len(self._text):
            yield self._text[shown:]

    def get_final_message(self):
        text, uses = _split_tools(self._text) if self._tools else (self._text, [])
        content = ([Block(type="text", text=text)] if text else []) + uses
        return Message(content=content, stop_reason="tool_use" if uses else "end_turn", model=MODEL or CLI)


class _Messages:
    def stream(self, *, messages, system=None, tools=None, **_):
        return _Stream(system, messages, tools)

    def create(self, *, messages, system=None, tools=None, **_):
        s = _Stream(system, messages, tools)
        for _ in s.text_stream:
            pass
        return s.get_final_message()


class CLIClient:
    """Drop-in for anthropic.Anthropic() in rag.server (messages and beta.messages)."""

    def __init__(self):
        self.messages = _Messages()
        self.beta = type("Beta", (), {"messages": self.messages})()

    def __repr__(self):
        return f"CLIClient({CLI} {MODEL or 'default'} effort={EFFORT})"
