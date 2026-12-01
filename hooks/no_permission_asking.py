"""Stop hook: send the agent back to work when it ends a turn asking for a go-ahead.

The problem: agents often finish with "Want me to...?" or "Should I...?" about work you
already asked for, then sit idle until you type "yes". A written rule did not stop it,
so this hook does.

If the end of the reply asks permission, and the reply is NOT a lettered decision card
(two or more options such as "A) ... B) ..."), it blocks the stop once per turn and
tells the agent to either do the work, drop the extra idea to one line, or ask properly
with options. Quoted text and code are ignored. Any error means it stays out of the way.

Test a saved reply:  python no_permission_asking.py --check reply.txt
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import block_stop, last_assistant_text, load_config, strip_quoted  # noqa: E402

ASK = re.compile(
    r"\b(?:want me to|do you want me to|would you like me to|should i|shall i"
    r"|(?:may|can) i (?:go ahead|start|proceed|begin|run|build|send|open)"
    r"|ok(?:ay)? (?:for me )?to (?:proceed|start|go ahead|continue|build|run)"
    r"|let me know (?:if|whether|when)|if you(?:'d| would) like,? i(?:'ll| can| will)"
    r"|say (?:go|yes|the word)|ready when you are|just say|give me the go|waiting for your (?:go|ok|okay)"
    r"|shall we|should we (?:start|proceed|go ahead))\b",
    re.IGNORECASE,
)
# A real decision card: two or more lettered/numbered options at the start of a line.
OPTION = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?\(?([A-Ha-h1-6])[.)](?:\*\*)?\s+\S", re.M)
TAIL = 700  # only the end of the reply counts

DEFAULT_REASON = (
    "Your reply ends by asking for a go-ahead. A step you have decided on is something to run, "
    "not to announce. 1) If it is inside the task you were given and your rules allow it, do it "
    "now and report the result. 2) If it is extra scope, mention it in one line as an idea and end. "
    "3) Only money, something hard to undo, or a choice that belongs to the user needs the user: "
    "then ask with lettered options (A/B/C) and your pick."
)


def should_block(text):
    clean = strip_quoted(text)
    if not clean.strip():
        return False
    if len({m.upper() for m in OPTION.findall(clean)}) >= 2:
        return False  # a lettered decision card is the approved way to ask
    return bool(ASK.search(clean[-TAIL:]))


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--check":
        print("BLOCK" if should_block(Path(sys.argv[2]).read_text(encoding="utf-8")) else "PASS")
        return
    try:
        data = json.load(sys.stdin)
        if data.get("stop_hook_active"):  # already sent back once this turn
            return
        if should_block(last_assistant_text(data)):
            block_stop(load_config().get("permission_reason", DEFAULT_REASON))
    except Exception:
        return  # never break a turn on a hook error


if __name__ == "__main__":
    main()
