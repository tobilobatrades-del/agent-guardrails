"""Shared helpers for the guardrail hooks. Standard library only."""
import json
import os
import re
from pathlib import Path

# Quoted examples and code never count as the agent's own words.
QUOTED = re.compile(r"```.*?```|`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”|^>.*$", re.S | re.M)


def load_config():
    """Settings from $AGENT_GUARDRAILS_CONFIG, else config.json next to the hooks folder.
    A missing or broken file means built-in defaults."""
    path = os.environ.get("AGENT_GUARDRAILS_CONFIG") or Path(__file__).resolve().parent.parent / "config.json"
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def strip_quoted(text):
    return QUOTED.sub(" ", text or "")


def last_assistant_text(data):
    """The agent's final message: from the hook input, else from the end of the transcript."""
    text = data.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    path = data.get("transcript_path")
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") != "assistant":
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        parts = [c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text"]
        if parts:
            return "\n".join(parts)
    return ""


def block_stop(reason):
    """Output that makes a Stop hook send the agent back to work with this reason."""
    print(json.dumps({"decision": "block", "reason": reason}))
