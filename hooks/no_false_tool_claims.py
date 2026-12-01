"""Stop hook: send the agent back when it gives up claiming a tool is missing.

The problem: tools often load late, or live behind a search step, so an agent says
"I don't have email access" or "the browser isn't available" when it does. This hook
blocks that reply once per turn and hands the agent the routes you set up instead.

Your routes go in config.json as "tool_routes" (a list of lines). Quoted text and
code are ignored. Any error means it stays out of the way.

Test a saved reply:  python no_false_tool_claims.py --check reply.txt
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import block_stop, last_assistant_text, load_config, strip_quoted  # noqa: E402

TOOL = r"(?:computer[- ]use|desktop control|screenshots?|e-?mail|gmail|calendar|google drive|notion|browser|tools?)\b"
NEG = r"\b(?:do not|don't|dont|does not|doesn't|cannot|can't|can not|unable to|have no|has no|lack|without)\b"
CLAIM = re.compile(
    r"(?:\b(?:i|i'm|i am|we|we're|this (?:chat|session|thread))\s+" + NEG + r"[^.\n]{0,30}?\b" + TOOL +
    r"|\b" + TOOL + r"[^.\n]{0,40}\b(?:isn't|is not|aren't|are not|not)\s+(?:available|enabled|connected|loaded)\b"
    r"|\bno (?:computer[- ]use|e-?mail|gmail|browser|desktop) (?:tool|tools|access)\b"
    r"|\b(?:not|isn't) available in this (?:chat|session|thread)\b)",
    re.IGNORECASE,
)

DEFAULT_ROUTES = [
    "Tools can load late. Search for the tool by keyword first (in Claude Code: ToolSearch).",
    "If another agent or app has the tool, hand that one step to it.",
    "Only a sign-in that just the user can do is a real blocker; then say exactly what they need to do.",
]


def claims_missing_tool(text):
    return bool(CLAIM.search(strip_quoted(text)))


def reason(cfg):
    routes = cfg.get("tool_routes") or DEFAULT_ROUTES
    return ("Your reply says a tool is missing. Do not give up without trying the routes: "
            + " ".join(f"{i}) {r}" for i, r in enumerate(routes, 1))
            + " Try a route now and finish the task. If you were only explaining a limit, restate it with the route.")


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--check":
        print("BLOCK" if claims_missing_tool(Path(sys.argv[2]).read_text(encoding="utf-8")) else "PASS")
        return
    try:
        data = json.load(sys.stdin)
        if data.get("stop_hook_active"):
            return
        if claims_missing_tool(last_assistant_text(data)):
            block_stop(reason(load_config()))
    except Exception:
        return


if __name__ == "__main__":
    main()
