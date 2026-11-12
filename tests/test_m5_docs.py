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
