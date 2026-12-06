# What broke, and what styre does about it

Each mechanism in styre was added after a real run failed without it. These are the
failures, with the measurements that came with them. Most came from one personal project
built over 44 phases with a local 27B model. The code comments next to each mechanism repeat
the numbers, so the reason stays with the code.

## Context

On a local model host every token in the context costs prefill time, and it stays for the
rest of the step.

| What happened | What styre does now |
| --- | --- |
| My interactive pi setup, with web tools and a personal `AGENTS.md`, was 47% of every request. | pi runs under styre's own config directory, and `run` refuses to start without one. Fixed overhead per request went from 8,331 to 1,639 tokens. pi 1.0 also loads global skills and MCP servers by itself, so styre passes `--no-skills --no-mcp`. |
| Tool results were 67% of a 60k-token phase, and single reads returned 18,000 characters. | `cap-output.js` limits a `read` to 300 lines and a `bash` call to its first 60 and last 90, with a note on how to get the rest. |
| Reading files was 62% of all command output, and a third of that was a file read a second time. | The `AGENTS.md` block tells the agent to find lines with `grep -n` and read around them with `offset` and `limit`. `evals/interface.py` checks that it does. |
| Reading `docs/decisions.md` was the largest single tool result of a run, about 14,000 tokens in one call. | The agent appends to that file and is told never to read it. No prompt includes it. |
| About 7,500 of 60,000 tokens after 19 steps were thinking from earlier turns, sent again with every request. | `strip-thinking.js` drops earlier thinking before the request leaves pi. |
| Compaction prefilled 48k tokens again, which took 8.5 minutes. On a server without a thinking budget it failed 16 times in one phase, the first two attempts taking 26 minutes each. | styre cancels compaction and restarts a full step from its progress file. |
| One line in a design's preamble said to read `docs/agent-design.md` first. A 2.3 KB phase became a 44 KB context and the model returned nothing. | `styre check` warns when a design names a document the agent would read. |

## Restarting a step

| What happened | What styre does now |
| --- | --- |
| A restarted agent had never written its progress file and spent 80 minutes reading the tree again. | Before a restart, the stopped step gets one more turn in its own cached session, to write that file and nothing else. |
| Told to write only its progress file, one handoff turn went on coding for 42 tool calls. | styre ends the handoff as soon as the progress file changes. |
| The restart line was 60% of the window, set from one server's slowdown curve. On the server that replaced it, writing speed stayed flat from 40k to 80k tokens. | The line moved to 75%. Every restart costs a fresh process reading its way back in. |
| A limit of three restarts stopped two phases that were making progress, each on exactly its third restart. | A phase keeps restarting while each restart changes the tree or the progress file, and stops at the first that changes neither. Six restarts is only the backstop. |
| A fix round for two lint errors began by searching the design and reading the fixtures again. It knew what failed but not what the phase was. | A fix round gets the phase prompt and the progress file with the failure. Below 50% of the window it resumes the failed step's cached session instead. |

## Verification

| What happened | What styre does now |
| --- | --- |
| styre stopped at the first failing gate command. `ruff` failed a 3-hour phase while mypy, the tests and the build had not run, so each fix round found one more failure. | styre runs every gate command and hands the fix round all failures at once. A whole gate takes about 40 seconds. A fix round is a fresh process. |
| A design told the agent to skip a test on non-macOS. The agent did, and the test guard rejected the phase. | `styre check` flags a design that asks for a skip marker before the run starts. |
| heim-mcp's phase 6 acceptance test held `indexOf("```")`. styre ended the code block there and wrote a 16-line stub of a 146-line test before every gate run, over the builder's repair. The phase stopped after 2 fix rounds, 90/96. | A code block ends only at a fence on a line of its own, as in markdown. |
| The curator's memory was refused 6 times in one benchmark for being 4,043 to 4,513 characters, and one design's memory stopped at phase 2 of 7. The model does not count characters, and most of what it kept was file locations and exports. | The curator keeps only what the tree does not show. styre cuts a memory still over the limit after its retry, from the end of its longest section. |
| The reviewer named a testable finding without a test, so styre only reported it. It was one of the two reference tests the run failed. | The reviewer's prompt says a finding is fixed only with a test. |
| pi loads one context file per directory and takes `AGENTS.md` before `CLAUDE.md`. In a repository with only a `CLAUDE.md`, the `AGENTS.md` styre created hid the project's rules from the builder. Claude Code, run isolated, read neither. Found by reading pi's loader. | A new `AGENTS.md` points at the `CLAUDE.md` beside it, and every role's prompt names the rules file. |
| The agent's decisions log was passed to later phases. Most of each section repeated what the tree showed, and the rest was status the gate had already proved. | The log is written but never sent to an agent. `notes-next.md`, written for the next phase only, is the one channel between phases. |

## Running unattended

