"""The curator: one local-model completion that keeps the repository's memory.

After a phase's gate is green, `curate()` sends the memory as it is, the phase's
`notes-next.md` and its new decisions lines to the builder's own model, and returns the
whole new `docs/memory.md`. A memory that fails `check()` (empty or over the limit) is
refused once, with the reason in a retry. A retry that is still over the limit is cut to
it by `trim()`: the model does not count characters (in the first benchmark with a
curator, 6 updates were refused at 4,043 to 4,513 characters and one design's memory
stopped at its second phase), and losing a few bullets costs less than losing the whole
update. An empty answer, or one `trim()` cannot cut, leaves the memory as it was.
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


def _sections(lines) -> list[list[int]]:
    """The bullet line numbers of each section, in order; lines before a heading are one."""
    out = [[]]
    for i, ln in enumerate(lines):
        if ln.startswith("## "):
            out.append([])
        elif ln.startswith("- "):
            out[-1].append(i)
    return out


def trim(text) -> tuple[str | None, int]:
    """`text` cut to the limit: the last bullet of the section with the most bullets goes,
    one at a time, the later section on a tie. Returns the text and how many bullets went,
    or `(None, 0)` when there is no bullet left to drop."""
    lines, dropped = text.splitlines(), 0
    while len("\n".join(lines)) > MEMORY_LIMIT:
        longest = max(reversed(_sections(lines)), key=len)
        if not longest:
            return None, 0
        del lines[longest[-1]]
        dropped += 1
    return "\n".join(lines), dropped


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
    # A refused memory gets the refusal back in its prompt and one more try. A count of
    # bullets to remove is something the model can act on; a count of characters is not.
    bullets = [ln for ln in text.splitlines() if ln.startswith("- ")]
    if bullets and len(text) > MEMORY_LIMIT:
        each = sum(map(len, bullets)) / len(bullets)
        sentence += (f" Remove at least {int((len(text) - MEMORY_LIMIT) / each) + 3} bullets: "
                     "the ones a later phase needs least.")
    result = complete("curator", prompt + "\n\nYour memory was refused: " + sentence,
                      timeline=timeline, log_dir=log_dir)
    if result.error:
        return None, result.error
    text = _unfence(result.text)
    sentence = check(text)
    if sentence is None:
        return text, None
    trimmed, dropped = trim(text) if text else (None, 0)
    if trimmed is None:
        return None, sentence
    timeline.event("memory_trimmed", chars=len(text), dropped=dropped)
    return trimmed, None
