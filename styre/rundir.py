"""The per-run directory: `.styre/runs/<id>/`.

Everything one run writes goes under one timestamped directory, so two runs can be compared
instead of overwriting each other. `.styre/latest.txt` names the most recent one — a file
rather than a symlink, because Windows.

The agent's own contract does not move. It still writes `.styre/phaseN.state.json` and
`.styre/notes-next.md`, the short stable paths AGENTS.md names; `collect()` moves those two
files into the run directory once the process has stopped. The drop box is the interface,
the run directory is the archive.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from styre.config import WORK

RUNS = WORK / "runs"
LATEST = WORK / "latest.txt"
INBOX_NOTES = WORK / "notes-next.md"
# The agent's working memory within a phase: what is done, what it is on, what is next.
# Unlike the two files above it outlives a step — a fix round or a restart is handed it — so
# it is cleared when a phase starts, not when a step does.
INBOX_PROGRESS = WORK / "progress.md"
# What styre-tools.js needs about the phase in progress: its number, gate and gate timeout.
PHASE_INFO = WORK / "phase.json"


def inbox_state(n) -> Path:
    """Where the agent writes phase n's state file. Named in AGENTS.md, so it does not move."""
    return WORK / f"phase{n}.state.json"


@dataclass(frozen=True)
class RunDir:
    """One run's directory and the paths inside it."""

    root: Path

    @property
    def id(self) -> str:
        return self.root.name

    def prompt(self, n) -> Path:
        return self.root / f"phase{n}.prompt.md"

    def fix(self, n, round_) -> Path:
        return self.root / f"phase{n}.fix{round_}.md"

    def advice(self, n) -> Path:
        """The advisor's answer, added to a stalled phase's prompt when it runs again."""
        return self.root / f"phase{n}.advice.md"

    def split(self, n, k) -> Path:
        """Part k's builder prompt: the stalled phase n split into 2 or 3 parts, this run only."""
        return self.root / f"phase{n}.split{k}.md"

    def relay(self, n, k) -> Path:
        """The prompt for phase n's k-th fresh start after its context outgrew the threshold."""
        return self.root / f"phase{n}.relay{k}.md"

    def handoff(self, n, k) -> Path:
        """The prompt that asks phase n's k-th stopped step to write its progress file."""
        return self.root / f"phase{n}.handoff{k}.md"

    def progress(self, n) -> Path:
        """The agent's progress file for phase n, as it stood after the latest step."""
        return self.root / f"phase{n}.progress.md"

    def log(self, n) -> Path:
        return self.root / "logs" / f"phase{n}.log"

    def events(self, n) -> Path:
        return self.root / "logs" / f"phase{n}.events.jsonl"

    def sessions(self, n) -> Path:
        """Where pi saves phase n's own session files, one per step it runs."""
        return self.root / "sessions" / f"phase{n}"

    def state(self, n) -> Path:
        return self.root / f"phase{n}.state.json"

    def notes(self, n) -> Path:
        # Per phase, not one overwritten file: resuming at phase N has to read exactly what
        # phase N-1 handed over, even if a later phase already ran and wrote its own notes.
        return self.root / f"phase{n}.notes-next.md"

    @property
    def timeline(self) -> Path:
        return self.root / "timeline.jsonl"


def _make(root) -> RunDir:
    (root / "logs").mkdir(parents=True, exist_ok=True)
    run = RunDir(root)
    LATEST.write_text(run.id + "\n", encoding="utf-8")
    return run


def new_run(now=None) -> RunDir:
    """Create `.styre/runs/<YYYYmmdd-HHMMSS>/` and point latest.txt at it."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    root, n = RUNS / stamp, 1
    while root.exists():  # two runs started inside the same second
        n += 1
        root = RUNS / f"{stamp}-{n}"
    return _make(root)


def open_run(run_id) -> RunDir | None:
    """Reopen an existing run by id, or return None if there is no such directory."""
    root = RUNS / run_id
    return _make(root) if root.is_dir() else None


def latest_run() -> RunDir | None:
    """The run latest.txt names, falling back to the newest directory on disk."""
    if LATEST.exists():
        name = LATEST.read_text(encoding="utf-8").strip()
        if name and (RUNS / name).is_dir():
            return RunDir(RUNS / name)
    dirs = sorted((d for d in RUNS.glob("*") if d.is_dir()), key=lambda d: d.name)
    return RunDir(dirs[-1]) if dirs else None


def resolve(name=None) -> RunDir | None:
    """The run a command was pointed at: a directory path, a run id, or — with nothing —
    the latest. Returns None if there is no such run."""
    if not name:
        return latest_run()
    path = Path(name)
    if path.is_dir():
        return RunDir(path)
    return RunDir(RUNS / name) if (RUNS / name).is_dir() else None


def clear_inbox(n) -> None:
    """Remove whatever an earlier run or fix round left at the agent's two paths, so a file
    that is not written this time round reads as missing rather than as stale success."""
    inbox_state(n).unlink(missing_ok=True)
    INBOX_NOTES.unlink(missing_ok=True)


def gate_log(n) -> Path:
    """Every styre_gate run of phase n, one JSON line each; styre_finish counts the red ones."""
    return WORK / f"phase{n}.gates.jsonl"


def start_phase_tools(n, gate, gate_timeout) -> None:
    """Hand phase n's number and gate to the agent's tools, with no gate runs recorded yet."""
    PHASE_INFO.write_text(json.dumps({"phase": n, "gate": list(gate),
                                      "gate_timeout": gate_timeout or None}) + "\n",
                          encoding="utf-8")
    gate_log(n).unlink(missing_ok=True)


def clear_progress() -> None:
    """Start a phase with no progress file: the last one belonged to another phase."""
    INBOX_PROGRESS.unlink(missing_ok=True)


def read_progress() -> str:
    """The progress file as the agent last wrote it, or ""."""
    try:
        return INBOX_PROGRESS.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def archive_progress(run, n) -> None:
    """Copy — not move — the progress file into the run directory: the next step of the same
    phase still needs it where the agent writes it."""
    text = read_progress()
    if text:
        run.progress(n).write_text(text + "\n", encoding="utf-8")


def newest_session(run, n) -> Path | None:
    """The session file of phase n's most recent pi process, or None. pi names them
    `<iso>_<uuid>.jsonl`; a resumed session is appended to, so recency is by mtime."""
    files = list(run.sessions(n).glob("*.jsonl"))
    return max(files, key=lambda f: f.stat().st_mtime) if files else None


def collect(run, n) -> None:
    """Move phase n's state and notes out of the drop box into the run directory."""
    for src, dst in ((inbox_state(n), run.state(n)), (INBOX_NOTES, run.notes(n))):
        if src.exists():
            src.replace(dst)
