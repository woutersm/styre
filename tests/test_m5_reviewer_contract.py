"""Acceptance: the reviewer's call, its checks and its proof (M5 phase 3).

The call goes through tests/fake_claude.py; no test calls a model.
"""
import json
import subprocess
from pathlib import Path

from styre.design import Phase, parse_phases
from styre.prompts import reviewer_prompt
from styre.reviewer import (
    MAX_FINDINGS,
    READ_TOOLS,
    REVIEW_SCHEMA,
    Finding,
    check,
    fix_phase,
    prove,
    review,
)
from styre.timeline import Timeline

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIELDS = {"title", "where", "why", "test_path", "test", "command"}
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
    (repo / "report.py").write_text("total = 0\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Phase 1: First phase")
    return base


def answer(path, output):
    doc = json.loads((FIXTURES / "claude_read_tools.json").read_text(encoding="utf-8"))
    doc["structured_output"] = output
    path.write_text(json.dumps(doc), encoding="utf-8")


def use_fake(monkeypatch, tmp_path, fake_claude, reply):
    cfg = tmp_path / "styre.json"
    cfg.write_text(json.dumps({"frontier": {"command": ["claude"], "timeout": 60}}), encoding="utf-8")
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
    return review("design.md", base, LAST, cwd=str(repo), timeline=Timeline(tmp_path / "timeline.jsonl"),
                  log_dir=tmp_path / "logs")


# --- the schema and the checks -----------------------------------------------------------


def test_the_constants_and_the_schema():
    assert MAX_FINDINGS == 5
    assert READ_TOOLS == ["Read", "Grep", "Glob"]
    assert REVIEW_SCHEMA["type"] == "object" and "findings" in REVIEW_SCHEMA["required"]
    findings = REVIEW_SCHEMA["properties"]["findings"]
    assert findings["type"] == "array" and findings["maxItems"] == MAX_FINDINGS
    item = findings["items"]
    assert item["type"] == "object"
    assert set(item["properties"]) == FIELDS and set(item["required"]) == FIELDS
    assert all(p["type"] == "string" for p in item["properties"].values())
    assert item["additionalProperties"] is False


def test_finding_defaults_to_no_test():
    f = Finding(title="t", where="a.py:1", why="w")
    assert (f.test_path, f.test, f.command, f.proven) == ("", "", "", False)


def test_check_a_good_answer(tmp_path):
    findings, problems = check({"findings": [finding(), no_test(title="Second", where="b.py:2")]},
                               tmp_path)
    assert problems == [] and findings is not None
    assert [type(f) for f in findings] == [Finding, Finding]
    first, second = findings
    assert (first.title, first.where, first.why, first.test_path, first.command, first.proven) == (
        "Totals miss the last row", "app/report.py:42", "The loop stops one short.",
        "tests/test_review_totals.py", "test -f fixed.txt", False)
    assert first.test == finding()["test"]
    assert (second.title, second.test_path, second.test, second.command) == ("Second", "", "", "")


def test_check_an_empty_list_is_good(tmp_path):
    assert check({"findings": []}, tmp_path) == ([], [])


