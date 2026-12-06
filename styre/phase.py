"""The phase loop: one phase to a verdict.

A phase is a sequence of fresh pi processes: the builder, then fix rounds after a red gate,
with relays when a step outgrows its context. The agent's claim of success is never
trusted: after it stops, styre runs the gate itself and inspects the staged diff. Nothing
is committed on a red gate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from styre import curator, local
from styre.acceptance import write as write_acceptance
from styre.config import (
    DECISIONS,
    MAX_RELAYS,
    PI,
    PI_EXTENSIONS,
    RELAY_FRACTION,
    RESUME_FRACTION,
    RunOptions,
    context_window,
)
from styre.design import Phase, parse_phases, phase_context
from styre.gitops import (
    commit,
    has_staged_changes,
    head_sha,
    stage_all,
    staged_added_lines,
    work_tree_id,
)
from styre.guard import verify
from styre.process import RELAY_RC, stream_pi
from styre.prompts import (
    advice_prompt,
    build_prompt,
    fix_prompt,
    handoff_prompt,
    relay_prompt,
    resumed_fix_prompt,
)
from styre.rundir import (
    RunDir,
    archive_progress,
    clear_inbox,
    clear_progress,
    collect,
    newest_session,
    read_progress,
    start_phase_tools,
)
from styre.state import read_state, state_problem
from styre.summarize import final_usage, provider_error
from styre.timeline import Timeline


@dataclass
class PhaseResult:
    """The verdict of one attempt of a phase: why it stopped, whether the stop was the
    builder's work (a stall the advisor may take up) or the model host's, the gate's last
    full report, and the counters the next attempt continues from."""

    reason: str | None   # None: committed
    stall: bool          # True for the five stall kinds, False for a host failure
    gate_report: str     # the last gate failure's full report, or ""
    rounds: int          # fix rounds used, counted over every attempt of the phase
    relays: int          # relays used, counted over every attempt of the phase


@dataclass
class Ctx:
    """Everything the phase loop threads through: what is being run, where, and how.

    Built once in `orchestrate()` and passed down whole, so a function that needs the run
    directory, the options and the timeline takes one argument rather than six.
    """

    design_path: str
    opts: RunOptions
    run: RunDir
    tl: Timeline
    text: str = field(default="", init=False)
    phases: list = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.text = Path(self.design_path).read_text(encoding="utf-8")
        self.phases = parse_phases(self.text)

    def phase(self, n) -> Phase:
        return self.phases[n - 1]

    def context(self, n) -> str:
        """The design excerpt phase n's prompt gets."""
        return phase_context(self.text, self.phases, n)


def empty_response(events) -> bool:
    """True when pi's last message came back with nothing at all: no input, no output.

    This is not the agent failing to follow its contract, it is the provider refusing or
    dropping the request, and the two look identical from here — pi ends the turn and exits
    0 either way. Measured on 2026-09-22: the model host rejected a prefill for memory
    ("predicted peak would exceed prefill safety cap 37.8GB") and returned an empty stream.
    styre reported "no state file written", which sent a human reading the agent's contract
    for two days when the answer was in the model server's log on another machine.
    """
    usage = final_usage(events)
    return bool(usage) and not any(usage.get(k) for k in ("input", "output", "totalTokens"))


def pi_command(run, n, step, prompts, session=None) -> list[str]:
    """The pi invocation for one step: the constant PI, where its session lives, the step's
    name, styre's own extensions, and the prompt files, in order.

    `session` resumes that session file (a small fix round); otherwise pi starts a new one in
    the phase's session directory. pi saves every print-mode run as a session, and pointed at
    the run directory each step's transcript lands beside that run's logs.
    """
    sessions = run.sessions(n)
    sessions.mkdir(parents=True, exist_ok=True)
    where = ["--session", Path(session).as_posix()] if session else ["--session-dir", sessions.as_posix()]
    extensions = [arg for path in PI_EXTENSIONS for arg in ("--extension", path.as_posix())]
    files = [f"@{Path(f).as_posix()}" for f in prompts]
    ask = ("Follow the instructions in the attached file." if len(files) == 1 else
           "Follow the instructions in the attached files; the last one says what to do now.")
    return PI + where + ["--name", f"{run.id} phase {n} {step}"] + extensions + files + [ask]


