# Design: M5, the reviewer and memory

Two roles join the run. The **reviewer**, Claude through `claude -p`, reads a finished run
once and names its findings. A finding with a test that fails on the finished tree is fixed in
the same run, by one **fix phase**. The **curator**, the local model through its
OpenAI-compatible endpoint, keeps the memory after each green phase, and every later
phase gets it in its prompt. Director reviews of the last four finished designs found 1 to 3 real bugs
each; this makes that review, and its fixes, part of the run.

Terms used in every phase:

- **Phase**: one `## Phase N: Title` section of the design, built by the builder and
  committed as one commit. Do not call it a task or a step.
- **Gate**: the commands in a phase's `### Gate` block, which styre runs itself before it
  commits. Do not call them checks.
- **Builder**: the local model, through pi. **Advisor**, **planner**, **reviewer**: Claude,
  through `claude -p`. **Curator**: the local model, one completion through its endpoint.
- **Finding**: one problem the reviewer names. **Proven**: its test command exits non-zero
  on the finished tree. **Fix phase**: the phase styre adds at the end of a run, in that run
  only, to make the proven findings' tests pass.
- **Memory**: `docs/memory.md` in the target repository, at most 4,000 characters of short
  facts about the repository that later phases should know. Do not call it notes or the
  decisions log; those are other files.

Rules for the whole milestone:

| Topic | Decision |
| --- | --- |
| Reviewer | once, after a run commits its last design phase; read-only tools; never edits the tree. A failed review call leaves the run's exit code as it was |
| Findings | at most 5. A finding without a test, or whose test passes, is reported only. The proven ones get one fix phase; there is no second review |
| Fix phase | a `Phase` built by styre: the proven tests are its acceptance tests (restored before every gate), its gate is the last design phase's gate plus the tests' commands. It runs like any phase, the advisor included |
| Curator | after a phase's gate is green and its diff is staged, before its commit; reads the memory, the phase's `notes-next.md` and its new lines of `docs/decisions.md`; the new memory goes into the phase's commit |
| Curator off | when styre's pi config names no default model with a `baseUrl`, the curator is off and nothing is called, like relay and resume |
| Curator failure | one retry, then the memory stays as it was and the run goes on; the timeline and the report say so |
| Readers | the builder gets the memory in every prompt; the planner, advisor and reviewer prompts point them at the memory file |
| Runtime | stdlib only, Python 3.9+ (`from __future__ import annotations` at the top of each module), pathlib, `urllib.request` for HTTP, no POSIX-only shell syntax in `styre/` |
| Modules | one module, one job: `styre/local.py` the endpoint call, `styre/curator.py` the memory, `styre/reviewer.py` the review. Not more `runner.py` |
| Tests | pytest in `tests/`. The end-to-end tests drive the real loop against `tests/fake_pi.py`, `tests/fake_claude.py` and a fake endpoint. No test calls a real model |
| Comments | short and plain; say why, not what. A new module starts with a docstring saying its one job |
| Errors | one English sentence each, like `design.validate()`'s |
| Commits | no commit line names Claude, Anthropic or Claude Code |

## What every phase works with

**Running the gate.** Tests: `uv run --with pytest python -m pytest -q` (pytest `testpaths = ["tests"]`).
Lint: `uvx ruff check .`, configured in `pyproject.toml`: `line-length = 110`, rules
`E, F, W, I, UP, B`, target Python 3.9. What bites:
- `I` (import order): three groups separated by a blank line: stdlib; third-party (`pytest`,
  and `conftest`, which tests import as `from conftest import DESIGN`); first-party `styre`.
  In each group `import x` lines come before `from x import y` lines, modules sorted by
  name (`styre` before `styre.curator` before `styre.local`). Inside one `from` import:
  CONSTANTS, then Classes, then functions (`from styre.advisor import ACTIONS, Advice, Stall, advise`).
  A parenthesised import with a trailing comma stays one name per line (`styre/runner.py:18-30`).
- `F401`/`F841`: no unused import or variable. `B006`/`B008`: no mutable or call defaults.
- A new module in `styre/` has a docstring, then `from __future__ import annotations`
  (as `styre/claude.py:1-13`), so `str | None` in annotations works on 3.9. Never use
  `X | Y` outside an annotation.

**The test guard** (`styre/guard.py:13-43`) runs on every phase's staged diff: an added line in a
test file matching `SKIP_RE = re.compile(r"pytest\.(mark\.)?(skip|xfail)|unittest\.skip" r"|\b(it|test|describe)\.(skip|only)\(|\bxit\(|\bxdescribe\(")`
fails the phase, and so does a net loss of `def test_` functions. A test that needs such a
marker as data builds it from parts: `"@pytest" + ".mark.skip"`. Never delete or rename an
existing test function.

**Fixtures in `tests/conftest.py`** (read once, here):
- `DESIGN` (12-37): a two-phase design, `Phase 1: First phase` ("Do the first thing.") and
  `Phase 2: Second phase` ("Do the second thing."), each with the gate `test -f done.txt`.
- `repo` (40-52): `tmp_path / "repo"`, a git repo on `main` with `README.md`, `design.md`
  (= `DESIGN`) and one commit `initial`. It does not change the working directory.
- `fake_pi` (55-64) and `fake_claude` (67-76): the PATH string with the fake on it.
- `pi_config` (79-86): `tmp_path / "piconfig"` with `models.json` `{"providers": {}}` and
  `settings.json` `{}`: no default model, so no endpoint.
- `styre(*args, plan=None, default="ok", path=None, timeout=120, background=False, env_extra=None, cwd=None)`
  (89-118): runs `python -m styre *args` in `repo` as a subprocess and returns the
  `CompletedProcess`. It sets `STYRE_PI_CONFIG_DIR=<pi_config>`, `FAKE_PI_PLAN` (prompt file
  name → action), `STYRE_CONFIG` (frontier command `["claude"]`, timeout 60) and
  `FAKE_CLAUDE_LOG=repo.parent/"advisor-calls.log"`; `env_extra` overrides any of them.
  `monkeypatch` in the test does not reach the subprocess: pass environment through `env_extra`.
- `commits()` (121-127): the repo's commit subjects, newest first.

**`tests/fake_pi.py`** picks its action by the last attached prompt file's name (`phase1.prompt.md`,
`phase1.fix1.md`). `ok` writes `work{n}.py`, `done.txt`, appends
`"\n## Phase {n}: {title}\n\nChose the obvious thing.\n"` to `docs/decisions.md`, writes
`.styre/notes-next.md` = `"Notes from phase {n}.\n"` and a DONE state. Others: `bad_gate`
(no `done.txt`), `blocked`, `nochange` (state file only: no staged diff), `crash` (exit 3).

**`tests/fake_claude.py`** prints the file `$FAKE_CLAUDE_REPLY` names, or, when it names a
directory, `<dir>/<k>.json` for its k-th call (counted from the lines in `$FAKE_CLAUDE_LOG`);
nothing when the file is missing, which `claude.call` turns into
`The <role> call printed output that is not JSON.` Each call appends
`{"argv": [...], "stdin": "<prompt>"}` to `$FAKE_CLAUDE_LOG`. A reply is built from the captured
fixture: load `tests/fixtures/claude_read_tools.json`, set its `structured_output`, write it
(`tests/test_m4_amend_stop.py:42-47`).

**`styre.config.PI_CONFIG_DIR`** (`styre/config.py:29-30`) is computed once, at import, from
`$STYRE_PI_CONFIG_DIR`. Code that must follow a test's `monkeypatch.setattr(config, "PI_CONFIG_DIR", d)`
reads `config.PI_CONFIG_DIR` at call time (`from styre import config`), never
`from styre.config import PI_CONFIG_DIR`.

