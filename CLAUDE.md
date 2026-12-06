# styre

An unattended phase orchestrator for the pi coding agent (`@earendil-works/pi-coding-agent`).

Point it at a design document split into phases. It runs one fresh pi process per phase,
serially, unattended. When it ends there is one git commit per phase and logs showing
what happened.

## Goal and scope

Get a design built overnight by a local model, with a frontier model making the few
decisions that need judgement at fixed points. styre is being migrated to v2 in place
(`docs/v2.md`, milestones M0–M6); this file states the rules for both halves while the
migration runs.

- **The local model does the work.** Qwen4-35B-A3B, through pi, builds; later also the
  librarian and the curator, as single completions against the local endpoint.
- **The frontier model works around the loop, never inside it.** Claude, as `claude -p`
  runs styre starts, plans before a run, unblocks a stalled task and reviews a finished
  milestone. Every call has a role, a typed input, a typed output checked against a schema,
  and a timeline line with tokens in and out and its time. Nothing in the edit, run and fix
  loop waits on Claude.
- **The checks decide what is committed.** styre runs the full checks itself before every
  commit, and never commits on red. Under v2 the builder is taken to act in good faith, so
  the checks are its feedback, and test changes are a metric in every report; until the v2
  executor replaces it, v1's test guard stays a stop (M3 kept v1's executor).
- **The person approves before and reviews after**: the design or plan before a run,
  anything live (merging, installing, deleting data, publishing), and the result.

`summarize` and the timeline are how a run is read; there is no viewer.

## Files

