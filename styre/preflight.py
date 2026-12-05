"""Preflight: what must hold before any phase starts.

The environment is checked, the repository prepared (the run branch, the excludes, the
`AGENTS.md` block), and the run directory picked: a new one, the one `--run-id` names, or
the latest when a run of the same design resumes.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from styre import settings
from styre.agents import write_agents_file
from styre.config import (
    AGENTS,
    DECISIONS,
    PI,
    PI_CONFIG_DIR,
    WORK,
)
from styre.gitops import (
    add_excludes,
    branch_exists,
    git,
    in_repo,
    is_dirty,
    not_at_root,
    phase_commits,
)
from styre.rundir import (
    RunDir,
    latest_run,
    new_run,
    open_run,
)
from styre.summarize import read_jsonl


class PreflightError(Exception):
    """A condition that stops the run before any phase starts."""


def open_run_dir(opts, design_path) -> RunDir:
    """Pick the directory this run writes into: a new one, the one --run-id names, or, when
    resuming, the latest. Raises PreflightError if --run-id names nothing."""
    if opts.run_id:
        run = open_run(opts.run_id)
        if run is None:
            raise PreflightError(f"No run directory .styre/runs/{opts.run_id}.")
        return run
    if opts.from_phase > 1:
        run = latest_run()
        if run is not None and run_design(run) == Path(design_path).as_posix():
            return open_run(run.id) or new_run()
        # Only a run of the same design is continued. Resuming into the latest run whatever it
        # ran mixed two designs' phases in one directory: on 2026-09-28 the sources design's
        # phases 2 and 3 appended to the web-edit run's phase2/phase3 event files, and every
        # summary of either run added the other's tokens to its own.
        why = ("there is no earlier run directory" if run is None else
               f"the latest run ({run.id}) ran {run_design(run) or 'an unknown design'}")
        print(f"[warn] resuming, but {why}: starting a new run directory. "
              "The previous phase's notes are lost.", flush=True)
    return new_run()


def run_design(run) -> str | None:
    """The design a run directory was started with, as its first run_start recorded it."""
    for e in read_jsonl(run.timeline):
        if e.get("event") == "run_start":
            return Path(e.get("design") or "").as_posix() or None
    return None


def preflight(design_path, opts) -> RunDir:
    """Check the environment, prepare the repository, and return the run directory.

    Raises PreflightError with a message meant for the user.
    """
    if not shutil.which(PI[0]):
        raise PreflightError(f"'{PI[0]}' not found on PATH.")
    try:
        frontier_command = settings.load()["frontier"]["command"][0]
    except settings.SettingsError as e:
        raise PreflightError(str(e)) from e
    if shutil.which(frontier_command) is None:
        print(f"[warn] Claude Code ('{frontier_command}') is not on PATH: a stall will stop "
              "the run instead of going to the advisor.", flush=True)
    if not (PI_CONFIG_DIR / "models.json").is_file():
        raise PreflightError(
            f"No pi config for styre at {PI_CONFIG_DIR}.\n"
            "An unattended run uses its own pi configuration rather than your interactive "
            "one, so a phase never carries packages, tools or writing-style instructions it "
            "has no use for. Create it:\n"
            f"  mkdir -p {PI_CONFIG_DIR}\n"
            f"  cp ~/.pi/agent/models.json ~/.pi/agent/auth.json {PI_CONFIG_DIR}/\n"
            f"  echo '{{\"defaultProvider\": \"…\", \"defaultModel\": \"…\"}}' "
            f"> {PI_CONFIG_DIR}/settings.json\n"
            "Leave packages out of that settings.json, and put no AGENTS.md beside it. "
            "The README has a complete example for a local model.")
    if not in_repo():
        raise PreflightError("Run this from inside a git repository.")
    if (root := not_at_root()) is not None:
        raise PreflightError(f"Run styre from the repository root, not a subdirectory:\n  cd {root}")

    WORK.mkdir(parents=True, exist_ok=True)
    add_excludes()

    if not opts.allow_dirty and is_dirty():
        raise PreflightError("Working tree is not clean. Commit or stash first (or pass --allow-dirty).")

    branch = opts.branch or f"styre/{Path(design_path).stem}"
    exists = branch_exists(branch)
    if exists and opts.reset_branch:
        if git("checkout", "-B", branch)[0] != 0:
            raise PreflightError(f"Could not reset branch {branch}.")
    elif exists:
        # Never 'checkout -B' an existing branch: it moves the branch to the current HEAD and
        # throws away the phases an earlier run already committed.
        if git("checkout", branch)[0] != 0:
            raise PreflightError(f"Could not switch to existing branch {branch}.")
        done = phase_commits(branch)
        if opts.from_phase == 1 and done:
            print(f"[warn] {branch} already has {len(done)} phase commit(s) from an earlier run "
                  f"(latest: {done[0]!r}).\n       Phase 1 will build on top of them. Use "
                  f"--from-phase N to resume, --branch to start elsewhere,\n       or "
                  f"--reset-branch to discard them.", flush=True)
    elif git("checkout", "-b", branch)[0] != 0:
        raise PreflightError(f"Could not create branch {branch}.")

    if write_agents_file():
        print(f"[styre] wrote {AGENTS} (the agents' standing instructions)", flush=True)

    DECISIONS.parent.mkdir(parents=True, exist_ok=True)
    DECISIONS.touch()

    run = open_run_dir(opts, design_path)
    print(f"[styre] branch {branch}, run {run.id} ({run.root})", flush=True)
    return run