def context_budget() -> tuple[int | None, int | None]:
    """(relay_at, resume_below) in tokens, from the contextWindow of the model styre's pi config
    uses; (None, None) when it names none, which switches both off."""
    window = context_window()
    if not isinstance(window, int) or window <= 0:
        return None, None
    return int(window * RELAY_FRACTION), int(window * RESUME_FRACTION)


def handoff(ctx, n, step, k, context, relay_at) -> None:
    """Before a relay: resume the stopped step's session for one turn that only writes the
    progress file. The step was stopped between two turns, so the conversation is whole and
    still cached; the fresh process then starts from what this one knew. A handoff that fails
    costs nothing but itself — the relay goes ahead with whatever progress file there is."""
    run, opts, tl = ctx.run, ctx.opts, ctx.tl
    session = newest_session(run, n)
    if session is None:
        return
    prompt = run.handoff(n, k)
    prompt.write_text(handoff_prompt(context, relay_at), encoding="utf-8")
    name = f"{step} handoff"
    before = read_progress()
    with tl.span("pi", phase=n, step=name) as end:
        end["rc"] = stream_pi(pi_command(run, n, name, [prompt], session),
                              timeout=opts.timeout or None, log=run.log(n), events=run.events(n),
                              quiet=opts.quiet, done_when=lambda: read_progress() != before)
        end["handoff"] = True
    clear_inbox(n)  # a handoff finishes nothing: a state file written here is not the phase's
    archive_progress(run, n)


