"""The reviewer's call and its proof.

After a run commits its last design phase, the reviewer (Claude through `claude -p`,
read-only tools) reads the finished run once and names its findings. `check` judges the
answer, one English sentence per broken rule, and `review` makes the call with one retry.
A finding with a test is proven by `prove`, which writes the test into the finished tree
and runs it: a failing test proves the finding, a passing one is deleted. The proven
findings become one fix phase, `fix_phase`, built on the last design phase's gate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from styre import claude
from styre.design import Phase
from styre.guard import SKIP_RE
from styre.process import run
from styre.prompts import reviewer_prompt

MAX_FINDINGS = 5
# Return codes that mean the finding's command did not run its test: styre's timeout (124),
# and the shell's "cannot execute" (126) and "command not found" (127).
NOT_RUN = (124, 126, 127)
READ_TOOLS = ["Read", "Grep", "Glob"]
FINDING_FIELDS = ["title", "where", "why", "test_path", "test", "command"]
REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "maxItems": MAX_FINDINGS,
            "items": {
                "type": "object",
                "properties": {f: {"type": "string"} for f in FINDING_FIELDS},
                "required": FINDING_FIELDS,
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}


@dataclass
class Finding:
    """One problem the reviewer names; the test triple is empty when it cannot be tested."""

    title: str
    where: str          # file:line
    why: str
    test_path: str = ""  # all three empty: no test
    test: str = ""
    command: str = ""
    proven: bool = False


def check(answer, root) -> tuple[list[Finding] | None, list[str]]:
    """Judge the call's structured_output: (findings, []) when good, else (None, problems).

    `root` is the repository the finding's test paths are judged against: a path that is
    absolute, leaves the repository, repeats an earlier finding's, or already exists
    under `root` is refused, as `design.validate()` refuses a design's acceptance paths.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("findings"), list):
        return None, ["The review has no findings list."]
    raw = answer["findings"]
    if len(raw) > MAX_FINDINGS:
        return None, [f"The review has {len(raw)} findings; the limit is {MAX_FINDINGS}."]
    findings, problems, seen = [], [], set()
    for i, item in enumerate(raw, 1):
        fields = {f: (item.get(f) if isinstance(item.get(f), str) else "") for f in FINDING_FIELDS}
        title, where, why = fields["title"].strip(), fields["where"].strip(), fields["why"].strip()
        test_path, test, command = fields["test_path"], fields["test"], fields["command"]
        if not title:
            problems.append(f"Finding {i} has no title.")
        if not where:
            problems.append(f"Finding {i} has no where.")
        if not why:
            problems.append(f"Finding {i} has no why.")
        if 0 < sum(1 for v in (test_path, test, command) if v) < 3:
            problems.append(f"Finding {i} sets some but not all of test_path, test and command.")
        if test_path:
            if PurePosixPath(test_path).is_absolute() or re.match(r"^[a-zA-Z]:", test_path):
                problems.append(f"Finding {i}'s test path '{test_path}' must be relative to "
                                f"the repository root.")
            elif any(part == ".." for part in PurePosixPath(test_path).parts):
                problems.append(f"Finding {i}'s test path '{test_path}' leaves the repository.")
            elif test_path in seen:
                problems.append(f"Finding {i}'s test path '{test_path}' repeats an earlier "
                                f"finding's.")
            elif (root / test_path).exists():
                problems.append(f"Finding {i}'s test path '{test_path}' already exists.")
            else:
                seen.add(test_path)
        if test and SKIP_RE.search(test):
            problems.append(f"Finding {i}'s test has a skip or xfail marker, which styre's "
                            f"test guard rejects.")
        findings.append(Finding(title=title, where=where, why=why, test_path=test_path,
                                test=test, command=command))
    if problems:
        return None, problems
    return findings, []


def review(design_path, base, last_phase, *, cwd, timeline,
           log_dir) -> tuple[list[Finding] | None, str | None]:
    """The review call with one retry: (findings, None) when the reviewer is agreed, else
    (None, one sentence). A call error returns its sentence without a retry; a second
    refusal returns the first problem, as `advise` does."""
    prompt = reviewer_prompt(design_path, base, last_phase)
    result = claude.call("reviewer", prompt, REVIEW_SCHEMA, READ_TOOLS,
                         cwd=cwd, timeline=timeline, log_dir=log_dir)
    if result.error is not None:
        return None, result.error
    findings, problems = check(result.output, Path(cwd))
    if findings is not None:
        return findings, None
    retry = claude.call("reviewer", prompt + "\n\nYour review was refused:\n" +
                        "\n".join(problems), REVIEW_SCHEMA, READ_TOOLS,
                        cwd=cwd, timeline=timeline, log_dir=log_dir)
    if retry.error is not None:
        return None, retry.error
    findings, problems = check(retry.output, Path(cwd))
    if findings is not None:
        return findings, None
    return None, problems[0]


def prove(findings, *, root, log, gate_timeout, timeline) -> list[Finding]:
    """Run each finding's test on the finished tree. A non-zero exit proves the finding
    and keeps its test file; a passing test is deleted again, and so is one whose command
    timed out or could not be run (`NOT_RUN`). One `finding` timeline event
    per finding, with the command's return code when one ran. Returns all findings."""
    root = Path(root)
    if log is not None:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
    for f in findings:
        if not f.test_path:
            timeline.event("finding", title=f.title, where=f.where, why=f.why,
                           test_path=f.test_path, proven=False)
            continue
        path = root / f.test_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f.test, encoding="utf-8")
        rc, _ = run(f.command, shell=True, timeout=gate_timeout, log=log)
        # A test that fails proves the finding. One that could not run proves nothing, and
        # as an acceptance test of the fix phase it could never pass.
        f.proven = rc != 0 and rc not in NOT_RUN
        if not f.proven:
            path.unlink()
        timeline.event("finding", title=f.title, where=f.where, why=f.why,
                       test_path=f.test_path, proven=f.proven, rc=rc)
    return findings


def fix_phase(proven, last_phase, n) -> Phase:
    """The run's fix phase: the proven findings' tests as acceptance tests, its gate the
    last design phase's gate followed by the tests' commands, in new lists —
    `last_phase.gate` stays as it was."""
    lines = []
    for f in proven:
        lines.append(f"- {f.title} ({f.where}): {f.why} The test is {f.test_path}, run "
                     f"with `{f.command}`.")
    body = ("The review of the finished run found the findings below. Make each of their "
            "tests pass without editing, skipping or deleting the test files: styre "
            "restores them before every gate.\n\n" + "\n".join(lines))
    return Phase(
        title=f"Phase {n}: Review fixes",
        body=body,
        criteria=[f"Each review test passes: `{f.command}`" for f in proven],
        gate=[*last_phase.gate, *[f.command for f in proven]],
        acceptance=[(f.test_path, f.test) for f in proven],
    )
