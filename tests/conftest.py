import json
import os
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

DESIGN = """# Fake design

Preamble every phase needs.

## Phase 1: First phase
Do the first thing.

### Exit criteria
- done.txt exists

### Gate
```
test -f done.txt
```

## Phase 2: Second phase
Do the second thing.

### Exit criteria
- done.txt still exists

### Gate
```
test -f done.txt
```
"""


@pytest.fixture
def repo(tmp_path):
    """A git repository holding the design and one commit, as the working directory."""
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("start\n", encoding="utf-8")
    (path / "design.md").write_text(DESIGN, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=path, check=True)
    return path


@pytest.fixture
def fake_pi(tmp_path):
    """Put the fake pi on PATH. Returns the PATH to use."""
    bindir = tmp_path / "bin"  # outside the repo, so it does not dirty the tree
    bindir.mkdir()
    exe = bindir / "pi"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).parent / "fake_pi.py"}" "$@"\n',
                   encoding="utf-8")
    exe.chmod(0o755)
    return f"{bindir}{os.pathsep}{os.environ['PATH']}"


@pytest.fixture
def fake_claude(tmp_path):
    """Put the fake claude on PATH, with its log file. Returns the PATH to use."""
    bindir = tmp_path / "bin"  # outside the repo, so it does not dirty the tree
    bindir.mkdir(exist_ok=True)
    exe = bindir / "claude"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).parent / "fake_claude.py"}" "$@"\n',
                   encoding="utf-8")
    exe.chmod(0o755)
    return f"{bindir}{os.pathsep}{os.environ['PATH']}"


@pytest.fixture
def pi_config(tmp_path):
    """A lean pi config directory, the way preflight insists a real run has one."""
    d = tmp_path / "piconfig"
    d.mkdir()
    (d / "models.json").write_text('{"providers": {}}', encoding="utf-8")
    (d / "settings.json").write_text("{}", encoding="utf-8")
    return d


@pytest.fixture
def fake_endpoint():
    """A fake OpenAI-compatible endpoint on 127.0.0.1.

    Answers each `POST /v1/chat/completions` with the next `(status, body)` the test
    appended to `replies` (a dict or list body is sent as JSON, a str as itself); records
    each request body in `requests` and its headers in `headers`. With no reply left it
    answers 500. Yields a namespace with `base_url`, `replies`, `requests` and `headers`.
    """
    state = types.SimpleNamespace(base_url=None, replies=[], requests=[], headers=[])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            length = int(self.headers["Content-Length"])
            state.headers.append(dict(self.headers))
            try:
                state.requests.append(json.loads(self.rfile.read(length)))
            except ValueError:
                pass
            if self.path != "/v1/chat/completions":
                status, body = 404, {"error": "not found"}
            elif state.replies:
                status, body = state.replies.pop(0)
            else:
                status, body = 500, {"error": "no reply set"}
            payload = body if isinstance(body, str) else json.dumps(body)
            raw = payload.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.base_url = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield state
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def styre(repo, fake_pi, fake_claude, pi_config):
    """Run the CLI in the repo with the fake agent and fake advisor on PATH.

    `plan` maps a prompt file name (`phase1.prompt.md`, `phase1.fix1.md`, ...) to one of the
    fake agent's actions; `default` is used for the names it does not mention.
    """
    def call(*args, plan=None, default="ok", path=None, timeout=120,
             background=False, env_extra=None, cwd=None):
        env = dict(os.environ)
        env["STYRE_PI_CONFIG_DIR"] = str(pi_config)
        env["PATH"] = path if path is not None else fake_pi
        env["PYTHONPATH"] = str(ROOT)
        env["NO_COLOR"] = "1"
        env["FAKE_PI_PLAN"] = json.dumps(plan or {})
        env["FAKE_PI_DEFAULT"] = default
        # The advisor's settings and fake: a stall asks the fake `claude`, never the real one.
        cfg = repo.parent / "advisor.json"
        cfg.write_text(json.dumps({"frontier": {"command": ["claude"], "timeout": 60}}),
                       encoding="utf-8")
        env["STYRE_CONFIG"] = str(cfg)
        env["FAKE_CLAUDE_LOG"] = str(repo.parent / "advisor-calls.log")
        env.update(env_extra or {})
        argv = [sys.executable, "-m", "styre", *args]
        if background:  # for tests that have to look at a run while it is still going
            return subprocess.Popen(argv, cwd=cwd or repo, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
        return subprocess.run(argv, cwd=cwd or repo, env=env,
                              capture_output=True, text=True, timeout=timeout)
    return call


@pytest.fixture
def commits(repo):
    """Returns a callable giving the repo's commit subjects, newest first."""
    def get():
        out = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True)
        return out.stdout.splitlines()
    return get
