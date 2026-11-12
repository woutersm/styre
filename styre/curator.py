"""The curator: one local-model completion that keeps the repository's memory.

After a phase's gate is green, `curate()` sends the memory as it is, the phase's
`notes-next.md` and its new decisions lines to the builder's own model, and returns the
whole new `docs/memory.md`. A memory that fails `check()` (empty or over the limit) is
refused once, with the reason in a retry; a second refusal stops, and the memory stays
as it was.
"""
from __future__ import annotations

from pathlib import Path

from styre.local import complete
from styre.prompts import curator_prompt

MEMORY = Path("docs/memory.md")
MEMORY_LIMIT = 4000


def read_memory() -> str:
    """The memory as it stands, `\"\"` when the file is missing."""
    try:
        return MEMORY.read_text(encoding="utf-8")
    except OSError:
        return ""


def check(text) -> str | None:
    """None for a good memory, else one English sentence: empty or over the limit."""
    if not text:
        return "The memory is empty."
    if len(text) > MEMORY_LIMIT:
        return (f"The memory is {len(text):,} characters; the limit is "
                f"{MEMORY_LIMIT:,}.")
    return None


def _unfence(text) -> str:
    """Strip one surrounding code fence, if the model wrapped its answer in one."""
    stripped = text.strip()
    fence = "`" * 3
    lines = stripped.splitlines()
    if len(lines) >= 2 and lines[0].strip().startswith(fence) and lines[-1].strip() == fence:
        return "\n".join(lines[1:-1]).strip()
    return stripped


def curate(memory, notes, decisions, *, timeline, log_dir) -> tuple[str | None, str | None]:
    """One curated memory: `(text, None)` or `(None, error)`, the error one sentence."""
    prompt = curator_prompt(memory, notes, decisions)
    result = complete("curator", prompt, timeline=timeline, log_dir=log_dir)
    if result.error:
        return None, result.error
    text = _unfence(result.text)
    sentence = check(text)
    if sentence is None:
        return text, None
    # A refused memory gets the refusal back in its prompt and one more try.
    result = complete("curator", prompt + "\n\nYour memory was refused: " + sentence,
                      timeline=timeline, log_dir=log_dir)
    if result.error:
        return None, result.error
    text = _unfence(result.text)
    sentence = check(text)
    return (text, None) if sentence is None else (None, sentence)