---

## Phase 1: The local endpoint and the curator

Add `styre/local.py`, one completion against the builder's own model, and `styre/curator.py`,
which turns a phase's notes and decisions into the next memory. Nothing calls them yet; the
runner does in Phase 2.

`styre/local.py`:

```python
@dataclass
class LocalResult:
    text: str | None = None      # the answer's message content, or None
    error: str | None = None     # one English sentence, or None
    tokens_in: int = 0
    cached_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0

def endpoint(config_dir=None) -> tuple[str, str | None, str] | None
def complete(role, prompt, *, timeline, log_dir, timeout=600, max_tokens=2000) -> LocalResult
```

- `endpoint(config_dir)` reads `settings.json` (`defaultProvider`, `defaultModel`) and
  `models.json` (`providers[name]`: `baseUrl`, `apiKey`, `api`) from `config_dir`, default
  `styre.config.PI_CONFIG_DIR`. It returns `(base_url without a trailing "/", api_key,
  model_id)`, or None when a file is missing or unreadable, the provider or its `baseUrl` is
  missing, or `api` is set to anything but `"openai-completions"`. An `apiKey` starting with
  `$` names an environment variable, as pi reads it; an unset one gives `None`.
- `complete(role, prompt, ...)` posts to `{base_url}/chat/completions` with
  `{"model": model_id, "messages": [{"role": "user", "content": prompt}], "max_tokens":
  max_tokens, "temperature": 0, "reasoning_effort": "none", "stream": false}`, the header
  `Content-Type: application/json`, and `Authorization: Bearer <key>` when there is a key.
  `reasoning_effort: "none"` turns the model's thinking off; the reference host honours it.
  `timeout` is the socket timeout in seconds.
- The answer's text is `choices[0].message.content`. Its usage is `usage.prompt_tokens`,
  `usage.prompt_tokens_details.cached_tokens` and `usage.completion_tokens`; a missing field
  counts 0.
- Errors, one sentence each, in `LocalResult.error`: no endpoint (`The curator has no
  endpoint: styre's pi config names no default model with a baseUrl.`, with the role's
  name), an HTTP error with its status, a timeout, a connection refused, a body that is not
  JSON, and an answer with no message content.
- Every call writes the response body to `log_dir/<role>.<k>.json` (k counts that role's
  files, as `styre/claude.py:69` does) and one `model_call` timeline event with `role`,
  `model`, `tokens_in`, `cached_in`, `tokens_out`, `seconds`, `ok` and `error`, the fields
  `claude.call` writes. `summarize` already makes a row per role from these events.

`styre/curator.py`:

```python
MEMORY = Path("docs/memory.md")
MEMORY_LIMIT = 4000

def curate(memory, notes, decisions, *, timeline, log_dir) -> tuple[str | None, str | None]
def check(text) -> str | None
```

- `check(text)` returns None for a good memory, else one sentence: empty
  (`The memory is empty.`) or over the limit (`The memory is 4,321 characters; the limit is
  4,000.`, with the real count). Before checking, `curate` strips the text and one
  surrounding code fence, if the model wrapped its answer in one.
- `curate(memory, notes, decisions, ...)` calls `local.complete("curator",
  curator_prompt(memory, notes, decisions), ...)`. A call error returns `(None, error)`. A
  text `check` refuses gets one retry: the same prompt, a blank line, `Your memory was
  refused:` and the sentence. A second refusal returns `(None, sentence)`. A good text
  returns `(text, None)`.

Add `curator_prompt(memory, notes, decisions)` to `styre/prompts.py`. It says: you keep a
repository's memory, short facts a coding agent needs in later phases; here is the memory,
the notes the phase that just finished wrote for the next one, and its new lines in the
decisions log, each in its own tags (`<memory>`, `<notes>`, `<decisions>`, `(none)` when
empty); keep a fact that stays true of the repository (a convention, a command, a trap, where
something lives) and drop one about a single phase's progress; one fact per line, as a `- `
bullet, grouped under at most five `## ` headings; at most 4,000 characters; answer with the
whole new file and nothing else.

Tests use a fake endpoint: add a `fake_endpoint` fixture to `tests/conftest.py` that starts
`http.server.ThreadingHTTPServer` on `127.0.0.1` port 0 in a daemon thread, answers each
`POST /v1/chat/completions` from a list of replies the test sets (a JSON body and a status),
records each request body, and shuts down after the test. It returns an object with
`base_url`, `replies` and `requests`. A test points a pi config directory at it:
`models.json` `{"providers": {"fake": {"baseUrl": "<base_url>", "apiKey": "$FAKE_KEY",
"models": [{"id": "m", "contextWindow": 1000}]}}}` and `settings.json`
`{"defaultProvider": "fake", "defaultModel": "m"}`.

**Where**
- `evals/probe.py:39-52` `endpoint(config_dir)`: the same lookup, written for the probe; copy
  its rules into `styre/local.py`, do not import from `evals/`. `evals/probe.py:86-131`
  `stream()`: the request headers and the usage fields.
- `styre/config.py:27-30` `PI_CONFIG_DIR` (set by `$STYRE_PI_CONFIG_DIR` in tests) and
  89-99 `context_window()`, which reads the same two files.
- `styre/claude.py:50-147` `call()`: the shape to copy for the log file, the `model_call`
  event and the one-sentence errors.
- `styre/timeline.py:25-35` `Timeline.event(event, **fields)`.
- `styre/prompts.py:74-127` `planner_prompt`: the style of a model prompt.
- `tests/conftest.py:67-86` the `fake_claude` and `pi_config` fixtures; add `fake_endpoint`
  after them. `tests/test_claude.py:89-112` tests one call against a fixture reply and
  reads its timeline event; copy its shape.
- New: `styre/local.py`, `styre/curator.py`, `tests/test_local.py`, `tests/test_curator.py`.

Do not change `styre/runner.py` in this phase.

**Where, in more detail**
- `evals/probe.py:40-52` reads the config through `evals/bench.py:143-162` `read_model()`:
  `settings["defaultProvider"]`, `settings["defaultModel"]`, `providers[provider]["baseUrl"]`;
  `entry.get("api", "openai-completions") != "openai-completions"` refuses the provider;
  `key.startswith("$")` → `os.environ.get(key[1:])`. `styre/config.py:89-99` catches
  `(OSError, ValueError, KeyError, TypeError, StopIteration)` for "missing or unreadable";
  catch the same kinds (and `AttributeError` for a non-dict) and return None.
- `evals/probe.py:93-96`: `headers = {"Content-Type": "application/json"}`, plus
  `headers["Authorization"] = f"Bearer {api_key}"` when there is a key;
  `urllib.request.Request(f"{base_url}/chat/completions", data=body, headers=headers)`.
  `evals/probe.py:127-130`: `usage.get("prompt_tokens") or 0`,
  `(usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0`,
  `usage.get("completion_tokens") or 0`.
- `styre/claude.py:46-47` `_num(value)`: an int or float that is not a bool, else 0; the same
  guard suits the usage fields. 67-70: `log_dir = Path(log_dir)`, `log_dir.mkdir(parents=True, exist_ok=True)`,
  `n = sum(1 for _ in log_dir.glob(f"{role}.*.json")) + 1`. 92: `seconds = round(time.monotonic() - started, 1)`.
  138-145: `timeline.event("model_call", role=..., model=..., tokens_in=..., ...)`, then the
  error printed to stderr. `model` is the endpoint's `model_id`.