| File | What it is |
| --- | --- |
| `styre/cli.py` | The `design` and `simplify` (open interactive `claude` on `/styre-design` and `/styre-simplify`), `check`, `plan`, `run` and `summarize` subcommands; the `styre` console script. |
| `styre/claude.py` | `claude.call()` for frontier calls with a role, a JSON schema, tools and a timeline line; the settings load. |
| `styre/advisor.py` | The advisor's call and its checks: `advise()` asks the advisor for one advice (action, reason, text) for a stalled phase, `check` judges the answer, `patch` has the advisor edit the code itself; the `Stall` bundle the runner fills. |
| `styre/local.py` | One completion against the builder's own model through the OpenAI-compatible endpoint styre's pi config names; `endpoint()` and `complete()`. |
| `styre/curator.py` | The curator: after a green gate, distils the phase's notes and new decisions lines into `docs/memory.md` (4,000 characters at most; a longer answer is cut, ADR 0023). |
| `styre/reviewer.py` | The reviewer's call and its proof: reads a finished run once and names its findings; `prove` runs a finding's test on the finished tree; `fix_phase` builds the fix phase from the proven ones. |
| `styre/settings.py` | The `styre.json` load: the frontier command and its timeout. |
| `styre/planner.py` | `planner.problems()`: the check that the planned design kept every line, gate and criteria list of the brief, and put no skip marker in an acceptance test; `PLAN_SCHEMA`. |
| `tests/fake_claude.py` | Test double for `claude`, installed on `PATH` like `fake_pi.py`. |
| `styre/config.py` | Constants (`PI`, `PI_CONFIG_DIR`, `WORK`, `DECISIONS`, `AGENTS`, `EXCLUDES`, the context fractions), `context_window()`, and the `RunOptions` bundle. |
| `styre/design.py` | Parsing a design into `Phase` objects; `phase_context()`; `validate()` (errors) and `advisories()` (warnings); the `check` rendering. |
| `styre/prompts.py` | The phase prompt, the fix-round prompts (fresh and resumed), the handoff and the relay prompt. |
| `styre/agents.py` | `AGENTS_BODY`, the block written into the target repo's `AGENTS.md`. |
| `styre/acceptance.py` | `write()` — writes a phase's acceptance files from the design into the tree, at phase start and before every gate run; returns the paths it restored. |
| `styre/preflight.py` | `preflight()`: the environment checks, the run branch, the `AGENTS.md` block, and which run directory a run writes into. |
| `styre/phase.py` | One phase to a verdict: the `Ctx` bundle, `run_phase` (builder, fix rounds, relays), `commit_phase`, `PhaseResult`. |
| `styre/stall.py` | `run_with_advice`: a phase with the advisor on a stall, and each of its four actions carried out. |
| `styre/runner.py` | `orchestrate`: every phase from `--from-phase` on, then the review and its fix phase. |
| `styre/process.py` | `run()` for gates and git, `stream_pi()` for the agent (tracks context, stops at a turn end past `relay_at`), the idle watchdog, `kill_tree()`. |
| `styre/guard.py` | `verify()` — the gate — and `test_tampering()`. |
| `styre/gitops.py` | Every git call. |
| `styre/rundir.py` | The per-run directory `.styre/runs/<id>/`: paths, `latest.txt`, collecting the agent's files. |
| `styre/state.py` | Reading and judging `phaseN.state.json`. |
| `styre/timeline.py` | The append-and-flush writer behind `<run>/timeline.jsonl`. |
| `styre/summarize.py` | Reading a run back off disk: `summarize`, and the report `run` prints as it ends. |
| `styre/pi_extensions/` | Passed to every pi process with `--extension`: `bash-timeout.js`, `cap-output.js`, `no-compaction.js`, `strip-thinking.js`, and `styre-tools.js` (the agent's `styre_gate`, `styre_progress`, `styre_finish`). |
| `skills/styre/SKILL.md` | The Claude Code skill (`/styre`): the director's loop. |
| `skills/styre-design/SKILL.md` | The Claude Code skill (`/styre-design`): grilling the owner while writing `GLOSSARY.md` and `docs/adr/`, then the design built from them, simplified and checked, up to approval. |
| `skills/styre-simplify/SKILL.md` | The Claude Code skill (`/styre-simplify`): challenging a design for 80/20 cuts and putting each to the owner. |
| `skills/styre/DIRECTOR.md` | How a person and an interactive assistant work with styre: five rules. |
| `skills/styre/writing-designs.md` | How to shape a design before a run. For the author — never named in a design (`advisories()` flags it). |
| `GLOSSARY.md` | The project's terms, written while the design is grilled. |
| `docs/adr/` | The decision records behind the design — the hard trade-offs, one short file each. |
| `docs/` | `architecture.md` (how the parts fit, with diagrams) and `lessons.md` (each failure that shaped styre, with its numbers): update both when a mechanism changes. `v2.md`: the v2 plan, its milestones and M0's results. `*-design.md`: the designs styre was built from. |
| `evals/` | Development evals, not runtime: `interface.py` (does the model follow the contract, against real pi) `advisories.py` (do `check`'s warnings predict trouble, over a repo's run history), `bench.py` and `bench_report.py` (run benchmark designs end to end and report the scores) and `probe.py` (a model server's raw prefill, decode and batching speed). |
| `TODO.md` | What is left and what is parked. |
| `tests/` | pytest. `fake_pi.py` is installed on `PATH` as `pi`, so the whole loop runs without a model; `fake_claude.py` does the same for `claude`. `tests/fixtures/` holds real captured pi and claude output: write parsers against these, not assumptions. |

## Where it runs

From the root of the *target* git repository: styre switches branches and commits there, and
writes `AGENTS.md` and `.styre/` into the directory it starts in. `run` and `check` refuse a
subdirectory.

## Design file format

Any preamble, then one block per phase:

````markdown
## Phase 1: Title
What to build.

### Exit criteria
- a statement the agent must make true

### Gate
```
uv sync --locked
uv run pytest -q
```
````

Exit criteria are prose for the agent; the **gate** is what styre enforces. A phase without
either is a hard error. `skills/styre/writing-designs.md` is the shape: how big a phase may be, and where
to cut one so its gate is green on its own work.

## What happens per phase

0. **Preflight**, once: the design parses, `pi` is on PATH, styre's pi config exists, the tree
   is clean, and the run switches to `styre/<design-name>` — an existing run branch is
   checked out, never reset (`--reset-branch` is the explicit, destructive opt-in). The styre
   block is written into `AGENTS.md`, which pi loads into every run: standing rules live
   there, only phase-specific material goes in the prompt.
1. The prompt: the design's preamble, an index of phase titles, this phase's section in full,
   the previous phase's `notes-next.md`, its criteria and gate. Not `docs/decisions.md`.
2. A fresh pi process (`pi -p --mode json --no-skills --no-mcp`, the constant `PI`, plus session, name, extension
   and prompt-file flags), under `--timeout`: seconds of **silence**, not of runtime. Raw events
   go to `logs/phaseN.events.jsonl`, a readable rendering to `logs/phaseN.log`.
3. An all-zero usage block on pi's last message stops the phase with "the model returned an
   empty response" — a provider refusing a request looks exactly like an agent ignoring its
   contract otherwise.
4. The agent appends to `docs/decisions.md`, overwrites `.styre/notes-next.md` and calls
   `styre_finish`, which refuses `DONE` unless its last `styre_gate` passed. styre moves both
   files into the run directory.
5. styre runs the gate itself (`--gate-timeout` per command), then the test-tampering guard
   over the staged diff: added skip/xfail markers or a net loss of test functions fail the
   phase (`--allow-test-changes` turns it off).
6. A failure becomes a fix round, up to `--retries`: the whole gate's failures at once, with
   the phase prompt and the progress file — or, when the failed step ended small, resumed in
   its own still-cached session.
7. Green and a non-empty diff → one commit titled with the phase. Before the commit, the
   curator (`styre/curator.py`) updates `docs/memory.md` from the phase's notes and its new
   decisions lines, and the new memory goes into the same commit. Otherwise the stall goes
   to the advisor (`styre/advisor.py`), which answers with one action: `amend` adds text to
   the phase's prompt and runs the phase again, `split` replaces it, in this run only, with
   2–3 smaller phases, `patch` has the advisor edit the code, after which styre gates and
   commits it (the commit carries `Styre-Advisor: patch`), or `stop` ends the run with the
   advisor's reason. A host failure (pi exited non-zero or went silent, an empty response)
   stops the run as it always has: the work stays uncommitted, and `--from-phase N` resumes
   in the same run directory when the design is the same.
8. After the last design phase commits, the reviewer (`styre/reviewer.py`) reads the
   finished run once and names its findings; a finding whose test fails on the finished
   tree is proven, and the proven ones are fixed by one fix phase at the end of the run —
   the fix phase's own stop is the run's stop, and there is no second review. A run that
   stopped earlier is not reviewed.

## Keeping a phase's context small

On a local host every token costs prefill and stays for the rest of the phase. Three rules:
keep tokens out at the source; never rewrite history (it invalidates the prompt cache); when a
step fills up, restart it from a file, not a summary.

| Mechanism | What it does |
| --- | --- |
| `cap-output.js` | a `read` returns at most 300 lines, a `bash` its first 60 and last 90, with a note on how to get the rest |
| `no-compaction.js` | cancels pi's compaction, which on a local host is the most expensive thing a phase can do |
| `strip-thinking.js` | drops earlier thinking from every request |
| `bash-timeout.js` | a `bash` call that names no timeout is stopped after 120 seconds; a named timeout is at most 600 |
| Progress file | the agent keeps `.styre/progress.md` (Done / Now / Next / Learned) as it goes; handed to every fix round and relay, archived as `phaseN.progress.md` |
| Relay | past `RELAY_FRACTION` (0.75) of the model's `contextWindow`, the step is stopped at a turn end, writes its progress file in one handoff turn, and continues in a fresh process. A fresh start that changes neither the tree nor the progress file stops the phase; `MAX_RELAYS` is the backstop |
| Resumed fix round | below `RESUME_FRACTION` (0.5), a fix round continues the failed step's cached session |

The fractions come from `contextWindow` in styre's pi config; a config naming no default model
switches relay and resume off.

## pi runs under styre's own config

Every pi process gets `PI_CODING_AGENT_DIR=~/.config/pi/styre` (`config.PI_CONFIG_DIR`), and
preflight refuses to start without its `models.json`. An unattended run must not inherit an
interactive setup: once, 47% of a phase's context was another setup's tool schemas and rules.
Keep it lean — `models.json`, `auth.json`, a `settings.json` with no packages, no `AGENTS.md`.
pi 1.0 finds global skills and starts MCP regardless, so `PI` passes `--no-skills --no-mcp`.
pi loads one context file per directory, `AGENTS.md` before `CLAUDE.md`: a new `AGENTS.md`
points at a `CLAUDE.md` beside it, and every frontier role's prompt names the same file
(`prompts.RULES`).
Gate commands and git keep the inherited environment.

Claude Code gets the same rule. `claude.call()` passes `--restricted --strict-mcp-config
--disable-slash-commands` (`claude.ISOLATION`), so a role call reads no user, project or
local settings, hooks, skills or MCP servers: measured 2026-12-04, they were 75% of a
call's tokens in. The role's tool list is also its `--allowedTools`, because `dontAsk`
denies every tool no rule allows.

## State on disk (in the target repo)

```
.styre/
  latest.txt              the most recently opened run (a file, not a symlink: Windows)
  progress.md, phaseN.state.json, notes-next.md   the agent's drop box, archived per run
  runs/<YYYYmmdd-HHMMSS>/
    phaseN.prompt.md, phaseN.fixR.md     the prompts
    phaseN.state.json, phaseN.notes-next.md, phaseN.progress.md
    logs/phaseN.log, logs/phaseN.events.jsonl
    sessions/phaseN/...   pi's own sessions
    timeline.jsonl        what styre did and when, measured, never the agent's account
    summary.md            the report, written when the run ends and by `styre summarize`
docs/decisions.md         append-only, committed; written by the agent, never read back to one
docs/memory.md            the curator's memory (4,000 characters at most), committed per phase; read by every later phase
AGENTS.md                 committed; only the styre block is managed
```

## Decisions that are settled — ask before reopening

- **Models only at fixed points, through runners.** styre calls a model only through a role
  runner: pi for the builder, `claude -p` for the planner, advisor and reviewer, and the
  local OpenAI-compatible endpoint (stdlib `urllib`) for single completions. Each runner has
  the same process rules: idle timeout, process-group kill, closed stdin, and a stop when a
  call returns no result or the wrong shape after one retry. No role is added without a
  milestone that names it. (Replaces "no judgement in styre", 2026-10-03; reopened for v2 on
  2026-10-25. What was removed then — Claude as an ad-hoc escape hatch and an automatic
  review with no typed output — stays removed: the v2 roles are scheduled, typed and logged.)
- **Until a role exists, its judgement is the director's** (`skills/styre/DIRECTOR.md`):
  since M4, the advisor decides what a stall needs. Since M5 the reviewer reviews a
  finished run — read-only, once, with the proven findings fixed by one fix phase — and the
  director reads that `## Review` section of `summary.md` before reviewing what it did not
  cover.
- **Never commit on red.** styre runs the checks itself before every commit, whatever the
  agent says. The checks are not complexity to trim. The test guard is a stop until the v2
  executor replaces it, then a metric (said-done-on-red and test-removal rates) in every
  report. M3 kept v1's executor, so the stop holds.
- **One commit per phase**, no tags: the commit is the rollback point.
- **Serial, one fresh pi process per phase.** State lives in files and git, not in context —
  within a phase too: a step that outgrows its budget continues from its progress file.
- **Handoff state is split by lifetime**: decisions permanent and committed, notes one
  phase, progress one phase's steps, status machine-readable. Nothing inventories the repo.
- **The decisions log is written but never transmitted whole.** It is the agent's ungated
  self-report. From M5 the curator reads a phase's new section, with its `notes-next.md`, and
  distils both into `docs/memory.md` (4,000 characters at most), which every later phase
  reads. No prompt includes the log itself. `notes-next.md` stays the phase-to-phase channel.
  (Reopened 2026-11-06 by the owner; `docs/adr/0022`.)
- **The timeout is idle time, not a deadline**: a hung pi process stalls a whole run, a
  long productive phase must not be killed.
- **The agent reports through tools** (`styre-tools.js`) writing the same `.styre/` files;
  styre still runs the gate itself, and only that run decides.
- **The pi invocation is fixed**: no `--pi-cmd`, no `--model`. pi's own settings, in styre's
  config directory, pick the model. From M2, `styre.json` names the Claude Code command
  with its flags; a design never names a model.
- **One report per run**, `summary.md`, computed from the timeline.
- **Cross-platform**: pathlib, no POSIX-only shell syntax inside the package.

Parked, ask before adding: held-out tests at runtime (they live in the benchmark), spend
budgets, a placeholder scan, run notifications, a queue of designs (the director chains
runs), a web viewer. Parallel attempts: M0 measured 1.12x total decode for two concurrent
requests on Splash (2026-10-25); oMLX 0.8.5 with Qwen4-35B-A3B measured 1.14x for two and
1.38x for four (2026-12-04), so not on this host; re-measure on another setup first.

## Keep it simple

The plainest thing that works. No knob with one sensible value, no abstraction with one
caller, no feature nobody asked for; prefer deleting code to adding a flag that guards it.
Stdlib only at runtime. When simplicity and a safety rule conflict, safety wins.

## Working on this code

- One module, one job; a new concern gets a module, not more `phase.py`.
- Tests: `uv run --with pytest python -m pytest -q`. The end-to-end tests drive the real loop
  against `tests/fake_pi.py`; add a case for anything new. Extension tests need `node`.
- Lint: `uvx ruff check .`. Types: `uv sync`, then `uvx ty check` (settings: `[tool.ty]` in
  `pyproject.toml`); give a new function a return type. Python 3.9+:
  `uv run --isolated --python 3.9 --with pytest python -m pytest -q`.
- pi is available — get real data from it, and capture new fixtures into `tests/fixtures/`.
- A release: bump `__version__`, suite, ruff and ty green, `uv build`, `uvx twine check dist/*`,
  the wheel holds `styre/pi_extensions/*.js` (`unzip -l dist/*.whl`), `uvx twine upload dist/*`.

## Safety

pi has no sandbox and runs commands without asking. Run in an ordinary clone of the target
repo, with only the credentials the job needs. On a timeout the whole process group is
killed, so tool children do not hold ports and locks into the next phase.
