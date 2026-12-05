from styre.agents import AGENTS_BODY, write_agents_file
from styre.config import BEGIN, END


def test_writes_a_fresh_file(tmp_path):
    p = tmp_path / "AGENTS.md"
    assert write_agents_file(p) is True  # True means "the project had none"
    text = p.read_text(encoding="utf-8")
    assert text.startswith(BEGIN) and END in text
    assert "unmet_criteria" in text
    assert "write them first" in text  # the listed tests precede the implementation


def test_a_new_file_points_at_a_claude_md_it_would_hide(tmp_path):
    """pi loads AGENTS.md before CLAUDE.md, one file per directory: the file styre creates
    must send the builder to the project's own rules."""
    (tmp_path / "CLAUDE.md").write_text("# House rules\n", encoding="utf-8")
    p = tmp_path / "AGENTS.md"
    assert write_agents_file(p) is True
    text = p.read_text(encoding="utf-8")
    assert text.startswith("This repository's own rules are in `CLAUDE.md`")
    assert text.count(BEGIN) == 1
    write_agents_file(p)
    assert p.read_text(encoding="utf-8") == text  # a refresh keeps the pointer, once


def test_existing_text_is_kept_and_the_block_appended(tmp_path):
    p = tmp_path / "AGENTS.md"
    p.write_text("# House rules\n\nUse tabs.\n", encoding="utf-8")
    assert write_agents_file(p) is False
    text = p.read_text(encoding="utf-8")
    assert text.startswith("# House rules")
    assert text.count(BEGIN) == 1


def test_only_the_block_is_replaced_on_refresh(tmp_path):
    p = tmp_path / "AGENTS.md"
    p.write_text(f"before\n\n{BEGIN}\nstale\n{END}\n\nafter\n", encoding="utf-8")
    write_agents_file(p)
    text = p.read_text(encoding="utf-8")
    assert "stale" not in text
    assert text.startswith("before") and text.rstrip().endswith("after")
    assert text.count(BEGIN) == 1 and text.count(END) == 1


def test_refresh_is_idempotent(tmp_path):
    p = tmp_path / "AGENTS.md"
    write_agents_file(p)
    first = p.read_text(encoding="utf-8")
    write_agents_file(p)
    assert p.read_text(encoding="utf-8") == first == AGENTS_BODY


def test_the_block_tells_the_agent_to_read_narrowly():
    """Tool results are the largest thing in a phase's context — 32-45% of a measured one —
    and throughput falls as context grows, so how the agent reads is a speed rule, not
    housekeeping."""
    assert "Read narrowly" in AGENTS_BODY
    assert "grep" in AGENTS_BODY


def test_the_block_says_to_append_to_the_decision_log_without_reading_it():
    """It is append-only and addressed to nobody in the run. Reading it was the single
    largest tool result of a measured run, ~14,000 tokens in one call, and it only grows."""
    assert "without reading it" in AGENTS_BODY


def test_the_block_says_never_to_edit_an_acceptance_test():
    """The files come from the approved design and styre writes them back before each of its
    gate runs, so an edit would only cost a fix round — and a contradiction is a BLOCKED.
    """
    assert "Never edit one" in AGENTS_BODY
    assert "contradicts the phase text" in AGENTS_BODY
    assert "BLOCKED" in AGENTS_BODY
