"""PreToolUse hook: a sub-agent must name an allowed model and settings before it starts.

The problem: when a lead agent starts helpers without naming the model, they quietly
inherit whatever is running, often a slower or pricier setup than you chose. A written
rule did not stop it, so this hook refuses the call and says how to fix it.

Rules live in config.json as "model_rules". Each rule:
  {"tool": "<regex on the tool name>",
   "field": "<dotted path to the model in the tool input>",
   "allowed": ["model-a", "model-b"],                 (optional; any named model if left out)
   "require": {"<dotted path>": <value>, ...}}        (optional extra settings that must match)

A dotted path can walk into lists of {"id": ..., "value": ...} pairs by id, which is how
some tools pass options. Any error means it stays out of the way.

Test a saved hook input:  python model_guard.py --check input.json
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import load_config  # noqa: E402

MISSING = object()


def get_path(obj, dotted):
    for key in dotted.split("."):
        if isinstance(obj, list):  # [{"id": "fastMode", "value": true}, ...]
            obj = next((i.get("value") for i in obj if isinstance(i, dict) and i.get("id") == key), MISSING)
        elif isinstance(obj, dict):
            obj = obj.get(key, MISSING)
        else:
            return MISSING
        if obj is MISSING:
            return MISSING
    return obj


def same(actual, wanted):
    if isinstance(wanted, bool) and isinstance(actual, str):
        return actual.lower() == str(wanted).lower()
    return actual == wanted


def problems(tool_name, tool_input, rules):
    found = []
    for rule in rules:
        if not re.search(rule.get("tool", "$^"), tool_name or ""):
            continue
        model = get_path(tool_input, rule.get("field", "model"))
        if model is MISSING or not model:
            found.append(f"{tool_name}: no model named in '{rule.get('field', 'model')}', so it would inherit one.")
            continue
        allowed = rule.get("allowed")
        if allowed and model not in allowed:
            found.append(f"{tool_name}: model {model} is not allowed (use one of: {', '.join(allowed)}).")
        for path, wanted in (rule.get("require") or {}).items():
            if not same(get_path(tool_input, path), wanted):
                found.append(f"{tool_name}: '{path}' must be {json.dumps(wanted)}.")
    return found


def verdict(data, cfg):
    found = problems(str(data.get("tool_name", "")), data.get("tool_input") or {}, cfg.get("model_rules") or [])
    if not found:
        return None
    note = cfg.get("model_rule_note", "Resend the call with the model and settings spelled out.")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": " ".join(found) + " " + note}}


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--check":
            data = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        else:
            data = json.load(sys.stdin)
        out = verdict(data, load_config())
    except Exception:
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
