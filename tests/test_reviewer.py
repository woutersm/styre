"""The reviewer's checks and call (styre/reviewer.py).

Each sentence `check()` returns, and `review()`'s good answer, retry and failed call
through tests/fake_claude.py; `prove()` both ways and `fix_phase()`. No test calls a real
model.
"""
import json
import subprocess
from pathlib import Path

from styre.design import parse_phases
from styre.prompts import reviewer_prompt
from styre.reviewer import (
    Finding,
    check,
    fix_phase,
    prove,
    review,
)
from styre.timeline import Timeline

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FENCE = "`" * 3
SKIP = "@pytest" + ".mark.skip"  # built from parts: this file holds no marker the guard rejects
LAST = parse_phases(f"## Phase 2: Second phase\nDo it.\n\n### Exit criteria\n- it works\n\n"
                    f"### Gate\n{FENCE}\ntest -f done.txt\nuvx ruff check .\n{FENCE}\n")[0]
NOT_JSON = "The reviewer call printed output that is not JSON."


def finding(**changes):
    fields = {"title": "Totals miss the last row", "where": "app/report.py:42",
              "why": "The loop stops one short.", "test_path": "tests/test_review_totals.py",
              "test": "def test_totals():\n    assert 1 == 2\n", "command": "test -f fixed.txt"}
    fields.update(changes)
    return fields


def no_test(**changes):
    return finding(**{"test_path": "", "test": "", "command": "", **changes})


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          check=True).stdout.strip()


def committed_phase(repo):
    """One phase commit after `initial`; returns the commit the range starts from."""
    base = git(repo, "rev-parse", "HEAD")
    (repo / "app").mkdir(exist_ok=True)
    (repo / "app" / "report.py").write_text("total = 0\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Phase 1: First phase")
    return base


def answer(path, output):
    doc = json.loads((FIXTURES / "claude_read_tools.json").read_text(encoding="utf-8"))
    doc["structured_output"] = output
    path.write_text(json.dumps(doc), encoding="utf-8")


def use_fake(monkeypatch, tmp_path, fake_claude, reply):
    cfg = tmp_path / "styre.json"
    cfg.write_text(json.dumps({"frontier": {"command": ["claude"], "timeout": 60}}),
                   encoding="utf-8")
    monkeypatch.setenv("STYRE_CONFIG", str(cfg))
    monkeypatch.setenv("PATH", fake_claude)
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.log"))
    monkeypatch.setenv("FAKE_CLAUDE_REPLY", str(reply))
    for var in ("FAKE_CLAUDE_EXIT", "FAKE_CLAUDE_SLEEP"):
        monkeypatch.delenv(var, raising=False)