def run_phase(ctx, n, advice=None, after=None, part=None, part_count=None) -> PhaseResult:
    """Run one phase to a verdict, committing it if everything passes. Returns the
    `PhaseResult`.

    `advice` (the advisor's text) and `after` (the stalled attempt's `PhaseResult`) make
    this the amended attempt: it starts on the tree as the stalled attempt left it, with the
    advice added to the phase's prompt, and its fix-round and relay numbers continue where
    `after` stopped, so `phase1.fix3.md` follows `phase1.fix2.md`.

    `part` (a `(k, Phase)` pair) runs part `k` of a split of phase n, in this run only: the
    phase is the part's `Phase`, under the stalled phase's number, with the part's own gate
    and notes. Part 1 keeps the progress file and gets the split notice in an advice file;
    parts after it start clean. `after` still carries the counters from the attempt before.

    A phase is a sequence of pi processes: the builder, then fix rounds after a red gate. Two
    things keep each one's context small (see CLAUDE.md, "Context"):

    - **A relay**: a step whose context passes `relay_at` is stopped between two turns, gets
      one resumed turn to write its progress file (`handoff`), and the phase carries on in a
      fresh process, handed the task and that file.
      It is not a fix round and uses none of `--retries`; MAX_RELAYS bounds it.
    - **A resumed fix round**: when the step that failed the gate ended below `resume_below`,
      the fix round continues that step's own session, which the model host still has cached,
      rather than a fresh process re-reading the phase.
    """
    phase, run, opts, tl = ctx.phase(n), ctx.run, ctx.opts, ctx.tl
    print(f"[{datetime.now():%H:%M}] {phase.title}", flush=True)
    log, events = run.log(n), run.events(n)
    relay_at, resume_below = context_budget()

    stall = True          # every stop is a stall until proven to be the host's
    gate_report = ""
    if part is not None:
        # One part of a split phase, running under the stalled phase's number n. Its design
        # excerpt shows the part in place of the phase, so the index stays an honest list.
        k, phase = part
        run, opts, tl = ctx.run, ctx.opts, ctx.tl
        context = phase_context(ctx.text, ctx.phases[:n - 1] + [phase] + ctx.phases[n:], n)
        previous = run.notes(n - 1) if k == 1 else run.notes(n)  # part 1: as phase n did
        notes = previous.read_text(encoding="utf-8").strip() if previous.exists() else ""
        builder = run.split(n, k)
        builder.write_text(build_prompt(context, n, phase, notes,
                                        memory=curator.read_memory()), encoding="utf-8")
        if k == 1:
            # The stalled attempt's progress file is its start, like an amend, and the
            # split notice rides in the advice file after the part's own prompt.
            advice_file = run.advice(n)
            text = (f"The phase was split; you build part 1 of {part_count}, {phase.title}. "
                    "The parts after it build the rest.")
            advice_file.write_text(advice_prompt(n, phase, text, read_progress()), encoding="utf-8")
            task = [builder, advice_file]
        else:
            clear_progress()
            task = [builder]
        write_acceptance(phase, Path.cwd())  # the last part writes the phase's tests back
        start_phase_tools(n, phase.gate, opts.gate_timeout)
        prompts, session = task, None
        assert after is not None  # a part follows the stalled attempt
        rounds, relays = after.rounds, after.relays
        first_step = f"split {k}"
        own_rounds, own_relays = 0, 0
    elif advice is not None:
        # The amended attempt. The progress file is its start, not something to clear, and
        # the stalled attempt's uncommitted work is in the tree.
        builder = run.prompt(n)
        advice_file = run.advice(n)
        advice_file.write_text(advice_prompt(n, phase, advice, read_progress()), encoding="utf-8")
        write_acceptance(phase, Path.cwd())  # a difference at phase start is a resume, not an edit
        start_phase_tools(n, phase.gate, opts.gate_timeout)
        task = [builder, advice_file]
        prompts, session = task, None
        assert after is not None  # an amended attempt follows the stalled one
        rounds, relays = after.rounds, after.relays
        first_step = "advised"
        # The limits count this attempt's own work: `--retries` more fix rounds and
        # MAX_RELAYS more relays on top of what the stalled attempt used.
        own_rounds, own_relays = 0, 0
    else:
        # Notes are written for the next phase only and are consumed here, so they never pile
        # up in later prompts. They are read from this run's directory, so a new run starts with
        # none and a resume gets exactly the notes the phase before it wrote. The decisions log
        # is written by the agent but never read back to one — see build_prompt.
        previous = run.notes(n - 1)
        notes = previous.read_text(encoding="utf-8").strip() if previous.exists() else ""
        builder = run.prompt(n)
        builder.write_text(build_prompt(ctx.context(n), n, phase, notes,
                                        memory=curator.read_memory()), encoding="utf-8")
        clear_progress()
        write_acceptance(phase, Path.cwd())  # a difference at phase start is a resume, not an edit
        start_phase_tools(n, phase.gate, opts.gate_timeout)
        task = [builder]          # the prompt files that state the work of the current round
        prompts, session = task, None
        rounds, relays = 0, 0
        own_rounds, own_relays = 0, 0
        first_step = "builder"

    why, state = None, None
    start_mark = None
    round_relays = 0
    while True:
        clear_inbox(n)
        step = first_step if first_step else ("builder" if rounds == 0 else f"fix {rounds}")
        first_step = None
        if round_relays:
            step += f" relay {round_relays}"
        cmd = pi_command(run, n, step, prompts, session)
        stats = {}
        with tl.span("pi", phase=n, step=step) as end:
            rc = stream_pi(cmd, timeout=opts.timeout or None, log=log, events=events,
                           quiet=opts.quiet, relay_at=relay_at, stats=stats)
            end["rc"] = rc
            end["context"] = stats.get("last_context")
            if session:
                end["resumed"] = True
        archive_progress(run, n)
        if rc == RELAY_RC:
            collect(run, n)
            state = read_state(run.state(n))
            if state is None:
                stuck = round_relays and (work_tree_id(), read_progress()) == start_mark
                relays += 1
                own_relays += 1
                round_relays += 1
                tl.event("relay", phase=n, step=step, context=stats.get("last_context"),
                         relay_at=relay_at, relays=relays)
                if stuck:
                    why = (f"fresh start {relays - 1} filled its context to {relay_at:,} tokens "
                           "without changing the tree or its progress file — the phase is "
                           "stuck, or too big for one context: split it")
                    break
                if own_relays > MAX_RELAYS:
                    why = (f"the context outgrew {relay_at:,} tokens {relays} times; "
                           f"{MAX_RELAYS} fresh starts did not finish the phase — it is too "
                           "big for one phase, split it")
                    break
                print(f"    context {stats.get('last_context', 0):,} ≥ {relay_at:,}: fresh start "
                      f"{relays}", flush=True)
                handoff(ctx, n, step, relays, stats.get("last_context", 0), relay_at)
                # What the fresh start begins from. It must change one of the two to earn
                # another: a phase is bounded by its progress, MAX_RELAYS only backs that up.
                start_mark = (work_tree_id(), read_progress())
                relay = run.relay(n, relays)
                relay.write_text(relay_prompt(n, phase, read_progress(), stats.get("last_context", 0),
                                              relay_at), encoding="utf-8")
                prompts, session = task + [relay], None
                continue
            # The state file is there: the process had finished its work in the turn it was
            # stopped after. Judge it like any other finished step.
        elif rc != 0:
            stall = False
            why = f"pi exited with {rc}" + (" (timeout)" if rc == 124 else "")
            break
        else:
            collect(run, n)
            state = read_state(run.state(n))
        problem = state_problem(state)
        if problem:
            why = problem
            if empty_response(events):
                # Nothing in or out: the host, not the agent, is to blame, so no advisor.
                stall = False
                said = provider_error(events)
                why = ("the model returned an empty response (0 tokens in and out) — the "
                       "provider refused or dropped the request, so check the model host's "
                       "log, not the agent. "
                       + (f"The provider said: {said} " if said else "")
                       + f"It then wrote nothing: {problem}")
            break
        edited = write_acceptance(phase, Path.cwd())
        if edited:
            tl.event("acceptance_restored", phase=n, step=step, paths=edited)
            print(f"    acceptance tests restored: {', '.join(edited)}", flush=True)
        failure = verify(phase, log, gate_timeout=opts.gate_timeout,
                         allow_test_changes=opts.allow_test_changes, timeline=tl,
                         phase_n=n, step=step)
        if failure is None:
            break
        short, full = failure
        gate_report = full
        print(f"    verification failed, {short}", flush=True)
        if own_rounds >= opts.retries:
            why = f"{short}, still failing after {rounds} fix rounds"
            break
        rounds += 1
        own_rounds += 1
        round_relays = 0
        fix = run.fix(n, rounds)
        last = newest_session(run, n)
        context = stats.get("last_context")
        if resume_below and context and context < resume_below and last is not None:
            fix.write_text(resumed_fix_prompt(n, phase, full), encoding="utf-8")
            task, prompts, session = [fix], [fix], last
            how = f"resuming the session at {context:,} tokens"
        else:
            fix.write_text(fix_prompt(n, phase, full, read_progress()), encoding="utf-8")
            task, prompts, session = [builder, fix], [builder, fix], None
            how = "fresh process"
        print(f"    fix round {rounds} of {opts.retries} ({how})", flush=True)

    if why is None:
        why = commit_phase(ctx, n, phase, patched=False)

    tl.event("phase_end", phase=n, title=phase.title,
             status="committed" if why is None else "stopped",
             reason=why, rounds=rounds, relays=relays,
             fix_rounds_self=(state or {}).get("fix_rounds_self"),
             unmet_criteria=list((state or {}).get("unmet_criteria") or []))
    return PhaseResult(reason=why, stall=stall, gate_report=gate_report,
                       rounds=rounds, relays=relays)