- `styre/prompts.py:1-11`: this module has no `from __future__` line and imports only
  `hashlib`, `Path`, `AGENTS_BODY`, `DECISIONS`; it must not import `styre.curator` (the curator imports it).
  In `curator_prompt`, name the tags in the prose without angle brackets, so each of
  `<memory>`, `<notes>`, `<decisions>` appears once, as its block, `"<memory>\n{memory or '(none)'}\n</memory>"`.
- `tests/test_probe.py:17-74`: a `BaseHTTPRequestHandler` with `log_message` silenced and
  `do_POST` reading `self.rfile.read(int(self.headers["Content-Length"]))`, served by
  `ThreadingHTTPServer(("127.0.0.1", 0), Handler)` on
  `threading.Thread(target=httpd.serve_forever, daemon=True).start()`, yielding
  `f"http://127.0.0.1:{httpd.server_address[1]}/v1"`, then `httpd.shutdown()`. Copy it for `fake_endpoint`.
- Copy the test shape from `tests/test_claude.py`.

**The `fake_endpoint` fixture, exactly as the acceptance tests use it.** It yields a
`types.SimpleNamespace(base_url=..., replies=[], requests=[], headers=[])`:
- `base_url` is `f"http://127.0.0.1:{port}/v1"`, so `complete` posts to `/v1/chat/completions`;
  any other path answers 404.
- `replies` holds `(status, body)` tuples; each POST takes the first one (`pop(0)`). A `dict`
  or `list` body is sent as JSON, a `str` body as it is (for the not-JSON case). With no
  reply left it answers `(500, {"error": "no reply set"})`.
- `requests` gets each request body, parsed with `json.loads`; `headers` gets
  `dict(self.headers)` of each request, in the same order.
- Each answer sends `Content-Type: application/json` and `Content-Length`. After the yield:
  `httpd.shutdown()` and `httpd.server_close()`.

**`urllib.request`, the calls in order** (stdlib; used before only in `evals/probe.py`):

```python
import socket
import urllib.error
import urllib.request
req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
try:
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # an http.client.HTTPResponse
        raw = resp.read()                                        # the body, bytes
except urllib.error.HTTPError as e:   # status >= 400; a subclass of URLError, so catch it first
    status, raw = e.code, e.read()    # e.read() is the error body: log it too
except urllib.error.URLError as e:    # e.reason: ConnectionRefusedError, or socket.timeout while connecting
    ...
except socket.timeout:                # connected, then no answer: raised raw, not wrapped in URLError
    ...
```
Traps: on Python 3.9 `socket.timeout` is not `TimeoutError` (an alias only from 3.10), so
catch `socket.timeout`; catch `OSError` last (a reset connection) and
`http.client.HTTPException` for a broken status line. urllib sends header names capitalised
(`Content-type`), so a test compares them lower-cased. A refused connection leaves no body:
write an empty log file.

Suggested sentences (the tests check only the no-endpoint one word for word, and that the
HTTP one holds the status): `The {role} call failed with HTTP status {code}.`,
`The {role} call did not answer within {timeout}s.`,
`The {role} endpoint {base_url} refused the connection.`,
`The {role} call answered with a body that is not JSON.`,
`The {role} call answered with no message content.` A `content` that is missing, `None` or
not a string, or no `choices`, is "no message content".

`curate` strips one fence whose opening line may carry a language word (```` ```markdown ````)
and returns the text stripped, with no trailing newline.

Do not touch `styre/runner.py`, `styre/summarize.py`, `styre/claude.py`, `styre/config.py`
or anything under `evals/`.

### Acceptance tests

`tests/test_m5_local_curator.py`
```python
"""Acceptance: the local endpoint call and the curator (M5 phase 1).

Every call goes to the `fake_endpoint` fixture in tests/conftest.py; no test calls a model.
"""
import json
import socket

from styre import config
from styre.curator import MEMORY, MEMORY_LIMIT, check, curate
from styre.local import LocalResult, complete, endpoint
from styre.prompts import curator_prompt
from styre.timeline import Timeline

NO_ENDPOINT = "The curator has no endpoint: styre's pi config names no default model with a baseUrl."
MEMORY_TEXT = "## Commands\n- The gate is `test -f done.txt`."
OVER = "The memory is 4,321 characters; the limit is 4,000."
FENCE = "`" * 3


def write_config(d, base_url, api_key="$FAKE_KEY", api=None, provider="fake"):
    """A pi config directory whose default model is `m` of provider `fake` at `base_url`."""
    d.mkdir(parents=True, exist_ok=True)
    entry = {"baseUrl": base_url, "models": [{"id": "m", "contextWindow": 1000}]}
    if api_key is not None:
        entry["apiKey"] = api_key
    if api is not None:
        entry["api"] = api
    (d / "models.json").write_text(json.dumps({"providers": {provider: entry}}), encoding="utf-8")
    (d / "settings.json").write_text(json.dumps({"defaultProvider": "fake", "defaultModel": "m"}),
                                     encoding="utf-8")
    return d


def reply(content, prompt_tokens=120, cached=100, completion=30):
    return {"model": "m",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion,
                      "prompt_tokens_details": {"cached_tokens": cached}}}


def use(monkeypatch, tmp_path, base_url):
    monkeypatch.setattr(config, "PI_CONFIG_DIR", write_config(tmp_path / "piconfig", base_url))
    monkeypatch.delenv("FAKE_KEY", raising=False)


def events(tmp_path):
    path = tmp_path / "timeline.jsonl"
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]


def call(tmp_path, prompt="the prompt", **kw):
    return complete("curator", prompt, timeline=Timeline(tmp_path / "timeline.jsonl"),
                    log_dir=tmp_path / "logs", **kw)


def assert_failed(tmp_path, result):
    assert result.text is None
    assert isinstance(result.error, str) and result.error.endswith(".") and "\n" not in result.error
    (event,) = [e for e in events(tmp_path) if e["event"] == "model_call"]
    assert event["role"] == "curator"
    assert event["ok"] is False and event["error"] == result.error


def block(text, tag):
    return text.rsplit(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0].strip()


# --- endpoint ----------------------------------------------------------------------------


def test_endpoint_reads_the_default_model_and_strips_the_slash(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "secret")
    d = write_config(tmp_path / "c", "http://127.0.0.1:9/v1/")
    assert endpoint(d) == ("http://127.0.0.1:9/v1", "secret", "m")


def test_endpoint_an_unset_key_variable_gives_none(tmp_path, monkeypatch):
    monkeypatch.delenv("FAKE_KEY", raising=False)
    assert endpoint(write_config(tmp_path / "c", "http://h/v1")) == ("http://h/v1", None, "m")


def test_endpoint_a_literal_key_and_an_explicit_openai_api(tmp_path):
    d = write_config(tmp_path / "c", "http://h/v1", api_key="k", api="openai-completions")
    assert endpoint(d) == ("http://h/v1", "k", "m")


def test_endpoint_defaults_to_styres_pi_config(tmp_path, monkeypatch):
    d = write_config(tmp_path / "c", "http://h/v1", api_key="k")
    monkeypatch.setattr(config, "PI_CONFIG_DIR", d)
    assert endpoint() == ("http://h/v1", "k", "m")


def test_endpoint_none_cases(tmp_path):
    no_settings = write_config(tmp_path / "a", "http://h/v1")
    (no_settings / "settings.json").unlink()
    no_models = write_config(tmp_path / "b", "http://h/v1")
    (no_models / "models.json").unlink()
    unreadable = write_config(tmp_path / "c", "http://h/v1")
    (unreadable / "models.json").write_text("{ not json", encoding="utf-8")
    no_provider = write_config(tmp_path / "d", "http://h/v1", provider="other")
    no_base = write_config(tmp_path / "e", "http://h/v1")
    models = json.loads((no_base / "models.json").read_text(encoding="utf-8"))
    del models["providers"]["fake"]["baseUrl"]
    (no_base / "models.json").write_text(json.dumps(models), encoding="utf-8")
    other_api = write_config(tmp_path / "f", "http://h/v1", api="anthropic-messages")
    absent = tmp_path / "absent"
    for d in (no_settings, no_models, unreadable, no_provider, no_base, other_api, absent):
        assert endpoint(d) is None, d.name