def calls(tmp_path):
    log = tmp_path / "calls.log"
    if not log.exists():
        return []
    return [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def run_review(repo, tmp_path, base):
    return review("design.md", base, LAST, cwd=str(repo),
                  timeline=Timeline(tmp_path / "timeline.jsonl"), log_dir=tmp_path / "logs")


# --- check -----------------------------------------------------------------------------


def test_check_copies_the_findings_in_order():
    (findings, problems) = check({"findings": [no_test(title="First", where="a.py:1"),
                                               finding()]}, Path("."))
    assert problems == [] and findings is not None
    assert [type(f) for f in findings] == [Finding, Finding]
    assert [(f.title, f.where) for f in findings] == [("First", "a.py:1"),
                                                      ("Totals miss the last row", "app/report.py:42")]
    assert all(f.proven is False for f in findings)
    assert findings[1].test == finding()["test"]


def test_check_an_empty_answer_is_good():
    assert check({"findings": []}, Path(".")) == ([], [])


def test_check_each_refusal_sentence(tmp_path):
    marked = f"import pytest\n\n\n{SKIP}\ndef test_x():\n    pass\n"
    cases = [
        ("not an object", "nothing", "The review has no findings list."),
        ("no findings list", {}, "The review has no findings list."),
        ("findings not a list", {"findings": "none"}, "The review has no findings list."),
        ("too many", {"findings": [finding(test_path=f"tests/test_r{k}.py") for k in range(6)]},
         "The review has 6 findings; the limit is 5."),
        ("blank title", {"findings": [finding(title="  ")]}, "Finding 1 has no title."),
        ("blank where", {"findings": [finding(where="")]}, "Finding 1 has no where."),
        ("blank why", {"findings": [finding(why="")]}, "Finding 1 has no why."),
        ("a test without its command", {"findings": [finding(command="")]},
         "Finding 1 sets some but not all of test_path, test and command."),
        ("a command without its test", {"findings": [finding(test_path="", test="")]},
         "Finding 1 sets some but not all of test_path, test and command."),
        ("a test path without its test", {"findings": [finding(test="", command="")]},
         "Finding 1 sets some but not all of test_path, test and command."),
        ("absolute path", {"findings": [finding(test_path="/tmp/test_abs.py")]},
         "Finding 1's test path '/tmp/test_abs.py' must be relative to the repository root."),
        ("leaves the repository", {"findings": [finding(test_path="../test_out.py")]},
         "Finding 1's test path '../test_out.py' leaves the repository."),
        ("repeated path", {"findings": [finding(test_path="tests/test_one.py"),
                                       finding(title="Again", test_path="tests/test_one.py")]},
         "Finding 2's test path 'tests/test_one.py' repeats an earlier finding's."),
        ("existing file", {"findings": [finding(test_path="tests/test_review_totals.py")]},
         "Finding 1's test path 'tests/test_review_totals.py' already exists."),
        ("skip marker", {"findings": [finding(test_path="tests/test_marked.py", test=marked)]},
         "Finding 1's test has a skip or xfail marker, which styre's test guard rejects."),
    ]
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_review_totals.py").write_text("x = 1\n", encoding="utf-8")
    for name, given, sentence in cases:
        findings, problems = check(given, tmp_path)
        assert findings is None, name
        assert sentence in problems, name
        assert all(isinstance(p, str) and p.endswith(".") for p in problems), name


def test_check_a_blank_field_on_the_second_finding_names_it(tmp_path):
    findings, problems = check({"findings": [finding(), no_test(title="Second", where="b.py:2",
                                                                why="")]}, tmp_path)
    assert findings is None
    assert "Finding 2 has no why." in problems


# --- the prompt and the call -----------------------------------------------------------


def test_reviewer_prompt_holds_the_range_the_memory_and_the_gate(repo, monkeypatch):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    text = reviewer_prompt("design.md", base, LAST)
    assert "design.md" in text and base in text
    assert "Phase 1: First phase" in text   # git log --oneline of the range
    assert "report.py" in text              # git diff --stat of the range
    assert "docs/memory.md" in text
    assert "test -f done.txt" in text and "uvx ruff check ." in text


def test_review_returns_the_findings_from_one_call(repo, tmp_path, monkeypatch, fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", {"findings": [no_test()]})
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    findings, error = run_review(repo, tmp_path, base)
    assert error is None
    assert [(f.title, f.test_path, f.proven) for f in findings] == [
        ("Totals miss the last row", "", False)]
    (made,) = calls(tmp_path)
    assert made["stdin"] == reviewer_prompt("design.md", base, LAST)


def test_review_retries_a_refused_answer_once(repo, tmp_path, monkeypatch, fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", {"findings": [no_test(title="")]})
    answer(replies / "2.json", {"findings": [no_test(title="Good")]})
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    findings, error = run_review(repo, tmp_path, base)
    assert error is None and [f.title for f in findings] == ["Good"]
    first, second = (c["stdin"] for c in calls(tmp_path))
    assert second.startswith(first)
    assert "Your review was refused:\nFinding 1 has no title." in second


def test_review_a_second_refusal_returns_the_first_problem(repo, tmp_path, monkeypatch,
                                                           fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    bad = {"findings": [no_test(why="")]}
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", bad)
    answer(replies / "2.json", bad)
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    assert run_review(repo, tmp_path, base) == (None, check(bad, repo)[1][0])
    assert len(calls(tmp_path)) == 2


def test_review_a_failed_call_returns_its_sentence(repo, tmp_path, monkeypatch, fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    use_fake(monkeypatch, tmp_path, fake_claude, tmp_path / "no-reply.json")
    assert run_review(repo, tmp_path, base) == (None, NOT_JSON)
    assert len(calls(tmp_path)) == 1


def test_review_a_failed_retry_returns_the_retry_s_sentence(repo, tmp_path, monkeypatch,
                                                            fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", {"findings": [no_test(title="")]})
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    assert run_review(repo, tmp_path, base) == (None, NOT_JSON)
    assert len(calls(tmp_path)) == 2


# --- prove -----------------------------------------------------------------------------


def test_prove_keeps_a_failing_test_and_deletes_a_passing_one(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    (work / "done.txt").write_text("done\n", encoding="utf-8")
    failing = Finding(title="Not fixed", where="a.py:1", why="It is broken.",
                      test_path="tests/deep/test_fails.py", test="x = 1\n",
                      command="test -f fixed.txt")
    passing = Finding(title="Already fine", where="b.py:2", why="It looked broken.",
                      test_path="tests/test_passes.py", test="y = 2\n",
                      command="test -f done.txt")
    reported = Finding(title="Only reported", where="c.py:3", why="No test can show it.")
    out = prove([failing, passing, reported], root=work, log=tmp_path / "sub/review.log",
                gate_timeout=60, timeline=Timeline(tmp_path / "timeline.jsonl"))
    assert [f.title for f in out] == ["Not fixed", "Already fine", "Only reported"]
    assert [f.proven for f in out] == [True, False, False]
    assert (work / "tests" / "deep" / "test_fails.py").read_text(encoding="utf-8") == "x = 1\n"
    assert not (work / "tests" / "test_passes.py").exists()
    lines = (tmp_path / "timeline.jsonl").read_text(encoding="utf-8").splitlines()
    found = [e for e in map(json.loads, lines) if e["event"] == "finding"]
    assert [(e["title"], e["proven"]) for e in found] == [
        ("Not fixed", True), ("Already fine", False), ("Only reported", False)]
    assert all({"title", "where", "why", "test_path", "proven"} <= set(e) for e in found)
    assert found[0]["rc"] != 0 and found[1]["rc"] == 0
    assert "rc" not in found[2]
    assert (tmp_path / "sub" / "review.log").read_text(encoding="utf-8") != ""


def test_prove_a_test_that_could_not_run_proves_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    findings = [Finding(title=f"rc {rc}", where="a.py:1", why="It is broken.",
                        test_path=f"tests/test_{rc}.py", test="x = 1\n", command=command)
                for rc, command in ((127, "styre-no-such-command-for-this-test"),
                                    (126, "exit 126"), (124, "exit 124"))]
    out = prove(findings, root=tmp_path, log=None, gate_timeout=60,
                timeline=Timeline(tmp_path / "timeline.jsonl"))
    assert [f.proven for f in out] == [False, False, False]
    assert not list((tmp_path / "tests").glob("*.py"))
    lines = (tmp_path / "timeline.jsonl").read_text(encoding="utf-8").splitlines()
    assert [(e["rc"], e["proven"]) for e in map(json.loads, lines)] == [
        (127, False), (126, False), (124, False)]


def test_prove_reports_a_finding_with_no_command_rc(tmp_path):
    finding = Finding(title="No test", where="a.py:1", why="Untestable.")
    timeline = Timeline(tmp_path / "timeline.jsonl")
    prove([finding], root=tmp_path, log=None, gate_timeout=30, timeline=timeline)
    (event,) = [json.loads(ln) for ln in
                (tmp_path / "timeline.jsonl").read_text(encoding="utf-8").splitlines()]
    assert event["event"] == "finding"
    assert (event["title"], event["proven"]) == ("No test", False)
    assert "rc" not in event and event["test_path"] == ""


# --- fix_phase --------------------------------------------------------------------------


def test_fix_phase_holds_the_title_the_gate_and_the_acceptance():
    one = Finding(title="Totals miss the last row", where="app/report.py:42",
                  why="The loop stops one short.", test_path="tests/test_review_totals.py",
                  test="def test_totals():\n    assert 1 == 2\n",
                  command="uv run pytest -q tests/test_review_totals.py", proven=True)
    two = Finding(title="Dates are local", where="app/dates.py:7", why="No zone is set.",
                  test_path="tests/test_review_dates.py", test="def test_dates():\n    assert 1 == 2\n",
                  command="uv run pytest -q tests/test_review_dates.py", proven=True)
    phase = fix_phase([one, two], LAST, 3)
    assert phase.title == "Phase 3: Review fixes"
    assert phase.gate == ["test -f done.txt", "uvx ruff check .", one.command, two.command]
    assert LAST.gate == ["test -f done.txt", "uvx ruff check ."]  # not shared
    assert phase.acceptance == [(one.test_path, one.test), (two.test_path, two.test)]
    assert phase.criteria == [
        f"Each review test passes: `{one.command}`",
        f"Each review test passes: `{two.command}`",
    ]
    for f in (one, two):
        for part in (f.title, f.where, f.why, f.test_path, f.command):
            assert part in phase.body
