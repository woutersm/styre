"""The run: every phase from `--from-phase` on, then the review.

`orchestrate` runs the phases serially through `styre.stall.run_with_advice`, stops at the
first that does not commit, and has a finished run reviewed once (`styre/reviewer.py`).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from styre import __version__, reviewer
from styre.config import (
    PI,
    PI_CONFIG_DIR,
)
from styre.gitops import (
    current_branch,
    head_sha,
)
from styre.phase import Ctx
from styre.process import run as run_command
from styre.prompts import (
    template_hash,
)
from styre.stall import run_with_advice
from styre.summarize import summarize
from styre.timeline import Timeline


def pi_version() -> str | None:
    """What pi reports as its version, or None. Recorded once per run: an unattended failure
    is worth being able to pin to a version afterwards."""
    rc, out = run_command([PI[0], "--version"], timeout=30)
    return out.strip().splitlines()[0] if rc == 0 and out.strip() else None


def orchestrate(design_path, opts, run) -> int:
    """Run every phase from --from-phase on. Returns the process exit code."""
    tl = Timeline(run.timeline)
    ctx = Ctx(design_path=design_path, opts=opts, run=run, tl=tl)
    tl.event("run_start", run=run.id, styre=__version__, design=str(design_path),
             design_sha256=hashlib.sha256(ctx.text.encode("utf-8")).hexdigest()[:16],
             templates=template_hash(), pi_version=pi_version(), branch=current_branch(),
             pi_config=str(PI_CONFIG_DIR),
             phases=len(ctx.phases), from_phase=opts.from_phase, retries=opts.retries)

    base = head_sha()  # the review's range: this invocation's phases only, with --from-phase
    committed, stopped, patches = 0, None, 0
    for n in range(opts.from_phase, len(ctx.phases) + 1):
        made, stopped, patches = run_with_advice(ctx, n, patches)
        committed += made
        if stopped is not None:
            break

    if stopped is None:
        # The design is done and committed: the reviewer reads this run once, read-only.
        # A failed review leaves the run's exit code as it was.
        findings, error = reviewer.review(ctx.design_path, base, ctx.phases[-1],
                                          cwd=Path.cwd(), timeline=tl,
                                          log_dir=run.root / "logs")
        if error is not None:
            tl.event("review", findings=0, proven=0, error=error)
        else:
            findings = reviewer.prove(findings, root=Path.cwd(),
                                      log=run.root / "logs" / "review.log",
                                      gate_timeout=opts.gate_timeout, timeline=tl)
            proven = [f for f in findings if f.proven]
            tl.event("review", findings=len(findings), proven=len(proven))
            if proven:
                # One fix phase for the proven findings, built in this run only: the design
                # file is not touched, and its stop is the run's stop. No second review.
                fix = reviewer.fix_phase(proven, ctx.phases[-1], len(ctx.phases) + 1)
                ctx.phases.append(fix)
                made, stopped, patches = run_with_advice(ctx, len(ctx.phases), patches)
                committed += made

    tl.event("run_end", exit_code=1 if stopped else 0, committed=committed, stopped=stopped)
    # The run's own report is `summarize`'s, read back off the timeline it just wrote: the
    # numbers are measured rather than accumulated as we went, and there is one report
    # format rather than two that can disagree.
    print("\n" + summarize(run))
    print(f"[styre] run {run.id}: {run.root}")
    return 1 if stopped else 0
