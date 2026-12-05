"""One completion against the builder's own model, through the OpenAI-compatible
endpoint styre's pi config names.

`endpoint()` resolves the default model's `baseUrl`, `apiKey` and id from the same
`models.json`/`settings.json` pi reads; `complete()` posts one non-streaming
`/chat/completions` to it with the model's thinking off. Every call writes the response
body to `log_dir/<role>.<k>.json` and one `model_call` event to the timeline, the fields
`styre.claude.call` writes; a failed call leaves one English sentence in
`LocalResult.error` and on stderr, never a traceback.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from styre import config


@dataclass
class LocalResult:
    text: str | None = None      # the answer's message content, or None
    error: str | None = None     # one English sentence, or None
    tokens_in: int = 0
    cached_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0


def endpoint(config_dir=None) -> tuple[str, str | None, str] | None:
    """`(base_url, api_key, model_id)` of the default model of styre's pi config.

    `base_url` has no trailing "/"; an `apiKey` starting with `$` names an environment
    variable, as pi reads it, and an unset one gives `None`. Returns None when a file is
    missing or unreadable, the provider or its `baseUrl` is missing, or `api` is anything
    but `"openai-completions"`."""
    d = Path(config_dir) if config_dir is not None else config.PI_CONFIG_DIR
    try:
        settings = json.loads((d / "settings.json").read_text(encoding="utf-8"))
        providers = json.loads((d / "models.json").read_text(encoding="utf-8"))["providers"]
        entry = providers[settings["defaultProvider"]]
        base_url = entry["baseUrl"]
        model = settings["defaultModel"]
        if not isinstance(base_url, str) or not base_url or not model:
            return None
        if entry.get("api", "openai-completions") != "openai-completions":
            return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    key = entry.get("apiKey")
    if isinstance(key, str) and key.startswith("$"):
        key = os.environ.get(key[1:])
    return base_url.rstrip("/"), key, model


def _num(value) -> int:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def complete(role, prompt, *, timeline, log_dir, timeout=600, max_tokens=2000) -> LocalResult:
    """One `/chat/completions` call against the default model's endpoint.

    `timeline` receives the `model_call` event; `log_dir` receives the response body.
    `timeout` is the socket timeout in seconds; every failure is one English sentence."""
    base_url, api_key, model_id = endpoint() or (None, None, None)
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    n = sum(1 for _ in log_dir.glob(f"{role}.*.json")) + 1
    raw = b""
    error = None
    doc = None
    seconds = 0.0
    if base_url is None:
        error = (f"The {role} has no endpoint: styre's pi config names no default model "
                 "with a baseUrl.")
    else:
        body = {"model": model_id, "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens, "temperature": 0, "reasoning_effort": "none",
                "stream": False}
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            f"{base_url}/chat/completions", data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
            error = f"The {role} call failed with HTTP status {e.code}."
        except urllib.error.URLError as e:
            # A connect timeout arrives wrapped in URLError; a read timeout arrives raw.
            if isinstance(e.reason, socket.timeout):
                error = f"The {role} call did not answer within {timeout}s."
            else:
                error = f"The {role} endpoint {base_url} refused the connection."
        except socket.timeout:
            error = f"The {role} call did not answer within {timeout}s."
        except (http.client.HTTPException, OSError):
            error = f"The {role} endpoint {base_url} refused the connection."
        seconds = round(time.monotonic() - started, 1)
        if error is None:
            try:
                doc = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                doc = None
            if not isinstance(doc, dict):
                doc = None
                error = f"The {role} call answered with a body that is not JSON."
        if doc is not None:
            choices = doc.get("choices")
            message = (choices[0].get("message") if isinstance(choices, list)
                       and choices and isinstance(choices[0], dict) else None)
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, str) or not content:
                error = f"The {role} call answered with no message content."
                doc = None
    (log_dir / f"{role}.{n}.json").write_bytes(raw)

    tokens_in = cached_in = tokens_out = 0
    if isinstance(doc, dict):
        usage = doc.get("usage")
        if isinstance(usage, dict):
            tokens_in = _num(usage.get("prompt_tokens"))
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict):
                cached_in = _num(details.get("cached_tokens"))
            tokens_out = _num(usage.get("completion_tokens"))

    ok = error is None
    timeline.event("model_call", role=role, model=model_id,
                   tokens_in=tokens_in, cached_in=cached_in, tokens_out=tokens_out,
                   seconds=seconds, ok=ok, error=error)
    if error:
        print(error, file=sys.stderr)
    return LocalResult(text=doc.get("choices")[0]["message"]["content"] if doc else None,
                       error=error, tokens_in=tokens_in, cached_in=cached_in,
                       tokens_out=tokens_out, seconds=seconds)
