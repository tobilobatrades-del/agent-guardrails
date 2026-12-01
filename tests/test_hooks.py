"""Tests for the guardrail hooks. Each hook runs as a real process with JSON on stdin,
the way Claude Code runs it.

Run from the repository folder:  python -m unittest discover tests
"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "hooks"
SCRATCH = ROOT / ".test_scratch"  # one fixed, git-ignored folder, removed after the tests
sys.path.insert(0, str(HOOKS))

import context_handoff  # noqa: E402
import model_guard  # noqa: E402
import no_false_tool_claims  # noqa: E402
import no_permission_asking  # noqa: E402


def setUpModule():
    shutil.rmtree(SCRATCH, ignore_errors=True)
    SCRATCH.mkdir()


def tearDownModule():
    shutil.rmtree(SCRATCH, ignore_errors=True)
    if SCRATCH.exists():
        raise AssertionError(f"scratch folder was not removed: {SCRATCH}")


def run_hook(name, data, config=None):
    env = dict(os.environ)
    if config is not None:
        path = SCRATCH / f"config_{name}.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        env["AGENT_GUARDRAILS_CONFIG"] = str(path)
    else:
        env["AGENT_GUARDRAILS_CONFIG"] = str(SCRATCH / "no_such_config.json")
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(data),
                       capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else None


class PermissionAsking(unittest.TestCase):
    def test_blocks_a_turn_that_ends_asking(self):
        out = run_hook("no_permission_asking.py",
                       {"last_assistant_message": "The README is done.\n\nWant me to publish it now?"})
        self.assertEqual(out["decision"], "block")

    def test_passes_a_report(self):
        out = run_hook("no_permission_asking.py",
                       {"last_assistant_message": "Published. The live page matches the draft."})
        self.assertIsNone(out)

    def test_passes_a_lettered_decision_card(self):
        card = ("Which should go first?\n\n- **A.** Ship the README (my pick)\n- **B.** Build the kit\n\n"
                "Should I start with A?")
        self.assertFalse(no_permission_asking.should_block(card))

    def test_ignores_quoted_examples(self):
        self.assertFalse(no_permission_asking.should_block('Agents often say "Want me to deploy it?" and stop.'))

    def test_only_once_per_turn(self):
        out = run_hook("no_permission_asking.py",
                       {"stop_hook_active": True, "last_assistant_message": "Should I go ahead?"})
        self.assertIsNone(out)

    def test_reads_the_transcript_when_no_message_is_given(self):
        t = SCRATCH / "transcript_ask.jsonl"
        t.write_text("\n".join(json.dumps(e) for e in [
            {"type": "user", "message": {"content": "build it"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Built. Shall I deploy?"}]}},
        ]), encoding="utf-8")
        self.assertEqual(run_hook("no_permission_asking.py", {"transcript_path": str(t)})["decision"], "block")

    def test_custom_reason_from_config(self):
        out = run_hook("no_permission_asking.py", {"last_assistant_message": "Want me to continue?"},
                       {"permission_reason": "Just do it."})
        self.assertEqual(out["reason"], "Just do it.")

    def test_broken_input_never_breaks_the_turn(self):
        p = subprocess.run([sys.executable, str(HOOKS / "no_permission_asking.py")], input="not json",
                           capture_output=True, text=True, timeout=30)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


class ToolClaims(unittest.TestCase):
    def test_blocks_giving_up_on_a_tool(self):
        for text in ["I don't have email access in this session.",
                     "The browser isn't available here, so I stopped.",
                     "I can't use computer use on this machine."]:
            self.assertTrue(no_false_tool_claims.claims_missing_tool(text), text)

    def test_passes_normal_replies(self):
        for text in ["I sent the email and checked the inbox.",
                     "The calendar shows two meetings tomorrow.",
                     'The log said "browser is not available" before the restart.']:
            self.assertFalse(no_false_tool_claims.claims_missing_tool(text), text)

    def test_routes_come_from_config(self):
        out = run_hook("no_false_tool_claims.py", {"last_assistant_message": "I don't have Gmail access."},
                       {"tool_routes": ["Use the mail script.", "Ask the desktop agent."]})
        self.assertEqual(out["decision"], "block")
        self.assertIn("1) Use the mail script.", out["reason"])
        self.assertIn("2) Ask the desktop agent.", out["reason"])


class ModelGuard(unittest.TestCase):
    CFG = {"model_rules": [
        {"tool": "^Agent$", "field": "model", "allowed": ["opus", "sonnet"]},
        {"tool": "delegate_task$", "field": "target.model", "allowed": ["claude-opus-5-5"],
         "require": {"target.options.fastMode": True}},
    ]}

    def denied(self, tool, tool_input):
        out = run_hook("model_guard.py", {"tool_name": tool, "tool_input": tool_input}, self.CFG)
        return out and out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_agent_without_a_model_is_refused(self):
        self.assertIn("no model named", self.denied("Agent", {"prompt": "do it"}))

    def test_agent_with_an_allowed_model_passes(self):
        self.assertIsNone(self.denied("Agent", {"prompt": "do it", "model": "sonnet"}))

    def test_wrong_model_is_refused(self):
        self.assertIn("not allowed", self.denied("Agent", {"model": "haiku"}))

    def test_required_option_in_a_dict(self):
        ok = {"target": {"model": "claude-opus-5-5", "options": {"fastMode": True}}}
        self.assertIsNone(self.denied("mcp__x__delegate_task", ok))
        slow = {"target": {"model": "claude-opus-5-5", "options": {"fastMode": False}}}
        self.assertIn("fastMode", self.denied("mcp__x__delegate_task", slow))

    def test_required_option_in_an_id_value_list(self):
        ok = {"target": {"model": "claude-opus-5-5", "options": [{"id": "fastMode", "value": "true"}]}}
        self.assertIsNone(self.denied("mcp__x__delegate_task", ok))
        missing = {"target": {"model": "claude-opus-5-5", "options": [{"id": "effort", "value": "high"}]}}
        self.assertIn("fastMode", self.denied("mcp__x__delegate_task", missing))

    def test_other_tools_are_left_alone(self):
        self.assertIsNone(self.denied("Bash", {"command": "ls"}))

    def test_no_rules_means_no_effect(self):
        self.assertIsNone(run_hook("model_guard.py", {"tool_name": "Agent", "tool_input": {}}))


class ContextHandoff(unittest.TestCase):
    def transcript(self, name, tokens, compactions=0, mention=False):
        lines = [{"type": "system", "subtype": "compact_boundary"} for _ in range(compactions)]
        if mention:  # a chat that only talks about compaction must not count
            lines.append({"type": "user", "message": {"content": 'the "subtype":"compact_boundary" line'}})
        lines.append({"type": "assistant", "message": {"content": "ok", "usage": {
            "input_tokens": 10, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": tokens - 1010}}})
        path = SCRATCH / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        return path

    def run_for(self, path, session):
        cfg = {"handoff_tokens": 100_000, "ceiling_tokens": 200_000, "repeat_hours": 2,
               "state_dir": str(SCRATCH / "state")}
        out = run_hook("context_handoff.py", {"transcript_path": str(path), "session_id": session}, cfg)
        return out and out["hookSpecificOutput"]["additionalContext"]

    def test_measures_size_and_compactions(self):
        path = self.transcript("measure", 150_000, compactions=2, mention=True)
        size, count, _ = context_handoff.measure(path)
        self.assertEqual((size, count), (150_000, 2))

    def test_quiet_below_the_limit(self):
        self.assertIsNone(self.run_for(self.transcript("small", 50_000), "s-small"))

    def test_over_the_limit_reminds_once_then_waits(self):
        path = self.transcript("big", 120_000)
        self.assertIn("about 120K tokens", self.run_for(path, "s-big"))
        self.assertIsNone(self.run_for(path, "s-big"))  # within repeat_hours

    def test_over_the_ceiling_reminds_every_prompt(self):
        path = self.transcript("huge", 250_000)
        for _ in range(2):
            self.assertIn("past the ceiling", self.run_for(path, "s-huge"))

    def test_a_new_compaction_triggers_a_note(self):
        path = self.transcript("compact", 30_000, compactions=1)
        self.assertIsNone(self.run_for(path, "s-compact"))  # first look only records the count
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "system", "subtype": "compact_boundary"}) + "\n")
        self.assertIn("compacted 1 more time", self.run_for(path, "s-compact"))

    def test_decide_repeats_after_the_wait(self):
        state, now = {}, time.time()
        self.assertTrue(context_handoff.decide(state, 120_000, 0, now, 100_000, 200_000, 3600)[0])
        self.assertFalse(context_handoff.decide(state, 120_000, 0, now + 60, 100_000, 200_000, 3600)[0])
        self.assertTrue(context_handoff.decide(state, 120_000, 0, now + 3601, 100_000, 200_000, 3600)[0])


if __name__ == "__main__":
    unittest.main()