# --- complete ----------------------------------------------------------------------------


def test_local_result_defaults():
    r = LocalResult()
    assert (r.text, r.error, r.tokens_in, r.cached_in, r.tokens_out, r.seconds) == (
        None, None, 0, 0, 0, 0.0)


def test_complete_posts_one_request_and_records_the_call(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, reply("the answer")))
    result = call(tmp_path)
    assert result.error is None and result.text == "the answer"
    assert (result.tokens_in, result.cached_in, result.tokens_out) == (120, 100, 30)
    assert result.seconds >= 0
    assert fake_endpoint.requests == [{
        "model": "m", "messages": [{"role": "user", "content": "the prompt"}],
        "max_tokens": 2000, "temperature": 0, "reasoning_effort": "none", "stream": False}]
    headers = {k.lower(): v for k, v in fake_endpoint.headers[0].items()}
    assert headers["content-type"] == "application/json"
    assert "authorization" not in headers
    logged = (tmp_path / "logs" / "curator.1.json").read_text(encoding="utf-8")
    assert json.loads(logged) == reply("the answer")
    (event,) = [e for e in events(tmp_path) if e["event"] == "model_call"]
    assert {k: event[k] for k in ("role", "model", "tokens_in", "cached_in", "tokens_out",
                                  "ok", "error")} == {
        "role": "curator", "model": "m", "tokens_in": 120, "cached_in": 100, "tokens_out": 30,
        "ok": True, "error": None}
    assert "seconds" in event


def test_complete_sends_the_key_from_the_environment(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    monkeypatch.setenv("FAKE_KEY", "secret")
    fake_endpoint.replies.append((200, reply("ok")))
    assert call(tmp_path, max_tokens=50).text == "ok"
    headers = {k.lower(): v for k, v in fake_endpoint.headers[0].items()}
    assert headers["authorization"] == "Bearer secret"
    assert fake_endpoint.requests[0]["max_tokens"] == 50


def test_a_missing_usage_field_counts_zero(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, {"choices": [{"message": {"content": "ok"}}]}))
    result = call(tmp_path)
    assert (result.text, result.tokens_in, result.cached_in, result.tokens_out) == ("ok", 0, 0, 0)


