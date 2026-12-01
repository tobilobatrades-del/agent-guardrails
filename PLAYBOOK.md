# How I run AI coding agents

I'm one person building three trading apps: a charting platform, a trade-execution app and a research system. Since October 2026, AI coding agents have made about 3,000 commits across them for me. I don't write most of the code. I set goals, make the decisions that are mine to make, and run a system that keeps the agents productive and honest.

This is that system. Every rule here exists because something went wrong without it.

---

## 1. One lead per project, and nobody interrupts it

- **Each project has one lead agent that owns the outcome.** It plans, builds, checks and reports. It can start helper agents, but it stays responsible for what they return.
- **A separate "dashboard" chat is where I talk.** I ask "where are we?" and give decisions there. The dashboard writes my decisions to a file in the project. The lead reads that file between steps and keeps a short `STATUS.md`: state, what changed, what was measured, what's next, and what's waiting on me.
- **The two chats never message each other.** They talk through files. The lead never gets pulled off a task to answer me, and nothing I decide gets lost in chat history.

## 2. Helpers get a brief, not a chat dump

A helper starts with no memory of the conversation, so the brief is everything:

- the goal and the check that proves it's done
- the files that matter
- what it may and may not do (a helper never gets more authority than its lead)
- when to stop

**"Done" from a helper is not proof.** The lead checks the evidence the helper returns before believing it.

## 3. Pick models by the job, and use two for hard problems

- **Everyday work:** one fast, strong model for planning, building and reviewing.
- **Hard problems** (a tough bug, a design call): two helpers from different AI labs work on the same brief side by side. Their blind spots are different. The lead compares both answers and checks the evidence before acting.
- **Every helper names its model.** Without that, helpers quietly inherited whatever was running. Now [a hook](hooks/model_guard.py) refuses the call.

## 4. Verify the real result, not a report about it

Before starting, the agent names the check that proves the outcome. Then it makes the change, runs the check and looks at the actual result.

> **What went wrong:** an agent reported "nothing posted" after preparing a social media reply for my review. The reply had actually gone out. Since then, nothing is reported as done or not done without checking the live result.

Tests, mocks and screenshots prove only what they cover. "Done" means the result reached my real copy, not a branch.

## 5. Simplest path first, with a timer on getting stuck

> **What went wrong:** on my trade-execution app, an agent spent about 8 hours building layers of sealed local history that the first demo trade didn't need. Then it spent most of a day adding diagnostics and recovery layers while real practice trades sat open.

The rules that came out of it:

- **Ask the authoritative source first.** If the broker, platform or API can already answer the question, read it instead of building something to work it out.
- **After about two hours, or three fix-and-review rounds on one step, stop and write: "Is the plan wrong? Simpler path: …"** Then switch, unless a real safety guard needs the harder route.
- **Before building a new integration, write a half-page design note:** the source of truth, the simplest end-to-end version, and which existing safety guards it reuses. A fresh agent checks the note before any code is written.

## 6. Turn repeated failures into code

When the same mistake happens twice, I don't write a stronger reminder. I add a block, in this order of preference:

1. **Code structure** that makes the mistake impossible
2. **Automated checks:** types, tests, [hooks](hooks/)
3. **A short written rule**, only when the first two don't fit

Every hook in this repo started as a written rule that agents kept breaking. For example, agents kept ending their turn with "Want me to…?" about work I'd already asked for, then sitting idle. Now [a hook](hooks/no_permission_asking.py) sends them back to work. It even caught the agent that helped me publish this repo.

## 7. Keep going, and ask well when it's really my call

- **A step the agent has decided on is something to run, not to announce.** It acts within its authority and logs what it chose.
- **It stops only for** something hard to undo, a real change of scope, or something only I can give: a decision, a sign-in, money.
- **When it does ask, it sends a decision card:** one real example from the project, lettered options (A, B, C) with what each would change, and its own pick. I answer with one letter.
- **Every task gets a finish time** as a clock time, plus what could move it. If it slips, the agent says so and why.
- **A real blocker gets one email** saying what's blocked, why, and the decision card, and the agent keeps doing other useful work.

## 8. Hard lines around money

Some of my software places real trades, so some rules never bend:

- **Agents only touch paper and practice accounts.** Real accounts belong to me alone.
- **Never resend an order whose result is uncertain.** Read the broker first. If it's still unclear, stay locked and tell me.
- **The broker's records are the truth.** Local records only keep what was sent, so the two can be matched.
- **Any change touching orders, money or shared state gets one independent review** from a fresh agent, with three rounds at most. A rare lost reply or duplicate order is never "just a nit".

## 9. Discipline about disk, data and leftovers

> **What went wrong:** a test suite created a fresh browser profile on every run. About 900 of them filled roughly 500 GB of my main drive before anyone noticed.

- **One home per kind of data**, listed in a map file. No new top-level folders, no per-run copies.
- **Tests reuse a few fixed scratch folders** and check that cleanup really happened.
- **A disk guard** checks every 30 minutes for falling free space or folders that aren't in the map, and emails me once per problem.
- **Agents close every browser and helper process they start** before handing back.

## 10. Long chats hand off before they degrade

Every step rereads the whole chat, so long chats get slow and expensive. Once the tool compacts them, detail gets lost quietly. Past a size limit, [a hook](hooks/context_handoff.py) tells the agent to finish its step, write a `HANDOFF.md`, commit, and start a fresh chat itself pointed at that file.

## 11. UI gets better by blind comparison

Agents are bad at judging their own screens. So:

1. Screenshot the screen first, with real data, at the sizes really used.
2. Fix the worst problems on a short checklist: one obvious main thing, consistent spacing, readable text, nothing cut off, intentional empty and error states, one small set of colors and type sizes.
3. A fresh agent sees **only the before and after screenshots** (no code, no reasoning) and picks the better one.
4. Keep the change only if it wins. Stop at a fixed number of rounds.

## 12. Safety nets that run on their own

- **Tests run after every commit** an agent makes, in the background, and the next commit prints the result.
- **[Private backups](tools/git-mirror-backup)** of every repository and every agent branch, every 30 minutes.
- **Commits stay small and say what now works**, for example `fix(orders): a lost reply no longer re-sends the entry`. A commit is not acceptance, and not a release.

---

## Start with your own version

1. Write your rules in plain language in your agent's instruction file (`CLAUDE.md` or `AGENTS.md`). Number them, so hooks and reviews can point to them.
2. Wait to see which rule gets broken twice. Then turn that one into a hook. [`hooks/`](hooks/) has four to start from.
3. Give every project a lead, a status file and a decisions file before giving it more agents.
