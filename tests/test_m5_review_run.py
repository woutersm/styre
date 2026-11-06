"""Acceptance: the review in the run (M5 phase 4).

The whole loop runs against tests/fake_pi.py and tests/fake_claude.py; no test calls a model.
"""
import inspect
import json
import subprocess
from pathlib import Path

from styre.runner import run_with_advice

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TITLE = "The report drops the last row"
WHERE = "work2.py:1"
WHY = "The loop stops one short."
TEST_PATH = "tests/test_review_fixed.py"
TEST = "def test_fixed():\n    assert True\n"
NOT_JSON = "The reviewer call printed output that is not JSON."
REPORTED = {"title": "Dates are local", "where": "work1.py:1", "why": "No zone is set.",
            "test_path": "", "test": "", "command": ""}


def finding(command):
    return {"title": TITLE, "where": WHERE, "why": WHY, "test_path": TEST_PATH, "test": TEST,
            "command": command}


def run_dir(repo):
    name = (repo / ".styre" / "latest.txt").read_text(encoding="utf-8").strip()
    return repo / ".styre" / "runs" / name


def events(repo, kind):
    lines = (run_dir(repo) / "timeline.jsonl").read_text(encoding="utf-8").splitlines()
    return [e for e in map(json.loads, lines) if e["event"] == kind]


def summary(repo):
    return (run_dir(repo) / "summary.md").read_text(encoding="utf-8")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True).stdout.strip()


def answer(path, output):
    """A `claude -p` result shaped like the captured one, with `output` as its structured output."""
    doc = json.loads((FIXTURES / "claude_read_tools.json").read_text(encoding="utf-8"))
    doc["structured_output"] = output
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def review_env(tmp_path, reply):
    cfg = tmp_path / "review-styre.json"
    cfg.write_text(json.dumps({"frontier": {"command": ["claude"], "timeout": 60}}), encoding="utf-8")
    return {"STYRE_CONFIG": str(cfg), "FAKE_CLAUDE_LOG": str(tmp_path / "review-calls.log"),
            "FAKE_CLAUDE_REPLY": str(reply)}


def calls(tmp_path):
    log = tmp_path / "review-calls.log"
    if not log.exists():
        return []
    return [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_run_with_advice_takes_the_context_the_phase_and_the_patch_count():
    assert list(inspect.signature(run_with_advice).parameters) == ["ctx", "n", "patches"]


def test_a_finished_run_is_reviewed_once_from_the_commit_it_started_on(styre, repo, commits, tmp_path,
                                                                       fake_claude):
    base = git(repo, "rev-parse", "HEAD")
    reply = answer(tmp_path / "review.json", {"findings": []})
    r = styre("run", "design.md", "--quiet", env_extra=review_env(tmp_path, reply))
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:3] == ["Phase 2: Second phase", "Phase 1: First phase", "initial"]
    (made,) = calls(tmp_path)
    argv = made["argv"]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    assert base in made["stdin"]
    assert "Phase 1: First phase" in made["stdin"] and "Phase 2: Second phase" in made["stdin"]
    assert [(e["findings"], e["proven"]) for e in events(repo, "review")] == [(0, 0)]
    text = summary(repo)
    assert text.index("## Model calls") < text.index("## Review")
    assert "No findings." in text.split("## Review")[1]


def test_a_proven_finding_gets_one_fix_phase_that_commits(styre, repo, commits, tmp_path, fake_claude):
    reply = answer(tmp_path / "review.json", {"findings": [finding("test -f fixed.txt")]})
    r = styre("run", "design.md", "--quiet", plan={"phase3.prompt.md": "fixed"},
              env_extra=review_env(tmp_path, reply))
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:3] == ["Phase 3: Review fixes", "Phase 2: Second phase", "Phase 1: First phase"]
    assert len(calls(tmp_path)) == 1  # there is no second review
    prompt = (run_dir(repo) / "phase3.prompt.md").read_text(encoding="utf-8")
    assert "- Phase 3: Review fixes  <- yours" in prompt
    assert TITLE in prompt and "test -f fixed.txt" in prompt
    gates = [e["command"] for e in events(repo, "gate_end") if e["phase"] == 3]
    assert gates == ["test -f done.txt", "test -f fixed.txt"]
    assert TEST_PATH in git(repo, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert (repo / "fixed.txt").exists()
    assert [(e["findings"], e["proven"]) for e in events(repo, "review")] == [(1, 1)]
    assert f"- proven, fixed in Phase 3: {TITLE} ({WHERE})" in summary(repo)


def test_a_finding_whose_test_passes_gets_no_fix_phase(styre, repo, commits, tmp_path, fake_claude):
    reply = answer(tmp_path / "review.json", {"findings": [finding("test -f done.txt"), REPORTED]})
    r = styre("run", "design.md", "--quiet", env_extra=review_env(tmp_path, reply))
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:2] == ["Phase 2: Second phase", "Phase 1: First phase"]
    assert not (repo / TEST_PATH).exists()
    assert not (run_dir(repo) / "phase3.prompt.md").exists()
    assert git(repo, "status", "--porcelain") == ""
    assert [(e["findings"], e["proven"]) for e in events(repo, "review")] == [(2, 0)]
    text = summary(repo)
    assert f"- not proven: {TITLE}" in text
    assert "- reported: Dates are local (work1.py:1): No zone is set." in text


def test_a_fix_phase_that_stops_is_the_runs_stop(styre, repo, commits, tmp_path, fake_claude):
    replies = tmp_path / "replies"
    replies.mkdir()
    answer(replies / "1.json", {"findings": [finding("test -f fixed.txt")]})  # no 2.json: the advisor fails
    r = styre("run", "design.md", "--quiet", "--retries", "0", plan={"phase3.prompt.md": "bad_gate"},
              env_extra=review_env(tmp_path, replies))
    assert r.returncode == 1, r.stdout + r.stderr
    assert commits()[:2] == ["Phase 2: Second phase", "Phase 1: First phase"]
    assert events(repo, "run_end")[-1]["stopped"].startswith("Stopped at phase 3:")
    assert len(calls(tmp_path)) == 2
    assert f"- proven, not fixed: {TITLE}" in summary(repo)


def test_a_failed_review_call_leaves_the_exit_code(styre, repo, commits, tmp_path, fake_claude):
    r = styre("run", "design.md", "--quiet", env_extra=review_env(tmp_path, tmp_path / "no-reply.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert commits()[:2] == ["Phase 2: Second phase", "Phase 1: First phase"]
    assert [e.get("error") for e in events(repo, "review")] == [NOT_JSON]
    assert events(repo, "run_end")[-1]["exit_code"] == 0
    assert f"The review could not be made: {NOT_JSON}" in summary(repo)


def test_a_stopped_run_is_not_reviewed(styre, repo, tmp_path, fake_claude):
    reply = answer(tmp_path / "review.json", {"findings": []})
    r = styre("run", "design.md", "--quiet", default="crash", env_extra=review_env(tmp_path, reply))
    assert r.returncode == 1, r.stdout + r.stderr
    assert calls(tmp_path) == []
    assert events(repo, "review") == []
    assert "## Review" not in summary(repo)
