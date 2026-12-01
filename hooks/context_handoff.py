"""UserPromptSubmit hook: tell a long chat to hand off to a fresh one.

The problem: long chats get slow and expensive (every step rereads the whole chat),
and once the tool compacts them, detail is lost without anyone noticing. Agents
rarely notice on their own.

On each prompt it reads the chat's size from the transcript (the last reply's token
usage) and counts compactions. It adds one note to the agent's context when:
  - the chat was compacted since it last looked, or
  - the chat is over "handoff_tokens" (at most once per "repeat_hours"), or
  - the chat is over "ceiling_tokens" (every prompt).
The note asks the agent to finish the current step, write a handoff file and start a
fresh chat. It never blocks a prompt and never reads message text, only sizes.
Any error means no output.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import load_config  # noqa: E402

TAIL = 8 * 1024 * 1024
# Exact JSON form. A chat that only mentions the word has it escaped (\"...\"), so it never matches.
COMPACTION = re.compile(rb'"subtype":\s*"compact_boundary"')
DEFAULT_NOTE = (
    "Context check (automatic): this chat is at about {k}K tokens{compacted}.{urgent} At your next "
    "finished step (never mid-step), write a handoff file (what is done, what is next, where things "
    "are) so a fresh chat can continue with no history, then start that fresh chat. If you are a "
    "sub-agent, ignore this, finish and report."
)


def measure(path, offset=0, count=0):
    """Return (tokens in the last reply's context or None, compactions so far, new offset)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        if offset > end:  # file was replaced: count again
            offset, count = 0, 0
        f.seek(offset)
        for line in f:
            if COMPACTION.search(line):
                count += 1
        f.seek(max(0, end - TAIL))
        lines = f.read().split(b"\n")
    size = None
    for line in reversed(lines):
        if b'"usage"' not in line:
            continue
        try:
            usage = (json.loads(line).get("message") or {}).get("usage") or {}
        except ValueError:
            continue
        used = sum(int(usage.get(k) or 0) for k in
                   ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        if used:
            size = used
            break
    return size, count, end


def decide(state, size, count, now, limit, ceiling, repeat):
    """Return (send, new_compactions) and update state in place."""
    first = "seen" not in state
    new = 0 if first else max(0, count - state["seen"])
    state["seen"] = count
    size = size or 0
    over = size >= ceiling or (size >= limit and now - state.get("last_sent", 0) >= repeat)
    send = new > 0 or over
    if send:
        state["last_sent"] = now
    return send, new


def note(template, size, new, ceiling):
    return template.format(
        k=(size or 0) // 1000,
        compacted=f" and was compacted {new} more time(s)" if new else "",
        urgent=(" This is past the ceiling: finish only the step in flight, then hand off first."
                if (size or 0) >= ceiling else ""),
    )


def main():
    data = json.load(sys.stdin)
    cfg = load_config()
    path = data.get("transcript_path")
    session = "".join(c for c in str(data.get("session_id") or "") if c.isalnum() or c in "-_")[:80]
    if not path or not session or not Path(path).is_file():
        return
    limit = int(cfg.get("handoff_tokens", 150_000))
    ceiling = int(cfg.get("ceiling_tokens", max(limit, 200_000)))
    repeat = float(cfg.get("repeat_hours", 2)) * 3600
    state_dir = Path(cfg.get("state_dir") or Path.home() / ".agent-guardrails" / "handoff")
    state_dir.mkdir(parents=True, exist_ok=True)
    file = state_dir / f"{session}.json"
    try:
        state = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    size, count, offset = measure(path, state.get("offset", 0), state.get("count", 0))
    state.update(offset=offset, count=count)
    send, new = decide(state, size, count, time.time(), limit, ceiling, repeat)
    file.write_text(json.dumps(state), encoding="utf-8")
    if send:
        text = note(cfg.get("handoff_note", DEFAULT_NOTE), size, new, ceiling)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
