"""Tests for ingestion.cleaner."""

from __future__ import annotations

from pathlib import Path

from ingestion.cleaner import clean_html_to_markdown

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample.html"


def test_cleanup_strips_boilerplate_and_preserves_headings():
    html = FIXTURE_PATH.read_text()

    markdown, title, meta_description = clean_html_to_markdown(html)

    assert title == "Sample Page Title"
    assert meta_description == "A sample page for testing cleanup."

    # Real content and heading structure should survive.
    assert "# Main Heading" in markdown
    assert "## Sub Heading" in markdown
    assert "first paragraph of real content" in markdown
    assert "more real content under the sub heading" in markdown

    # Boilerplate should be gone.
    assert "cookies" not in markdown.lower()
    assert "Copyright 2026" not in markdown
    assert "Related links go here" not in markdown
    assert "tracking pixel" not in markdown
    assert "Home" not in markdown  # nav link text
