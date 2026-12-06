"""styre's pi extensions (styre/pi_extensions/), run in Node on their own.

End to end they were verified against real pi through a scripted model server (2026-09-28): a
500-line `bash` came back as 150 lines and a note, a 1,000-line `read` as 300 and the offset to
continue from, and with no-compaction.js a threshold compaction sent no summary request and
ended `aborted` where without it pi sent three that failed. These tests pin the cap's edges.
"""
import json
import os
import shutil
import subprocess
import time

import pytest

from styre.config import PI_EXTENSIONS

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
EXT = {p.name: p for p in PI_EXTENSIONS}


def run_js(tmp_path, name, body):
    """Import one extension as an ES module (copied to .mjs so Node does not guess) and run body."""
    module = tmp_path / (name.replace(".js", ".mjs"))
    module.write_text(EXT[name].read_text(encoding="utf-8"), encoding="utf-8")
    script = f"import * as ext from {json.dumps(module.as_uri())};\n{body}"
    out = subprocess.run(["node", "--input-type=module", "-e", script],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def lines(n):
    return "".join(f"line {i}\n" for i in range(1, n + 1))


def test_a_short_read_and_a_short_command_pass_untouched(tmp_path):
    got = run_js(tmp_path, "cap-output.js", f"""
      console.log(JSON.stringify([ext.capRead({json.dumps(lines(300))}, {{}}),
                                  ext.capBash({json.dumps(lines(150))})]));""")
    assert got == [None, None]


def test_a_long_read_keeps_300_lines_and_says_where_to_continue(tmp_path):
    [text] = run_js(tmp_path, "cap-output.js", f"""
      console.log(JSON.stringify([ext.capRead({json.dumps(lines(1000))}, {{offset: 41}})]));""")
    body, note = text.rsplit("\n", 1)
    assert body.split("\n") == [f"line {i}" for i in range(1, 301)]
    assert note == ("[styre: showing lines 41-340 of the 1000 this read returned. "
                    "Continue with offset=341 and a limit, or grep for the lines you need.]")


def test_a_read_with_a_limit_is_only_cut_by_size(tmp_path):
    many = lines(500)
    [kept, huge] = run_js(tmp_path, "cap-output.js", f"""
      console.log(JSON.stringify([ext.capRead({json.dumps(many)}, {{limit: 500}}),
                                  ext.capRead({json.dumps("x" * 20000)}, {{limit: 10}})]))""")
    assert kept is None  # the agent asked for exactly this range
    assert huge.startswith("x" * 16000) and "cut at 16000 characters of 20000" in huge


def test_a_long_command_keeps_its_head_and_its_tail(tmp_path):
    [text] = run_js(tmp_path, "cap-output.js", f"""
      console.log(JSON.stringify([ext.capBash({json.dumps(lines(500))})]));""")
    out = text.split("\n")
    assert out[:60] == [f"line {i}" for i in range(1, 61)]
    assert out[60] == "[styre: 350 lines omitted of 500. Narrow the command with grep, head or tail.]"
    assert out[61:] == [f"line {i}" for i in range(411, 501)]  # a test run's verdict is at the end


def test_no_compaction_cancels_every_compaction(tmp_path):
    got = run_js(tmp_path, "no-compaction.js", """
      const handlers = {};
      ext.default({on: (name, fn) => { handlers[name] = fn; }});
      const verdict = handlers.session_before_compact({reason: "threshold"});
      console.log(JSON.stringify([Object.keys(handlers), verdict]));""")
    assert got == [["session_before_compact"], {"cancel": True}]


# --- styre-tools.js: the agent's gate, progress and finish -----------------------------------

def tools(tmp_path, body):
    return run_js(tmp_path, "styre-tools.js", body)


def test_the_gate_runs_every_command_and_reports_the_failures_structured(tmp_path):
    got = tools(tmp_path, f"""
      const r = await ext.runGate(["true", "echo out; echo err >&2; exit 3", "exit 1"],
                                  {json.dumps(str(tmp_path))}, 30);
      console.log(JSON.stringify(r));""")
    assert got["passed"] is False
    assert [(c["command"], c["exit"]) for c in got["commands"]] == [
        ("true", 0), ("echo out; echo err >&2; exit 3", 3), ("exit 1", 1)]
    first = got["failures"][0]
    assert first["command"] == "echo out; echo err >&2; exit 3"
    assert "out" in first["tail"] and "err" in first["tail"]  # stdout and stderr, as verify


def test_a_gate_command_past_its_timeout_is_exit_124(tmp_path):
    got = tools(tmp_path, f"""
      const r = await ext.runGate(["sleep 5"], {json.dumps(str(tmp_path))}, 1);
      console.log(JSON.stringify(r.commands[0]));""")
    assert got["exit"] == 124


def _gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.skipif(os.name == "nt", reason="reads a POSIX pid")
def test_a_gate_command_stops_when_the_process_exits_and_when_the_call_is_aborted(tmp_path):
    # Each gate command has its own process group, so the kill styre sends to pi's group
    # misses it: before 0.27.1 it ran on until --gate-timeout (900 s).
    wait = """
      const {existsSync, readFileSync} = await import("node:fs");
      const pid = async (f) => { while (!existsSync(f) || !readFileSync(f, "utf-8").trim())
        await new Promise((r) => setTimeout(r, 20)); return Number(readFileSync(f, "utf-8")); };"""
    cwd = json.dumps(str(tmp_path))
    exited = tools(tmp_path, wait + f"""
      ext.runGate(["echo $$ > exit.pid; exec sleep 60"], {cwd}, 900);
      console.log(await pid({json.dumps(str(tmp_path / "exit.pid"))}));
      process.exit(0);""")
    aborted = tools(tmp_path, wait + f"""
      const ac = new AbortController();
      const run = ext.runGate(["echo $$ > abort.pid; exec sleep 60", "touch second"], {cwd}, 900,
                              ac.signal);
      const p = await pid({json.dumps(str(tmp_path / "abort.pid"))});
      ac.abort();
      const r = await run;
      console.log(JSON.stringify([p, r.passed, r.commands.length]));""")
    assert aborted[1:] == [False, 1] and not (tmp_path / "second").exists()
    deadline = time.monotonic() + 5
    while not (_gone(exited) and _gone(aborted[0])) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(exited) and _gone(aborted[0])


def test_a_failure_tail_keeps_the_last_lines(tmp_path):
    got = tools(tmp_path, f"""
      const r = await ext.runGate(["seq 1 500; exit 1"], {json.dumps(str(tmp_path))}, 30);
      console.log(JSON.stringify(r.failures[0].tail));""")
    kept = got.strip().split("\n")
    assert kept[-1] == "500" and len(kept) == 60


def test_progress_is_written_in_its_shape_and_refused_past_40_lines(tmp_path):
    got = tools(tmp_path, """
      const ok = ext.formatProgress({done: "a", now: "b", next: "c", learned: "d"});
      let err = null;
      try { ext.formatProgress({done: "x\\n".repeat(41), now: "", next: "", learned: ""}); }
      catch (e) { err = e.message; }
      console.log(JSON.stringify([ok, err]));""")
    assert got[0] == "Done: a\nNow: b\nNext: c\nLearned: d\n"
    assert "40 lines" in got[1]


def test_finish_writes_the_state_and_counts_the_failed_gate_runs(tmp_path):
    got = tools(tmp_path, """
      const runs = [{passed: false}, {passed: false}, {passed: true}];
      console.log(JSON.stringify(ext.finishState({status: "DONE"}, 4, runs)));""")
    assert got == {"phase": 4, "status": "DONE", "unmet_criteria": [], "fix_rounds_self": 2}


def test_finish_refuses_done_on_a_red_or_missing_gate_and_with_unmet_criteria(tmp_path):
    got = tools(tmp_path, """
      const errs = [];
      for (const [args, runs] of [[{status: "DONE"}, []],
                                  [{status: "DONE"}, [{passed: true}, {passed: false}]],
                                  [{status: "DONE", unmet_criteria: ["x"]}, [{passed: true}]],
                                  [{status: "BLOCKED"}, [{passed: false}]]]) {
        try { ext.finishState(args, 1, runs); errs.push(null); } catch (e) { errs.push(e.message); }
      }
      console.log(JSON.stringify(errs));""")
    assert "styre_gate" in got[0]           # never ran the gate
    assert "styre_gate" in got[1]           # the last run failed
    assert "BLOCKED" in got[2]              # DONE with unmet criteria
    assert "reason" in got[3]               # BLOCKED needs a reason


def test_blocked_is_written_with_its_reason_and_criteria(tmp_path):
    got = tools(tmp_path, """
      console.log(JSON.stringify(ext.finishState(
        {status: "BLOCKED", reason: "no API", unmet_criteria: ["a"]}, 2, [{passed: false}])));""")
    assert got == {"phase": 2, "status": "BLOCKED", "reason": "no API",
                   "unmet_criteria": ["a"], "fix_rounds_self": 1}


def test_a_bash_call_gets_a_time_limit(tmp_path):
    """A call with no timeout or a zero one gets the default, one over the maximum gets the
    maximum, and one within it is kept. Only `bash` calls are touched."""
    got = run_js(tmp_path, "bash-timeout.js", """
      const calls = [];
      ext.default({ on: (name, handler) => calls.push([name, handler]) });
      const [name, handler] = calls[0];
      const run = (toolName, input) => { handler({ toolName, input }); return input; };
      console.log(JSON.stringify([name, ext.BASH_DEFAULT_S, ext.BASH_MAX_S,
        run("bash", { command: "a" }), run("bash", { command: "b", timeout: 0 }),
        run("bash", { command: "c", timeout: 7200 }), run("bash", { command: "d", timeout: 30 }),
        run("bash", { command: "f", timeout: 400 }), run("read", { path: "e" })]));""")
    assert got == ["tool_call", 120, 600,
                   {"command": "a", "timeout": 120}, {"command": "b", "timeout": 120},
                   {"command": "c", "timeout": 600}, {"command": "d", "timeout": 30},
                   {"command": "f", "timeout": 400}, {"path": "e"}]
