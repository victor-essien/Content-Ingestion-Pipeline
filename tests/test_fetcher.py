"""Tests for ingestion.fetcher."""

from __future__ import annotations

import httpx
import pytest
import respx

from ingestion import fetcher
from ingestion.fetcher import fetch_and_clean

SIMPLE_HTML = """
<html><head><title>T</title></head>
<body><main><h1>Hi</h1><p>Some real content here.</p></main></body></html>
"""

JS_SHELL_HTML = (
    "<html><head><title>App</title></head>"
    "<body><div id='root'></div>"
    f"<script>{'x' * 6000}</script>"
    "</body></html>"
)

RENDERED_HTML = """
<html><head><title>App</title></head>
<body><main><h1>Rendered</h1><p>Content that only exists after JS runs.</p></main></body></html>
"""


@respx.mock
def test_robots_disallow_blocks_specific_path():
    respx.get("https://example.com/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
    )
    respx.get("https://example.com/private/page").mock(
        return_value=httpx.Response(200, text=SIMPLE_HTML, headers={"content-type": "text/html"})
    )
    respx.get("https://example.com/public/page").mock(
        return_value=httpx.Response(200, text=SIMPLE_HTML, headers={"content-type": "text/html"})
    )

    results = fetch_and_clean(
        ["https://example.com/private/page", "https://example.com/public/page"]
    )
    by_url = {r.url: r for r in results}

    assert by_url["https://example.com/private/page"].status == "blocked_robots"
    assert by_url["https://example.com/public/page"].status == "success"


@respx.mock
def test_playwright_fallback_used_for_js_rendered_page(monkeypatch):
    respx.get("https://example.com/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://example.com/app").mock(
        return_value=httpx.Response(200, text=JS_SHELL_HTML, headers={"content-type": "text/html"})
    )

    async def fake_playwright_fetch(url, timeout):
        return RENDERED_HTML

    monkeypatch.setattr(fetcher, "_fetch_with_playwright", fake_playwright_fetch)

    results = fetch_and_clean(["https://example.com/app"])

    assert len(results) == 1
    result = results[0]
    assert result.status == "success"
    assert result.fetch_method == "playwright"
    assert "only exists after JS runs" in result.content_markdown


@respx.mock
def test_batch_continues_when_one_url_times_out():
    respx.get("https://example.com/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://example.com/slow").mock(side_effect=httpx.TimeoutException("timed out"))
    respx.get("https://example.com/fast").mock(
        return_value=httpx.Response(200, text=SIMPLE_HTML, headers={"content-type": "text/html"})
    )

    results = fetch_and_clean(["https://example.com/slow", "https://example.com/fast"])
    by_url = {r.url: r for r in results}

    assert len(results) == 2
    assert by_url["https://example.com/slow"].status == "failed"
    assert "timed out" in by_url["https://example.com/slow"].error_reason
    assert by_url["https://example.com/fast"].status == "success"


@respx.mock
def test_non_html_content_type_is_skipped():
    respx.get("https://example.com/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://example.com/file.pdf").mock(
        return_value=httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})
    )

    results = fetch_and_clean(["https://example.com/file.pdf"])

    assert results[0].status == "skipped_not_html"


def test_ssrf_blocked_url_never_hits_network():
    # No respx mock registered at all -- if the code tried to make a real
    # network call for a blocked address, this test would fail/hang/error
    # rather than returning a clean "failed" result.
    results = fetch_and_clean(["http://127.0.0.1/admin"])

    assert results[0].status == "failed"
    assert "blocked before fetch" in results[0].error_reason