def test_check_refuses_each_broken_rule(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_old.py").write_text("x = 1\n", encoding="utf-8")
    marked = f"import pytest\n\n\n{SKIP}\ndef test_x():\n    pass\n"
    cases = [
        ("no findings list", {"answer": []}, None),
        ("not an object", "nothing", None),
        ("too many", {"findings": [finding(test_path=f"tests/test_r{k}.py") for k in range(6)]}, None),
        ("blank title", {"findings": [finding(title=" ")]}, None),
        ("blank where", {"findings": [finding(where="")]}, None),
        ("blank why", {"findings": [finding(why="")]}, None),
        ("a test without its command", {"findings": [finding(command="")]}, None),
        ("a command without its test", {"findings": [finding(test_path="", test="")]}, None),
        ("absolute path", {"findings": [finding(test_path="/tmp/test_abs.py")]}, "/tmp/test_abs.py"),
        ("leaves the repository", {"findings": [finding(test_path="../test_out.py")]}, "../test_out.py"),
        ("repeated path", {"findings": [finding(), finding(title="Again")]},
         "tests/test_review_totals.py"),
        ("existing file", {"findings": [finding(test_path="tests/test_old.py")]}, "tests/test_old.py"),
        ("skip marker", {"findings": [finding(test=marked)]}, None),
    ]
    for name, given, path in cases:
        findings, problems = check(given, tmp_path)
        assert findings is None, name
        assert problems, name
        assert all(isinstance(p, str) and p.endswith(".") for p in problems), name
        if path is not None:
            assert any(path in p for p in problems), name


# --- the prompt and the call -------------------------------------------------------------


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
    answer(replies / "1.json", {"findings": [finding()]})
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    findings, error = run_review(repo, tmp_path, base)
    assert error is None
    assert [(f.title, f.test_path, f.proven) for f in findings] == [
        ("Totals miss the last row", "tests/test_review_totals.py", False)]
    (made,) = calls(tmp_path)
    argv = made["argv"]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == REVIEW_SCHEMA
    assert made["stdin"] == reviewer_prompt("design.md", base, LAST)


def test_review_retries_a_refused_answer_once(repo, tmp_path, monkeypatch, fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", {"findings": [finding(title="")]})
    answer(replies / "2.json", {"findings": []})
    use_fake(monkeypatch, tmp_path, fake_claude, replies)
    assert run_review(repo, tmp_path, base) == ([], None)
    first, second = (c["stdin"] for c in calls(tmp_path))
    assert second.startswith(first)
    assert "Your review was refused:" in second


def test_review_a_second_refusal_returns_the_first_problem(repo, tmp_path, monkeypatch, fake_claude):
    monkeypatch.chdir(repo)
    base = committed_phase(repo)
    bad = {"findings": [finding(where="")]}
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


# --- the proof and the fix phase ---------------------------------------------------------


def test_prove_keeps_a_failing_test_and_deletes_a_passing_one(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    (work / "done.txt").write_text("done\n", encoding="utf-8")
    failing = Finding(title="Not fixed", where="a.py:1", why="It is broken.",
                      test_path="tests/deep/test_fails.py", test="x = 1\n", command="test -f fixed.txt")
    passing = Finding(title="Already fine", where="b.py:2", why="It looked broken.",
                      test_path="tests/test_passes.py", test="y = 2\n", command="test -f done.txt")
    reported = Finding(title="Only reported", where="c.py:3", why="No test can show it.")
    out = prove([failing, passing, reported], root=work, log=tmp_path / "review.log", gate_timeout=60,
                timeline=Timeline(tmp_path / "timeline.jsonl"))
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


def test_fix_phase_is_built_from_the_proven_findings():
    one = Finding(title="Totals miss the last row", where="app/report.py:42",
                  why="The loop stops one short.", test_path="tests/test_review_totals.py",
                  test="def test_totals():\n    assert 1 == 2\n",
                  command="uv run pytest -q tests/test_review_totals.py", proven=True)
    two = Finding(title="Dates are local", where="app/dates.py:7", why="No zone is set.",
                  test_path="tests/test_review_dates.py", test="def test_dates():\n    assert 1 == 2\n",
                  command="uv run pytest -q tests/test_review_dates.py", proven=True)
    phase = fix_phase([one, two], LAST, 3)
    assert isinstance(phase, Phase)
    assert phase.title == "Phase 3: Review fixes"
    assert phase.gate == ["test -f done.txt", "uvx ruff check .", one.command, two.command]
    assert LAST.gate == ["test -f done.txt", "uvx ruff check ."]
    assert phase.acceptance == [(one.test_path, one.test), (two.test_path, two.test)]
    assert phase.criteria == [f"Each review test passes: `{one.command}`",
                              f"Each review test passes: `{two.command}`"]
    for f in (one, two):
        for part in (f.title, f.where, f.why, f.test_path, f.command):
            assert part in phase.body
