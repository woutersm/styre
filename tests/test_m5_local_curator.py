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


def test_a_retry_still_over_the_limit_is_cut_not_refused(tmp_path, monkeypatch, fake_endpoint):
    """Qwen4-35B-A3B baseline, 2026-12-05: 6 updates refused at 4,043 to 4,513 characters, and
    trene's memory stopped at phase 2. The longest section loses its last bullets."""
    use(monkeypatch, tmp_path, fake_endpoint.base_url)
    short = "## Traps\n" + "".join(f"- trap {i}\n" for i in range(3))
    long_ = "## Conventions\n" + "".join(f"- convention {i:03d} " + "x" * 80 + "\n" for i in range(45))
    over = (short + "\n" + long_).strip()
    assert len(over) > 4000
    fake_endpoint.replies.extend([(200, reply(over)), (200, reply(over))])
    text, error = run_curate(tmp_path)
    assert error is None and len(text) <= 4000
    assert "- trap 2" in text and "- convention 000 " in text   # the short section is whole
    assert "- convention 044 " not in text                      # the long one lost its end
    second = fake_endpoint.requests[1]["messages"][0]["content"]
    assert "Remove at least " in second and " bullets" in second
    (cut,) = [e for e in events(tmp_path) if e["event"] == "memory_trimmed"]
    assert cut["chars"] == len(over) and cut["dropped"] == over.count("\n- ") - text.count("\n- ")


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
