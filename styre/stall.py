"""What a stalled phase becomes: the advisor's action, carried out.

`run_with_advice` runs a phase and, on a stall, asks the advisor once (`styre/advisor.py`
holds the call and its checks). `amend` runs the phase again with the advice, `split` runs
its parts, `patch` gates and commits the advisor's own edit, `stop` ends the run. A host
failure never reaches the advisor.
"""
from __future__ import annotations

from pathlib import Path

from styre import advisor
from styre.acceptance import write as write_acceptance
from styre.gitops import (
    diff_stat,
)
from styre.guard import verify
from styre.phase import commit_phase, run_phase
from styre.rundir import (
    read_progress,
)


def make_stall(ctx, n, result) -> advisor.Stall:
    """The advisor's view of phase n's stall: what stopped, what it can read, and where the
    readable log is."""
    return advisor.Stall(n=str(n), phase=ctx.phase(n), context=ctx.context(n),
                         reason=result.reason, progress=read_progress(),
                         gate_report=result.gate_report, diff_stat=diff_stat(),
                         log=ctx.run.log(n).as_posix())


def advise_stall(ctx, n, result, patches) -> tuple[advisor.Advice | None, str | None]:
    """One advisor call about phase n's stall: the call itself and the run's `advice`
    timeline event for it. Returns (Advice, None) when the advisor is agreed, else
    (None, the sentence it failed with). `patch` is offered while the run has made fewer
    than MAX_PATCHES of them; amend, split and stop are always offered."""
    stall = make_stall(ctx, n, result)
    actions = (["amend", "split", "patch", "stop"] if patches < advisor.MAX_PATCHES
               else ["amend", "split", "stop"])
    advice, error = advisor.advise(stall, actions, cwd=Path.cwd(),
                                   timeline=ctx.tl, log_dir=ctx.run.root / "logs")
    ctx.tl.event("advice", phase=n, action=advice.action if advice else None,
                 reason=advice.reason if advice else None, error=error,
                 titles=[p.title for p in advice.phases]
                 if advice is not None and advice.action == "split" else None)
    return advice, error


def run_with_advice(ctx, n, patches) -> tuple[int, str | None, int]:
    """Run phase n to a verdict, with the advisor on every stall. Returns (committed,
    stopped, patches): the phases committed, the stop message or None, and the run's patch
    count after this phase — the design loop and the review's fix phase both use it."""
    committed, stopped = 0, None
    tl, run, opts = ctx.tl, ctx.run, ctx.opts
    result = run_phase(ctx, n)
    if result.reason is None:
        committed = 1
    elif not result.stall:
        # A host failure stops the run as it always has: the advisor is never called.
        stopped = f"Stopped at phase {n}: {result.reason}. Work is left uncommitted."
    else:
        advice, error = advise_stall(ctx, n, result, patches)
        if advice is None:
            stopped = (f"Stopped at phase {n}: {result.reason}. The advisor could not be "
                       f"asked: {error} Work is left uncommitted.")
        elif advice.action == "stop":
            stopped = (f"Stopped at phase {n}: {result.reason}. The advisor stopped it: "
                       f"{advice.reason} Work is left uncommitted.")
        elif advice.action == "patch":
            # The advisor edits the tree itself; the gate, not its answer, decides. No
            # builder fix round after a red patch: the run stops.
            error = advisor.patch(make_stall(ctx, n, result), advice, cwd=Path.cwd(),
                                  timeline=tl, log_dir=run.root / "logs")
            if error is not None:
                stopped = (f"Stopped at phase {n}: {result.reason}. The advisor's patch call "
                           f"failed: {error} Work is left uncommitted.")
            else:
                # The advisor may have touched tests: put the approved ones back, then gate.
                edited = write_acceptance(ctx.phase(n), Path.cwd())
                if edited:
                    tl.event("acceptance_restored", phase=n, step="patch", paths=edited)
                    print(f"    acceptance tests restored: {', '.join(edited)}", flush=True)
                failure = verify(ctx.phase(n), run.log(n), gate_timeout=opts.gate_timeout,
                                 allow_test_changes=opts.allow_test_changes, timeline=tl,
                                 phase_n=n, step="patch")
                if failure is not None:
                    short, _ = failure
                    stopped = (f"Stopped at phase {n}: {result.reason}. The advisor's patch "
                               f"left the gate red: {short} Work is left uncommitted.")
                    tl.event("phase_end", phase=n, title=ctx.phase(n).title,
                             status="stopped", reason=short, rounds=result.rounds,
                             relays=result.relays, fix_rounds_self=None, unmet_criteria=[])
                else:
                    why = commit_phase(ctx, n, ctx.phase(n), patched=True)
                    tl.event("phase_end", phase=n, title=ctx.phase(n).title,
                             status="committed" if why is None else "stopped",
                             reason=why, rounds=result.rounds, relays=result.relays,
                             fix_rounds_self=None, unmet_criteria=[])
                    patches += 1
                    if why is None:
                        committed = 1
                    else:
                        stopped = f"Stopped at phase {n}: {why} Work is left uncommitted."
        elif advice.action == "split":
            # The parts replace the phase in this run only; the design file is not touched.
            # The last part keeps the phase's acceptance tests, so the earlier parts' gates
            # must not run them: delete the files, the last part writes them back at start.
            for path, _content in ctx.phase(n).acceptance:
                (Path.cwd() / path).unlink(missing_ok=True)
            for k, part_phase in enumerate(advice.phases, 1):
                result = run_phase(ctx, n, part=(k, part_phase), after=result,
                                   part_count=len(advice.phases))
                if result.reason is not None:
                    stopped = (f"Stopped at phase {n} ({part_phase.title}): "
                               f"{result.reason}, after the advisor's split. Work is left "
                               "uncommitted.")
                    break
            if stopped is None:
                committed = len(advice.phases)
        else:
            # `amend`: the phase runs again on the tree as it is, with the advice in its
            # prompt. A second stall of the same phase stops the run; there is no second
            # call.
            result = run_phase(ctx, n, advice=advice.text, after=result)
            if result.reason is None:
                committed = 1
            else:
                stopped = (f"Stopped at phase {n}: {result.reason}, after the advisor's "
                           f"amend. Work is left uncommitted.")
    return committed, stopped, patches