def commit_phase(ctx, n, phase, patched=False) -> str | None:
    """Stage and commit a phase whose gate is green. Returns None on the commit, else the
    reason the phase is not committed — the no-staged-diff rule and the `commit` event
    live here, for both the builder's and the advisor's patch paths."""
    tl = ctx.tl
    stage_all()
    if not has_staged_changes():
        return "gate passed but the phase changed nothing (no staged diff)"
    if local.endpoint() is not None:
        # The check above comes first: a memory change alone must never make a commit.
        notes = ctx.run.notes(n)
        notes = notes.read_text(encoding="utf-8") if notes.exists() else ""
        decisions = "\n".join(staged_added_lines(DECISIONS))
        text, error = curator.curate(curator.read_memory(), notes, decisions,
                                     timeline=tl, log_dir=ctx.run.root / "logs")
        if text is not None:
            curator.MEMORY.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
            stage_all()
            tl.event("memory", phase=n, ok=True, chars=len(text))
        else:
            tl.event("memory", phase=n, ok=False, error=error)
            print(f"    memory unchanged: {error}", flush=True)
    rc, out = commit(phase.title if not patched else f"{phase.title}\n\nStyre-Advisor: patch")
    if rc != 0:
        # A pre-commit hook that fails, or a git with no identity: HEAD has not moved, so
        # reporting its sha would call the phase before this one's commit this phase's.
        last = (out.strip().splitlines() or ["no output"])[-1]
        return f"gate passed but git commit failed (exit {rc}): {last}"
    sha = head_sha()
    tl.event("commit", phase=n, sha=sha, subject=phase.title, patch=patched)
    print(f"    ✓ committed {sha[:7]}  {phase.title}" + (" (advisor patch)" if patched else ""),
          flush=True)
    return None
