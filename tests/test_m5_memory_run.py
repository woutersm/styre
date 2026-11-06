"""Acceptance: the curator's memory in the run (M5 phase 2).

The loop runs against tests/fake_pi.py, tests/fake_claude.py and the `fake_endpoint` fixture;
no test calls a model.
"""
import json
import subprocess

from conftest import DESIGN

from styre.advisor import Stall
from styre.design import parse_phases
from styre.prompts import advisor_prompt, build_prompt, planner_prompt
from styre.rundir import RunDir
from styre.summarize import collect, render

MEM1 = "## Commands\n- The gate is `test -f done.txt`."
MEM2 = "## Commands\n- The gate is `test -f done.txt`.\n- Every phase writes done.txt."
LINE = "Facts earlier phases learned about this repository (docs/memory.md):"
SENTENCE = "when it exists, holds facts earlier phases learned about this repository; read it first."
PHASE = parse_phases(DESIGN)[0]


def flat(text):
    return " ".join(text.split())


def block(text, tag):
    return text.rsplit(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0].strip()


def run_dir(repo):
    name = (repo / ".styre" / "latest.txt").read_text(encoding="utf-8").strip()
    return repo / ".styre" / "runs" / name


def events(repo, kind):
    lines = (run_dir(repo) / "timeline.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, lines) if e["event"] == kind]


def summary(repo):
    return (run_dir(repo) / "summary.md").read_text(encoding="utf-8")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def point_at(pi_config, fake_endpoint):
    """styre's pi config, naming the fake endpoint as its default model."""
    (pi_config / "models.json").write_text(json.dumps({"providers": {"fake": {
        "baseUrl": fake_endpoint.base_url, "apiKey": "$FAKE_KEY",
        "models": [{"id": "m", "contextWindow": 1000}]}}}), encoding="utf-8")
    (pi_config / "settings.json").write_text(
        json.dumps({"defaultProvider": "fake", "defaultModel": "m"}), encoding="utf-8")


def reply(content):
    return (200, {"model": "m", "choices": [{"message": {"role": "assistant", "content": content}}],
                  "usage": {"prompt_tokens": 50, "completion_tokens": 20}})


# --- the prompts and the report ----------------------------------------------------------


def test_build_prompt_carries_the_memory_after_the_notes():
    text = build_prompt("<the design>", 2, PHASE, "notes from phase 1", memory=MEM1)
    assert block(text, "memory") == MEM1
    assert LINE + "\n<memory>" in text
    assert text.index("</notes_from_the_previous_phase>") < text.index(LINE)


def test_build_prompt_marks_an_empty_memory():
    assert block(build_prompt("d", 1, PHASE, ""), "memory") == "(none yet)"


def test_the_planner_and_advisor_prompts_name_the_memory_file():
    stall = Stall(n="1", phase=PHASE, context="<the design excerpt>", reason="gate failed")
    for text in (planner_prompt("# Brief\n", None), advisor_prompt(stall, ["amend", "stop"])):
        assert "docs/memory.md" in text
        assert SENTENCE in flat(text)


def test_a_failed_memory_is_named_under_where_to_look(tmp_path):
    run = RunDir(tmp_path / "20261106-120000")
    (run.root / "logs").mkdir(parents=True)
    ts = "2026-11-06T12:00:00+01:00"
    error = "The curator call failed with HTTP status 500."
    lines = [
        {"ts": ts, "event": "run_start", "design": "design.md"},
        {"ts": ts, "event": "memory", "phase": 1, "ok": False, "error": error},
        {"ts": ts, "event": "commit", "phase": 1, "sha": "abc1234def", "subject": "Phase 1: First phase",
         "patch": False},
        {"ts": ts, "event": "phase_end", "phase": 1, "title": "Phase 1: First phase",
         "status": "committed", "reason": None, "rounds": 0, "relays": 0, "fix_rounds_self": 0,
         "unmet_criteria": []},
        {"ts": ts, "event": "run_end", "exit_code": 0, "committed": 1, "stopped": None},
    ]
    run.timeline.write_text("".join(json.dumps(e) + "\n" for e in lines), encoding="utf-8")
    where = render(collect(run)).split("## Where to look")[1]
    assert "**Phase 1: First phase**" in where
    assert f"- memory unchanged: {error}" in where


# --- the run -----------------------------------------------------------------------------


def test_a_green_phase_commits_the_curators_memory(styre, repo, commits, pi_config, fake_endpoint):
    point_at(pi_config, fake_endpoint)
    fake_endpoint.replies.extend([reply(MEM1), reply(MEM2)])
    r = styre("run", "design.md", "--quiet")
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:2] == ["Phase 2: Second phase", "Phase 1: First phase"]
    assert git(repo, "show", "HEAD~1:docs/memory.md").stdout == MEM1 + "\n"
    assert git(repo, "show", "HEAD:docs/memory.md").stdout == MEM2 + "\n"
    first, second = (q["messages"][0]["content"] for q in fake_endpoint.requests)
    assert "Notes from phase 1." in block(first, "notes")
    decisions = block(first, "decisions")
    assert "Chose the obvious thing." in decisions
    assert not any(ln.startswith("+") for ln in decisions.splitlines())
    assert block(second, "memory") == MEM1
    d = run_dir(repo)
    assert block((d / "phase1.prompt.md").read_text(encoding="utf-8"), "memory") == "(none yet)"
    assert block((d / "phase2.prompt.md").read_text(encoding="utf-8"), "memory") == MEM1
    assert [(e["phase"], e["ok"]) for e in events(repo, "memory")] == [(1, True), (2, True)]
    assert all(isinstance(e["chars"], int) and e["chars"] > 0 for e in events(repo, "memory"))
    assert "| curator" in summary(repo)


def test_a_phase_with_no_staged_diff_is_not_committed_whatever_the_curator_says(
        styre, repo, commits, pi_config, fake_endpoint):
    point_at(pi_config, fake_endpoint)
    fake_endpoint.replies.extend([reply(MEM1), reply(MEM2)])
    r = styre("run", "design.md", "--quiet", plan={"phase2.prompt.md": "nochange"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "changed nothing (no staged diff)" in r.stdout
    assert commits()[0] == "Phase 1: First phase"
    assert len(fake_endpoint.requests) == 1
    assert [e["phase"] for e in events(repo, "memory")] == [1]
    assert (repo / "docs" / "memory.md").read_text(encoding="utf-8") == MEM1 + "\n"


def test_without_an_endpoint_no_curator_call_is_made(styre, repo, commits):
    r = styre("run", "design.md", "--quiet")
    assert r.returncode == 0, r.stdout + r.stderr
    assert events(repo, "memory") == []
    assert [e for e in events(repo, "model_call") if e["role"] == "curator"] == []
    assert not (repo / "docs" / "memory.md").exists()


def test_a_failed_curator_call_leaves_the_memory_and_commits(styre, repo, commits, pi_config,
                                                             fake_endpoint):
    point_at(pi_config, fake_endpoint)
    fake_endpoint.replies.extend([(500, {"error": "boom"})] * 4)
    r = styre("run", "design.md", "--quiet")
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:2] == ["Phase 2: Second phase", "Phase 1: First phase"]
    assert not (repo / "docs" / "memory.md").exists()
    assert git(repo, "show", "HEAD:docs/memory.md").returncode != 0
    memory = events(repo, "memory")
    assert [(e["phase"], e["ok"]) for e in memory] == [(1, False), (2, False)]
    assert all("500" in e["error"] for e in memory)
    text = summary(repo)
    assert "- memory unchanged: " in text
    assert "| curator" in text
    assert "memory unchanged" in r.stdout