def test_each_call_gets_its_own_log_file(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.extend([(200, reply("one")), (200, reply("two"))])
    call(tmp_path)
    call(tmp_path)
    assert (tmp_path / "logs" / "curator.1.json").exists()
    assert (tmp_path / "logs" / "curator.2.json").exists()


def test_no_endpoint_is_one_sentence_naming_the_role(tmp_path, monkeypatch):
    d = tmp_path / "piconfig"
    d.mkdir()
    (d / "models.json").write_text('{"providers": {}}', encoding="utf-8")
    (d / "settings.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "PI_CONFIG_DIR", d)
    result = call(tmp_path)
    assert result.text is None
    assert result.error == NO_ENDPOINT


def test_an_http_error_names_its_status(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((500, {"error": "boom"}))
    result = call(tmp_path)
    assert_failed(tmp_path, result)
    assert "500" in result.error


def test_a_body_that_is_not_json(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, "this is not json"))
    assert_failed(tmp_path, call(tmp_path))


def test_an_answer_with_no_message_content(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, {"choices": [{"message": {"role": "assistant", "content": None}}]}))
    assert_failed(tmp_path, call(tmp_path))


def test_a_server_that_never_answers_is_a_timeout(tmp_path, monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        use(monkeypatch, tmp_path, f"http://127.0.0.1:{listener.getsockname()[1]}/v1")
        result = call(tmp_path, timeout=1)
    assert_failed(tmp_path, result)
    assert result.seconds < 30


def test_a_closed_port_is_a_refused_connection(tmp_path, monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    use(monkeypatch, tmp_path, f"http://127.0.0.1:{port}/v1")
    assert_failed(tmp_path, call(tmp_path, timeout=5))


# --- the curator -------------------------------------------------------------------------


def run_curate(tmp_path, memory="- old fact", notes="Notes from phase 1.", decisions="Chose JSON."):
    return curate(memory, notes, decisions, timeline=Timeline(tmp_path / "timeline.jsonl"),
                  log_dir=tmp_path / "logs")


def test_the_memory_constants():
    assert MEMORY.as_posix() == "docs/memory.md"
    assert MEMORY_LIMIT == 4000


def test_check_each_sentence():
    assert check("- a fact") is None
    assert check("x" * 4000) is None
    assert check("") == "The memory is empty."
    assert check("x" * 4321) == OVER


def test_curate_good_answer(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, reply(MEMORY_TEXT)))
    assert run_curate(tmp_path) == (MEMORY_TEXT, None)
    assert len(fake_endpoint.requests) == 1
    sent = fake_endpoint.requests[0]["messages"][0]["content"]
    assert sent == curator_prompt("- old fact", "Notes from phase 1.", "Chose JSON.")
    assert [e["role"] for e in events(tmp_path) if e["event"] == "model_call"] == ["curator"]


def test_curate_strips_the_text_and_one_code_fence(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((200, reply(f"\n{FENCE}markdown\n{MEMORY_TEXT}\n{FENCE}\n")))
    assert run_curate(tmp_path) == (MEMORY_TEXT, None)


def test_curate_retries_a_refused_memory_once(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.extend([(200, reply("x" * 4321)), (200, reply(MEMORY_TEXT))])
    assert run_curate(tmp_path) == (MEMORY_TEXT, None)
    first, second = (r["messages"][0]["content"] for r in fake_endpoint.requests)
    assert second.startswith(first + "\n\nYour memory was refused:")
    assert OVER in second


def test_curate_a_second_refusal_returns_the_sentence(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.extend([(200, reply("x" * 4321)), (200, reply("x" * 4321))])
    assert run_curate(tmp_path) == (None, OVER)
    assert len(fake_endpoint.requests) == 2


def test_curate_a_call_error_returns_it(tmp_path, monkeypatch, fake_endpoint):
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    fake_endpoint.replies.append((500, {"error": "boom"}))
    text, error = run_curate(tmp_path)
    assert text is None
    assert isinstance(error, str) and "500" in error


def test_curator_prompt_holds_each_part_in_its_tags():
    text = curator_prompt("- old fact", "the notes", "the decisions")
    assert block(text, "memory") == "- old fact"
    assert block(text, "notes") == "the notes"
    assert block(text, "decisions") == "the decisions"
    assert "4,000" in text


def test_curator_prompt_marks_an_empty_part():
    text = curator_prompt("", "", "")
    for tag in ("memory", "notes", "decisions"):
        assert block(text, tag) == "(none)", tag
```

### Exit criteria
- `styre/local.py` defines `LocalResult`, `endpoint` and `complete` as above, using only the standard library.
- `styre/curator.py` defines `MEMORY`, `MEMORY_LIMIT`, `curate` and `check` as above.
- `styre/prompts.py` defines `curator_prompt(memory, notes, decisions)`.
- `tests/conftest.py` has the `fake_endpoint` fixture, and the tests cover: an endpoint found and a `$NAME` key read from the environment, each case where `endpoint` returns None, a good completion with its `model_call` event, each error sentence, and `curate`'s good answer, retry and failure.
- Nothing outside `styre/local.py`, `styre/curator.py`, `styre/prompts.py` and `tests/` is edited.

### Gate
```
uv run --with pytest python -m pytest -q
uvx ruff check .
```

## Phase 2: Memory in the run

Call the curator for every green phase, put its memory in the phase's commit, and give the
memory to every later phase.

In `commit_phase(ctx, n, phase, patched=False)` (`styre/runner.py:487-500`), the one
commit path for the builder, a patch and a split's parts:

1. `stage_all()`; with no staged changes, return the "no staged diff" reason as now. Check
   this before the curator runs, so a memory change alone never makes a commit.
2. When `local.endpoint()` is not None: read `MEMORY` (`""` when missing), the phase's notes
   (`ctx.run.notes(n)`, `""` when missing), and the phase's new decisions lines: the added
   lines of `git diff --cached -U0 -- docs/decisions.md`, without the `+` and without the
   `+++` header. Call `curator.curate(...)` with `log_dir=ctx.run.root / "logs"`.
3. A good answer: write it to `MEMORY` with a trailing newline, and `git add` it. Write a
   `memory` timeline event with `phase=n`, `ok=True`, `chars`. A failure: leave the file,
   write `memory` with `ok=False` and `error`, and print `    memory unchanged: <error>`.
4. Commit as now.

The builder's prompt carries the memory. `build_prompt(context, n, phase, notes,
memory="")` (`styre/prompts.py:26-71`) gets a `<memory>` block after the notes block, with
one line before it: `Facts earlier phases learned about this repository (docs/memory.md):`,
and `(none yet)` when empty. `run_phase` reads `MEMORY` when it writes a builder prompt
(`styre/runner.py:324` and `:365`). `cmd_check` (`styre/cli.py:162`) passes the file's text
too, so the printed sizes include it.

`planner_prompt` and `advisor_prompt` get one sentence: `docs/memory.md`, when it exists,
holds facts earlier phases learned about this repository; read it first.

`summarize`: a `memory` event with `ok=False` adds `- memory unchanged: <error>` to that
phase under "Where to look", and counts in `Phase.problems` (`styre/summarize.py:174-222`,
folded in `read_timeline` at 252-300, printed in `where_to_look` at 603-666). Curator calls
already appear under "Model calls" through their `model_call` events; check it in a test.

End-to-end: the `pi_config` fixture names no endpoint, so existing tests make no curator
call. A test of memory builds a pi config pointing at `fake_endpoint` (Phase 1), runs the
two-phase `DESIGN`, and checks that phase 1's commit holds `docs/memory.md` with the fake's
answer, that phase 2's prompt file holds it in its `<memory>` block, and that a fake reply
with status 500 twice leaves the memory as it was and the run committed.

**Where**
- `styre/runner.py:487-500` `commit_phase`; `:324` and `:365` the two `build_prompt` calls;
  `styre/gitops.py:32-45` `stage_all`, `staged_diff`, `has_staged_changes`, `commit`.
- `styre/rundir.py` `RunDir.notes(n)`: the phase's collected `notes-next.md`.
- `styre/prompts.py:26-71` `build_prompt`; 74-127 `planner_prompt`; 136-187
  `advisor_prompt` (its rules end at 184).
- `styre/cli.py:162` `cmd_check`'s prompt sizes.
- `styre/summarize.py:174-222` `Phase`, 252-300 `read_timeline`, 567-601
  `model_call_lines`, 603-666 `where_to_look`.
- `tests/conftest.py:80-118` the `pi_config` and `styre` fixtures;
  `tests/test_run_end_to_end.py` for the run tests.

**Where, in more detail**
- `styre/runner.py:15` `from styre import __version__, advisor, settings`: add `curator` and
  `local` here. 487-500 now:
  `stage_all()` / `if not has_staged_changes(): return "gate passed but the phase changed nothing (no staged diff)"` /
  `commit(phase.title if not patched else f"{phase.title}\n\nStyre-Advisor: patch")` /
  `sha = head_sha()` / `tl.event("commit", phase=n, sha=sha, subject=phase.title, patch=patched)` / print / `return None`.
  The new memory is staged before `commit(...)`: calling `stage_all()` again is enough.
- `styre/runner.py:320-324` (a split part: `builder.write_text(build_prompt(context, n, phase, notes), ...)`)
  and 362-365 (a plain phase: `builder.write_text(build_prompt(ctx.context(n), n, phase, notes), ...)`).
  The amended attempt (342-356) reuses `run.prompt(n)` as written, so it needs no change.
- `styre/gitops.py:8-11` `git(*args) -> (rc, out)`; CLAUDE.md puts every git call in this
  module, so the decisions diff (`git("diff", "--cached", "-U0", "--", "docs/decisions.md")`)
  becomes a small function here. `styre/config.py:32` `DECISIONS = Path("docs/decisions.md")`.
- `styre/rundir.py:86-89` `notes(n)` → `self.root / f"phase{n}.notes-next.md"`; read it with
  `.read_text(encoding="utf-8")` when `.exists()`. It is collected before the gate (runner 432), so it is there at commit time.
- `styre/prompts.py:52-54` the notes block: `<notes_from_the_previous_phase>\n{notes or "(none)"}\n</notes_from_the_previous_phase>`.
  Put the memory block right after it in the same shape: the line, then
  `<memory>\n{memory or "(none yet)"}\n</memory>`. Keep `memory` a keyword with default `""`:
  `tests/test_prompts.py` calls `build_prompt` with four positional arguments.
- `styre/prompts.py:124-126` the planner prompt ends with the `<brief>` block: add the memory
  sentence before it; `tests/test_plan.py:361-362` checks that `<brief>` comes after
  "`` `design` field. ``" and that the brief is verbatim at the end. `advisor_prompt` 183-184:
  add the sentence there. `curator_prompt` from Phase 1 is in the same module.
- `styre/cli.py:13` imports `build_prompt, planner_prompt`; 162-163
  `sizes = [len(build_prompt(phase_context(text, phases, n), n, p, "")) for n, p in enumerate(phases, 1)]`.
  `MEMORY` is relative to the repository root, where `check` runs.
- `styre/summarize.py:173-220` `Phase`: add a list field for the memory errors and include it in
  `problems` (210-220). `read_timeline` 253-300: events with no `phase` are skipped at
  264-265; a `memory` event carries `phase`, so fold it with the per-phase kinds
  (`phase_of(summary.phases, n)`). `where_to_look` 603-665: add the line in the per-phase
  block, before `out.append("")` at 662.
- `tests/test_bench.py:153-163` `make_pi_config` names `baseUrl: http://localhost:1/v1`: from
  this phase the bench runs call the curator, which fails on a refused connection; the
  phases must still commit, so a curator failure never raises.
- Copy the run-test helpers from `tests/test_m4_amend_stop.py:24-80` (`run_dir`, `timeline`,
  `events`, `summary`).

**Signatures this phase calls**: `curator.curate(memory, notes, decisions, *, timeline, log_dir) -> (text | None, error | None)`;
`local.endpoint(config_dir=None) -> (base_url, key, model_id) | None`; `curator.MEMORY = Path("docs/memory.md")`;
`ctx.tl.event(event, **fields)`; `stage_all()`, `has_staged_changes() -> bool`, `commit(message) -> rc`.

Do not touch `styre/local.py`'s request or `styre/claude.py`; nothing about the reviewer yet.

### Acceptance tests

`tests/test_m5_memory_run.py`
```python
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
```

### Exit criteria
- A green phase's commit holds the curator's new `docs/memory.md` when styre's pi config names an endpoint.
- A phase with no staged diff is not committed, whatever the curator returns.
- With no endpoint in the pi config, no curator call is made and no `memory` event is written.
- A failed curator call leaves `docs/memory.md` unchanged, commits the phase, and shows `memory unchanged` in `summary.md`.
- Every builder prompt has the `<memory>` block, and `planner_prompt` and `advisor_prompt` name `docs/memory.md`.
- An end-to-end test covers each of the four bullets above, and every existing test still passes.

### Gate
```
uv run --with pytest python -m pytest -q
uvx ruff check .
```

## Phase 3: The reviewer's call and its proof

Add `styre/reviewer.py`: the review schema, the reviewer's call with one retry, the checks on
its answer, the proof of each finding on the tree, and the fix phase built from the proven
ones. Nothing calls it yet; the runner does in Phase 4.

```python
MAX_FINDINGS = 5
READ_TOOLS = ["Read", "Grep", "Glob"]
REVIEW_SCHEMA = {...}

@dataclass
class Finding:
    title: str
    where: str          # file:line
    why: str
    test_path: str = "" # all three empty: no test
    test: str = ""
    command: str = ""
    proven: bool = False

def check(answer, root) -> tuple[list[Finding] | None, list[str]]
def review(design_path, base, last_phase, *, cwd, timeline, log_dir) -> tuple[list[Finding] | None, str | None]
def prove(findings, *, root, log, gate_timeout, timeline) -> list[Finding]
def fix_phase(proven, last_phase, n) -> Phase
```

- `REVIEW_SCHEMA`: an object with `findings`, an array of at most `MAX_FINDINGS` objects,
  each with the string fields `title`, `where`, `why`, `test_path`, `test`, `command`, all
  required, no others. An empty string means no test.
- `check(answer, root)` returns `(findings, [])`, or `(None, problems)` with one sentence
  per broken rule: `answer` has no `findings` list; more than `MAX_FINDINGS`; a blank
  `title`, `where` or `why`; some but not all of `test_path`, `test` and `command` set; a
  `test_path` that is absolute, leaves the repository (`..`), repeats another finding's, or
  already exists under `root`; a `test` that `styre.guard.SKIP_RE` matches.
- `review(...)` calls `claude.call("reviewer", reviewer_prompt(...), REVIEW_SCHEMA,
  READ_TOOLS, cwd=cwd, timeline=timeline, log_dir=log_dir)`. A call error returns
  `(None, error)`. An answer `check` refuses gets one retry with `Your review was refused:`
  and the problems; a second refusal returns `(None, problems[0])`.
- `prove(findings, ...)`: for each finding with a test, write the file under `root`
  (parents created), then run its `command` with `styre.process.run(command, shell=True,
  timeout=gate_timeout, log=log)`. A non-zero exit sets `proven=True`. An exit of 0 deletes
  the file again: the test passes, so the finding is not proven. Write one `finding` timeline
  event per finding with `title`, `where`, `why`, `test_path`, `proven`, and `rc` when a
  command ran. Return all findings.
- `fix_phase(proven, last_phase, n)` returns a `styre.design.Phase` with the title
  `Phase {n}: Review fixes`, a body that lists each proven finding (title, where, why, its
  test path and command) and says to make the tests pass without editing them, the criteria
  `Each review test passes: \`<command>\`` per finding, the gate `last_phase.gate` followed by
  each finding's command, and `acceptance` the findings' `(test_path, test)` pairs, so styre
  restores them before every gate as it does acceptance tests.

Add `reviewer_prompt(design_path, base, last_phase)` to `styre/prompts.py`. It says: a local
model built the design at `design_path` unattended, and every phase is committed; review the
commits since `base` (`git log --oneline {base}..HEAD` and `git diff {base}..HEAD` show them;
read the files with Read, Grep and Glob, which cannot run git, so the prompt includes the
output of both `git log --oneline` and `git diff --stat` for that range); `docs/memory.md`,
when it exists, holds facts earlier phases learned; name at most 5 findings, most severe
first: behaviour the design states that the code gets wrong, a crash, a rule broken, never
style; for each, where (file:line) and why in one paragraph; when it can be tested, a new test
file in the repository's framework and conventions, placed where this gate collects it:
`last_phase.gate`, with a command that runs only that file, fails on the code as it is, and
passes once the bug is fixed; no skip or xfail marker; an empty `findings` list when there is
nothing.

**Where**
- `styre/advisor.py:1-131`: a module of the same kind (a schema, `check` returning
  sentences, a call with one retry); copy its shape.
- `styre/claude.py:50` `call(role, prompt, schema, tools, *, cwd, timeline, log_dir,
  timeout=None) -> ClaudeResult`.
- `styre/design.py:95-108` `Phase` (`title`, `body`, `criteria`, `gate`, `acceptance`) and
  160-182 `validate`, whose path rules for acceptance tests `check` mirrors.
- `styre/guard.py:14` `SKIP_RE`.
- `styre/process.py:265-284` `run(cmd, timeout=None, log=None, shell=False) -> (rc, out)`.
- `styre/gitops.py:8-11` `git(*args) -> (rc, out)` for the log and the diff stat.
- `styre/prompts.py:136-187` `advisor_prompt`: the style. Add `reviewer_prompt` after it.
- `tests/test_advisor.py`: tests of the same kind against `tests/fake_claude.py`.
- New: `styre/reviewer.py`, `tests/test_reviewer.py`.

Do not change `styre/runner.py` in this phase.

**Where, in more detail**
- `styre/advisor.py:8-21` imports and constants; 103-122 `advise`: the first call, `if result.error is not None: return None, result.error`,
  `check`, then the retry `claude.call(role, prompt + "\n\nYour advice was refused:\n" + "\n".join(problems), ...)`
  and `return None, problems[0]` after a second refusal. Use the same shape with
  `"\n\nYour review was refused:\n"`, and `check(result.output, Path(cwd))`: the root is the call's `cwd`.
- `styre/claude.py:38-43` `ClaudeResult(output: dict | None, error: str | None, usage, seconds)`;
  113-116: a call whose stdout is not JSON gives `f"The {role} call printed output that is not JSON."`.
- `styre/design.py:95-103` `Phase(title: str, body: str, criteria: list[str] = [], gate: list[str] = [], acceptance: list[tuple[str, str]] = [])`
  (dataclass, `field(default_factory=list)`); 169-177 the path rules:
  `PurePosixPath(path).is_absolute() or re.match(r"^[a-zA-Z]:", path)` → not relative;
  `any(part == ".." for part in PurePosixPath(path).parts)` → leaves the repository.
- `styre/guard.py:14-15` `SKIP_RE` (quoted in the preamble); use `SKIP_RE.search(test)`.
- `styre/process.py:265-284` `run` appends to `log` with `open(log, "a")`: the log's
  directory must exist. It runs in the current directory (no `cwd` argument), so `prove`'s
  commands run where the caller stands; the runner stands at `root`.
- `styre/prompts.py`: importing `from styre.gitops import git` is safe (gitops imports only
  `config` and `process`); `prompts` must not import `styre.reviewer`. Range output:
  `git("log", "--oneline", f"{base}..HEAD")[1]` and `git("diff", "--stat", f"{base}..HEAD")[1]`;
  write `(none)` when one is empty. List the gate commands one per line.
- `tests/conftest.py:40-52` `repo`: a test that calls `reviewer_prompt` or `review` does
  `monkeypatch.chdir(repo)` and makes a commit after `initial`.
- Copy the call tests from `tests/test_advisor.py:164-253` (`answer`, `use_fake`, `calls`).

**Rules the code must keep**: `fix_phase` builds its gate as a new list
(`[*last_phase.gate, *commands]`); `last_phase.gate` stays as it was. `check` copies the
fields into `Finding`s with `proven=False`, in the answer's order. Suggested sentences (the
tests check only that each is a sentence ending in `.`, and that a path rule names the path):
`The review has no findings list.`, `The review has 6 findings; the limit is 5.`,
`Finding 2 has no title.` (or `where`, `why`), `Finding 2 sets some but not all of test_path, test and command.`,
`Finding 2's test path '/tmp/x.py' must be relative to the repository root.`,
`... leaves the repository.`, `... repeats finding 1's.`, `... already exists.`,
`Finding 2's test has a skip or xfail marker, which styre's test guard rejects.`

Do not touch `styre/runner.py`, `styre/summarize.py`, `styre/claude.py` or `styre/advisor.py`.

### Acceptance tests

`tests/test_m5_reviewer_contract.py`
```python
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
    assert problems == []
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
```

### Exit criteria
- `styre/reviewer.py` defines `MAX_FINDINGS`, `READ_TOOLS`, `REVIEW_SCHEMA`, `Finding`, `check`, `review`, `prove` and `fix_phase` as above.
- `styre/prompts.py` defines `reviewer_prompt(design_path, base, last_phase)`, which holds the range's `git log --oneline` and `git diff --stat`.
- `prove` keeps a failing test's file and marks it proven, and deletes a passing test's file.
- `tests/test_reviewer.py` covers each sentence `check` returns, `review`'s good answer, retry and failed call, `prove` both ways, and `fix_phase`'s title, gate and acceptance.
- Nothing outside `styre/reviewer.py`, `styre/prompts.py` and `tests/` is edited.

### Gate
```
uv run --with pytest python -m pytest -q
uvx ruff check .
```

## Phase 4: Review in the run

After the last design phase commits, review the run, prove the findings, and run one fix
phase for the proven ones.

1. `orchestrate` (`styre/runner.py:536-635`) records `base = head_sha()` before the first
   phase runs. With `--from-phase`, the review then covers this invocation's phases only.
2. Move the body of the phase loop, from `run_phase(ctx, n)` through the amend branch, into
   one function `run_with_advice(ctx, n, patches) -> tuple[int, str | None, int]` returning
   the phases committed, the stop message or None, and the patch count. The loop calls it;
   behaviour does not change.
3. When the loop ends with no stop: `findings, error = reviewer.review(ctx.design_path, base,
   ctx.phases[-1], cwd=Path.cwd(), timeline=tl, log_dir=run.root / "logs")`. A failed call
   writes a `review` event with `error` and ends the run with its exit code unchanged. Else
   `reviewer.prove(...)` with `root=Path.cwd()`, `log=run.root / "logs" / "review.log"` and
   `opts.gate_timeout`, then a `review` event with `findings` and `proven`, the counts.
4. With proven findings: `fix = reviewer.fix_phase(proven, ctx.phases[-1],
   len(ctx.phases) + 1)`, append it to `ctx.phases` (this run only; the design file is not
   changed), and run it with `run_with_advice`: it is built, gated, curated, committed and
   advised like any phase. Its stop is the run's stop. There is no second review.
5. With no proven findings: delete nothing more (`prove` already removed passing tests), and
   the run ends.

`summarize` gets a `## Review` section after "Model calls", from the `review` and `finding`
events: `No findings.`, or one line per finding, `- proven, fixed in Phase 6: <title>
(<where>)` (the fix phase's number from its `phase_end`), `- proven, not fixed: <title>`
when the fix phase stopped, `- not proven: <title>` for a test that passed, `- reported:
<title> (<where>): <why>` for one without a test; or `The review could not be made:
<error>`. A run with no `review` event has no section.

End-to-end tests, each with `tests/fake_claude.py` replies:
- no findings: the run commits its phases and `summary.md` says `No findings.`;
- one finding whose command is `test -f fixed.txt` (fails on the tree): a fix phase
  `Phase 3: Review fixes` runs, the fake pi writes `fixed.txt`, and it commits;
- one finding whose command is `test -f done.txt` (passes): no fix phase, the test file is
  gone, `not proven` in `summary.md`;
- a failed review call: exit code 0, every design phase committed, the error in
  `summary.md`.

**Where**
- `styre/runner.py:536-635` `orchestrate`, its loop at 547-626 and `run_end` at 628;
  `styre/gitops.py` `head_sha`.
- `styre/reviewer.py` from Phase 3.
- `styre/summarize.py:224-240` `Run` (add the review fields), 252-300 `read_timeline`,
  668-679 `render`.
- `tests/fake_pi.py` actions (`ok` writes `done.txt`); the `plan` argument of the `styre`
  fixture maps a prompt file name such as `phase3.prompt.md` to an action. Add an action
  that writes `fixed.txt` if none fits.
- `tests/test_m4_amend_stop.py`: helpers that build `fake_claude` replies and read the
  timeline.

**Where, in more detail**
- `styre/runner.py:546-626`: `committed, stopped, patches = 0, None, 0`, then
  `for n in range(opts.from_phase, len(ctx.phases) + 1):` with the five outcomes (committed,
  host failure, advisor failed or `stop`, `patch` at 565-600, `split` at 601-617, `amend` at
  618-626). Each `break` sets `stopped`; each `continue` adds to `committed`. 628:
  `tl.event("run_end", exit_code=1 if stopped else 0, committed=committed, stopped=stopped)`,
  then the summary. The review events go before `run_end`, which stays the timeline's last
  event (`tests/test_run_end_to_end.py:305` reads `events[-1]["exit_code"]`).
- `styre/runner.py:283` `run_phase(ctx, n, advice=None, after=None, part=None, part_count=None) -> PhaseResult`;
  512 `advise_stall(ctx, n, result, patches) -> (Advice | None, error | None)`;
  `ctx.phase(n)` is `ctx.phases[n - 1]` and `ctx.context(n)` is
  `phase_context(ctx.text, ctx.phases, n)` (114-119), so an appended fix phase runs under
  `n = len(ctx.phases)` with the right index (`- Phase 3: Review fixes  <- yours`), and its
  builder prompt is `phase3.prompt.md`.
- `styre/gitops.py:59-60` `head_sha()`; it is imported in runner at 40.
- `from styre import ... reviewer` beside `advisor` at runner 15. Interfaces from Phase 3:
  `reviewer.review(design_path, base, last_phase, *, cwd, timeline, log_dir) -> (list[Finding] | None, str | None)`,
  `reviewer.prove(findings, *, root, log, gate_timeout, timeline) -> list[Finding]`,
  `reviewer.fix_phase(proven, last_phase, n) -> Phase`; `Finding.proven`.
- `styre/summarize.py:223-240` `Run`: add the `review` event and the `finding` events. Both
  carry no `phase`, and `read_timeline` skips such events at 264-265: fold them before that
  branch, as `model_call` is at 262-263. The fix phase is the one phase run after the
  `review` event: its `phase_end` gives the number and whether it committed (a proven
  finding is "fixed in Phase N" only when that phase_end's status is `committed`).
  668-678 `render`: `blocks += [model_call_lines(summary), where_to_look(summary)]`; the
  review block goes between them. The section's lines, exactly:
  `No findings.` · `- proven, fixed in Phase {n}: {title} ({where})` ·
  `- proven, not fixed: {title}` · `- not proven: {title}` ·
  `- reported: {title} ({where}): {why}` · `The review could not be made: {error}`.
- `tests/fake_pi.py:138-188` `act(action, n)`: add an action `fixed` that does what `ok` does
  and also writes `fixed.txt`; put it before the `# "ok"` fallthrough at 184, which every
  unknown name reaches.

**Existing tests that count every `claude` call.** From this phase a run that ends green
asks the reviewer, so the fake gets one or two more calls (it replies with the advisor's
answer, which the reviewer refuses and retries, or prints nothing). Three assertions count
calls after such a run; change each to count the advisor's calls only, those whose
`--json-schema` argument has no `findings` property, and keep every test function:
- `tests/test_m4_amend_stop.py:149` `assert len(calls(tmp_path)) == 1`;
- `tests/test_m4_split.py:131-132` `made = calls(tmp_path)` /
  `assert len(made) == 1 and offered(made[0]) == ["amend", "split", "patch", "stop"]`;
- `tests/test_m4_patch.py:159` `decide, change = calls(tmp_path)`.
Runs that stop (rc 1) are never reviewed, so their counts stay as they are.

Do not touch `styre/reviewer.py`'s checks, `styre/local.py` or `styre/curator.py`, and do
not change the design file from the runner.

### Acceptance tests

`tests/test_m5_review_run.py`
```python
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
```

### Exit criteria
- A run whose design phases all commit is reviewed once, with the range from the commit it started on.
- Proven findings get one fix phase, numbered after the last design phase, gated by the last gate plus their commands, committed when green.
- A finding whose test passes on the tree gets no fix phase, and its test file is removed.
- A failed review call does not change the run's exit code.
- `summary.md` has the `## Review` section as above.
- An end-to-end test covers each of the four cases above, and every existing test still passes.

### Gate
```
uv run --with pytest python -m pytest -q
uvx ruff check .
```

## Phase 5: Docs

Describe the reviewer and memory where a reader of styre looks for how a run works. Docs
only.

- `CLAUDE.md`: add `styre/local.py`, `styre/curator.py` and `styre/reviewer.py` to the Files
  table. In "What happens per phase", step 7: before the commit, the curator updates
  `docs/memory.md`. After the last phase: the review and the fix phase. In "State on disk",
  add `docs/memory.md` beside `docs/decisions.md`. Under "Decisions that are settled", the
  bullet "Until a role exists, its judgement is the director's": the reviewer now reviews a
  finished run.
- `docs/architecture.md`: add the three modules to the module table (lines 49-66). After the
  "One phase" flowchart, add a short paragraph on the curator before each commit and the
  review after the last phase.
- `skills/styre/DIRECTOR.md` rule 4: the run's own review comes first; the director reads
  its section in `summary.md`, then reviews what it did not cover.
- `skills/styre/SKILL.md` step 4, "Done": read the review section first.
- `README.md` line 19: the reviewer is built.

**Where, with the text there now**
- `CLAUDE.md:32-66` the Files table, one row per file in the form
  `` | `styre/advisor.py` | The advisor's call and its checks: ... | `` (row 38); add the three
  rows after it. Write each path as `` `styre/local.py` ``, `` `styre/curator.py` ``,
  `` `styre/reviewer.py` ``. `CLAUDE.md:96-127` "## What happens per phase"; step 7 is 120-127
  and begins "7. Green and a non-empty diff → one commit titled with the phase." Name the
  curator, `docs/memory.md` and the fix phase (those words) in this section.
  `CLAUDE.md:156-171` "## State on disk": the code block's line 169 is
  `docs/decisions.md         append-only, committed; written by the agent, never read back to one`;
  add a `docs/memory.md` line beside it, aligned the same way. `CLAUDE.md:183-185`:
  "- **Until a role exists, its judgement is the director's** (`skills/styre/DIRECTOR.md`):
  since M4, the advisor decides what a stall needs; reviewing a run stays with the person
  and the interactive assistant until M5 (reviewer) takes it over."
- `docs/architecture.md:49-66` the module table, rows like
  `` | `advisor.py` | The advisor's call and its checks: ... | ``; add `` `local.py` ``,
  `` `curator.py` ``, `` `reviewer.py` `` in that form. The "One phase" flowchart is 70-99; the
  paragraph after it (101-103) begins "A run is these phases in order." Put the new paragraph
  between the flowchart and that one, naming the curator and the review.
- `skills/styre/DIRECTOR.md:20-21`, rule 4 now: "4. **One review per finished design**, new
  tests first; findings fixed with a test each. Then it is merged before the next design
  starts." Name the section as it is headed in the report: the `` `## Review` `` section of
  `summary.md`. Keep rule 3's "Where to look" and "Stuck twice on the same work".
- `skills/styre/SKILL.md:31-32`, step 4 now: "4. **Done.** One review of the branch against its
  base; the new tests first. Fix findings with a test each. Report what is ready; the owner
  merges." Name the `` `## Review` `` section of `summary.md` here too. Keep step 3's
  `Styre-Advisor: patch`.
- `README.md:19-21` now: "> v2 is in progress. The planner (`styre plan`) and the advisor are
  built; the reviewer is" / "> not. Reference setup: Qwen3.8-27B through pi, and Claude Code on
  Opus 5.5. The plan and" / "> its milestones are in [`docs/v2.md`](docs/v2.md)." Keep the
  blockquote; the words "the reviewer is not" must go, and the sentence must not start
  "The advisor and the reviewer are" (`tests/test_m4_docs.py:33-34` refuses that).
- `tests/test_m4_docs.py` stays green: it reads `` `styre/advisor.py` `` in CLAUDE.md,
  `` `advisor.py` `` and "amend, split, patch or stop" in the architecture, "Where to look" and
  "Stuck twice on the same work" in DIRECTOR.md, and refuses "Co-Authored-By" and
  "Generated with Claude Code" in all five documents.

Edit only `CLAUDE.md`, `docs/architecture.md`, `skills/styre/DIRECTOR.md`,
`skills/styre/SKILL.md` and `README.md`: no code, no test.

### Acceptance tests

`tests/test_m5_docs.py`
```python
"""Acceptance: the docs describe the reviewer and the memory (M5 phase 5)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ["CLAUDE.md", "docs/architecture.md", "skills/styre/DIRECTOR.md", "skills/styre/SKILL.md",
        "README.md"]


def raw(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def read(rel):
    """The document with every run of whitespace made one space, so a rewrapped line still matches."""
    return " ".join(raw(rel).split())


def section(rel, start, end):
    return " ".join(raw(rel).split(start, 1)[1].split(end, 1)[0].split())


def test_claude_md_lists_the_three_modules():
    text = read("CLAUDE.md")
    for module in ("`styre/local.py`", "`styre/curator.py`", "`styre/reviewer.py`"):
        assert module in text, module


def test_claude_md_step_7_names_the_curator_and_the_fix_phase():
    text = section("CLAUDE.md", "## What happens per phase", "## Keeping a phase's context small")
    assert "curator" in text
    assert "docs/memory.md" in text
    assert "fix phase" in text


def test_claude_md_state_on_disk_has_the_memory_file():
    text = section("CLAUDE.md", "## State on disk", "## Decisions that are settled")
    assert "docs/memory.md" in text and "docs/decisions.md" in text


def test_architecture_names_the_three_modules_and_the_curator():
    text = read("docs/architecture.md")
    for module in ("`local.py`", "`curator.py`", "`reviewer.py`"):
        assert module in text, module
    assert "curator" in text


def test_the_director_and_the_skill_read_the_review_section_first():
    for rel in ("skills/styre/DIRECTOR.md", "skills/styre/SKILL.md"):
        assert "## Review" in read(rel), rel


def test_readme_says_the_reviewer_is_built():
    text = read("README.md").replace("> ", "")
    assert "reviewer" in text
    assert "the reviewer is not" not in text


def test_no_doc_credits_claude_with_a_commit():
    for rel in DOCS:
        text = read(rel)
        assert "Co-Authored-By" not in text and "Generated with Claude Code" not in text, rel
```

### Exit criteria
- Each file in the list above says what its bullet asks, and no other file is edited.
- No doc names Claude, Anthropic or Claude Code as the author of a commit.

### Gate
```
uv run --with pytest python -m pytest -q
uvx ruff check .
```