| What happened | What styre does now |
| --- | --- |
| The model host rejected a request for memory and returned an empty stream. styre reported "no state file written", and I spent two days reading the agent's contract for the cause. | An all-zero usage block stops the phase with "the model returned an empty response", which points at the host's log. |
| With `PI_CODING_AGENT_DIR` set in a shell profile, a run started by cron or launchd used a stale config. | styre sets the variable itself for every pi process. |
| A run started without a terminal waited out the whole idle timeout before pi did anything. `pi -p` reads a piped stdin to its end before it starts. | styre closes stdin for pi and for gate commands. The first eval trial found this. |
| Claude Code calls loaded my interactive setup. A two-turn call with no tools took 17,497 tokens in where 4,286 were enough, and an answer came back written to my personal style rules. | Every role call passes `--restricted --strict-mcp-config --disable-slash-commands`: no user, project or local settings, no MCP servers, no skills. |
| A gate command started by `styre_gate` has its own process group, so killing pi left it running for up to 900 seconds. On pi 1.8.0, pi also waited for it: styre's kill took 10 seconds and ended in `SIGKILL`. | `styre-tools.js` stops its running gate commands on pi's exit, on `SIGTERM` and `SIGHUP`, and when pi aborts the tool call. Checked in pi 1.0.4 and 1.8.0 against a scripted model: pi exits with 143 at once and the command is gone. |
| In `dontAsk` mode Claude Code denied `Bash` and `Write` to the advisor's patch call. The call answered with no error and the tree was unchanged. Found by a probe on 2026-12-04: no real stall had reached a patch. | The role's tool list is also passed as `--allowedTools`. |
| `commit_phase` ignored `git commit`'s return code. A failing pre-commit hook in the target repository would have printed "✓ committed" with the previous commit's sha. Found by reading the code. | A failed commit stops the phase with git's last line as the reason. |
| A hanging `python` probe inside a phase held a run for 2 hours. | `bash-timeout.js` gives every `bash` call a 600-second limit: pi's bash tool has no default. |
| Ten `pytest` calls in a row each waited out the 600-second limit, 100 minutes of one trene phase (2026-12-06). The builder's own code hung the tests, and every look at it cost 10 minutes. | A `bash` call that names no timeout is stopped after 120 seconds. A named timeout is kept, up to 600. `AGENTS.md` tells the agent not to repeat a command that timed out. |
| Twice in two days a run stopped on "the model returned an empty response". Both times oMLX's memory guard had refused a prompt of 59k and 66k tokens, right after a `bash` call that ran 600 seconds. The sentence was in pi's events and the host's log, not in styre's report. The first time, the cause was guessed wrong (server uptime). | The stop reason quotes the provider's own error text, from `errorMessage` in pi's last message. |
| A resume reused the latest run directory whatever design it had run, and two designs' phases ended up in one run's logs and token counts. | A resume continues the latest run only when that run used the same design file. Otherwise it starts a new run directory and says so. |

## The design

| What happened | What styre does now |
| --- | --- |
| A phase named a new library without an example. Every step spent about 12 `python -c` calls learning its API, and 80% of the phase's output was thinking. | `skills/styre/writing-designs.md` asks for a snippet with every new library. `styre check` flagged it until 2026-12-05: the warning took other names for libraries and scored below the base rate. [`skills/styre/writing-designs.md`](../skills/styre/writing-designs.md) says what a phase must give the agent. |
| Six of seven phases gated in two toolchains, a backend and its UI, peaked at 74k to 116k tokens, past the restart line. | `styre check` names those phases once. The heuristic it replaced flagged 12 phases, of which 6 ran large. |
| A warning for large phases, by prompt size or number of criteria, flagged 5 phases. None of them went badly. | The warning was deleted. [`evals/advisories.py`](../evals/advisories.py) scores every warning against the run history. |
| `styre plan` refuses a planned design that adds a warning. On heim-mcp it refused a finished plan (a $4.87 list-price call, 32% of the 5-hour limit) because one bullet's "read only", about `src/index.ts`, sat within 160 characters of `README.md` in the bullet above. | The reading verb must sit in the paragraph or list item that names the document. Acceptance-test code is left out of the check: it reads files when the gate runs. Two more plans were refused for pointing phases at `README.md` line ranges on purpose, so a new warning no longer refuses a plan: `styre plan` prints it, and the planner prompt says to quote a document's lines in the phase. |
| The M4 plan's acceptance files carried a Windows `skipif` marker, copied from the repository's own end-to-end tests. styre stages an acceptance file before the test guard runs, so phases 2 to 4 could never have been committed; the director removed the markers by hand before the run. | `styre plan` refuses an acceptance file with a skip or xfail marker, so the planner gets its one retry, and the planner prompt says why. |

## Evaluating it

- The first full eval run scored 29 of 30. The one failure was in the check: it read
  `cat > docs/decisions.md <<'EOF'` as reading `tax.py`, because the heredoc mentioned the
  file. Before a failure counts against the model, look at the check.
- Every interface scenario now passes 5 of 5 on the model I use. That catches regressions
  in styre's prompts and tools, but it cannot tell two models apart.
- The warnings were written from the same runs they are scored on. A good score shows a
  warning describes its own history. A bad score even in-sample is the signal worth acting on.
- The benchmark first cloned each run inside its results folder. Stuck on a rounding rule,
  a builder grepped upward, found an earlier run's `docs/decisions.md` for the same design
  and used its answer: that design's score (99 of 106 against 75) could not be counted. pi
  has no sandbox, so a run must have no path that leads to other runs or the held-out suite:
  `bench.py` now builds in a temporary directory and keeps only a git bundle and `.styre/`.

## What was built and removed

styre once had an automatic Claude review of each run, Claude as an escape hatch for a stuck
phase, a check of the design against the repository, a web viewer and hidden held-out tests.
All of them were removed. The first four put judgement into a tool whose job is to run, gate
and commit. The held-out tests were more complexity than they were worth. Judgement now
belongs to the director, as [`skills/styre/DIRECTOR.md`](../skills/styre/DIRECTOR.md) sets out.
