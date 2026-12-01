# agent-guardrails

Rules for AI coding agents, enforced in code instead of just written down.

I build my trading software by directing AI coding agents (Claude Code and Codex). Since October 2026 they've made about 3,000 commits for me. I learned that a written rule like "don't stop to ask permission for work I already asked for" works most of the time, and "most of the time" isn't good enough when agents run all day. So each rule that kept getting broken became a small [Claude Code hook](https://docs.anthropic.com/en/docs/claude-code/hooks). A hook is a script that runs at a fixed moment, checks what the agent is doing and sends it back when it breaks the rule.

These are the hooks I run every day, with my personal settings moved into a config file.

**The full method is in [PLAYBOOK.md](PLAYBOOK.md):** how one person runs AI agents across three projects, the rules, and the failures that produced each one.

## The guardrails

| Hook | When it runs | The habit it stops | What it does instead |
|---|---|---|---|
| [`no_permission_asking.py`](hooks/no_permission_asking.py) | Agent is about to stop | Ending with "Want me to…?" about work it was already given, then sitting idle | Sends it back to do the work. Real decisions still pass if asked as lettered options (A/B/C). |
| [`no_false_tool_claims.py`](hooks/no_false_tool_claims.py) | Agent is about to stop | "I don't have email/browser access" when the tool just hadn't loaded yet | Sends it back with your list of routes to try |
| [`model_guard.py`](hooks/model_guard.py) | Before a tool call | Starting helper agents without naming a model, so they quietly inherit one | Refuses the call until the model and required settings are spelled out |
| [`context_handoff.py`](hooks/context_handoff.py) | When you send a prompt | Long chats getting slow, costly and compacted without anyone noticing | Adds one note telling the agent to finish its step, write a handoff and move to a fresh chat |

Plus one safety net for running many agents at once:

| Tool | What it does |
|---|---|
| [`tools/git-mirror-backup`](tools/git-mirror-backup) | Backs up every local repository and every agent branch to private GitHub every 30 minutes, without touching the repositories. It refuses non-private destinations and secret-looking files, and never deletes anything. |

## Design rules for the hooks

- **Never break the agent's turn.** Any error, bad input or missing file means the hook stays silent and exits cleanly.
- **Send back once per turn.** Stop hooks respect `stop_hook_active`, so an agent can never get stuck in a loop.
- **Quotes and code don't count.** Text in quotes, backticks or code blocks is ignored, so an agent can talk *about* a phrase without being blocked for it.
- **Leave a way out for real decisions.** The permission hook lets a lettered decision card through, because some questions really are the user's to answer.
- **Read sizes, not content.** The handoff hook reads token counts from the transcript, never message text.
- **Standard library only.** Python 3.9+, nothing to install.

## Setup

1. Copy `config.example.json` to `config.json` and edit it: your tool routes, which models helpers may use, and your handoff size. You can also point `AGENT_GUARDRAILS_CONFIG` at a config file somewhere else.
2. Add the hooks to your Claude Code settings (`~/.claude/settings.json` or the project's `.claude/settings.json`). See [`settings.example.json`](settings.example.json) and change `/path/to/agent-guardrails`.
3. Try a hook on a saved reply before trusting it:

```bash
python hooks/no_permission_asking.py --check my_reply.txt    # BLOCK or PASS
python hooks/model_guard.py --check hook_input.json
```

## Tests

```bash
python -m unittest discover tests                      # the hooks, run as real processes
python tools/git-mirror-backup/test_git_mirror_backup.py
```

Every test runs offline and cleans up after itself.

## License

MIT
