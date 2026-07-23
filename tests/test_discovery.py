"""Tests for ingestion.discovery."""

from __future__ import annotations

import httpx
import pytest
import respx

from ingestion.discovery import (
    DEFAULT_MAX_URLS,
    discover_via_manual_urls,
    discover_via_sitemap,
)

ROOT = "https://example.com"

SITEMAP_INDEX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.com/sitemap-pages.xml</loc></sitemap>
  <sitemap><loc>https://example.com/sitemap-blog.xml</loc></sitemap>
</sitemapindex>
"""

CHILD_SITEMAP_PAGES_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/</loc></url>
  <url><loc>https://example.com/docs/intro</loc></url>
  <url><loc>https://example.com/docs/advanced</loc></url>
</urlset>
"""

CHILD_SITEMAP_BLOG_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/blog/post-1</loc></url>
  <url><loc>https://example.com/blog/post-2</loc></url>
</urlset>
"""

FLAT_URLSET_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/a</loc></url>
  <url><loc>https://example.com/b</loc></url>
  <url><loc>https://example.com/a</loc></url>
</urlset>
"""


@respx.mock
def test_sitemapindex_recurses_into_child_sitemaps():
    respx.get(f"{ROOT}/robots.txt").mock(
        return_value=httpx.Response(200, text=f"Sitemap: {ROOT}/sitemap.xml\n")
    )
    respx.get(f"{ROOT}/sitemap.xml").mock(
        return_value=httpx.Response(200, text=SITEMAP_INDEX_XML)
    )
    respx.get(f"{ROOT}/sitemap-pages.xml").mock(
        return_value=httpx.Response(200, text=CHILD_SITEMAP_PAGES_XML)
    )
    respx.get(f"{ROOT}/sitemap-blog.xml").mock(
        return_value=httpx.Response(200, text=CHILD_SITEMAP_BLOG_XML)
    )

    result = discover_via_sitemap(ROOT)

    assert result.found is True
    assert result.total_found == 5
    assert "https://example.com/docs/intro" in result.urls
    assert "https://example.com/blog/post-1" in result.urls
    assert result.truncated is False


@respx.mock
def test_sitemap_not_found_returns_reason():
    respx.get(f"{ROOT}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{ROOT}/sitemap.xml").mock(return_value=httpx.Response(404))

    result = discover_via_sitemap(ROOT)

    assert result.found is False
    assert result.urls == []
    assert "no sitemap found" in result.reason


@respx.mock
def test_include_and_exclude_patterns_exclude_wins_on_overlap():
    respx.get(f"{ROOT}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{ROOT}/sitemap.xml").mock(
        return_value=httpx.Response(
            200,
            text="""<?xml version="1.0"?>
            <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <url><loc>https://example.com/docs/intro</loc></url>
              <url><loc>https://example.com/docs/internal-draft</loc></url>
              <url><loc>https://example.com/blog/post-1</loc></url>
            </urlset>""",
        )
    )

    # "docs/internal-draft" matches both include (/docs/*) and exclude
    # (/docs/internal-*) -- exclude must win.
    result = discover_via_sitemap(
        ROOT,
        include_patterns=["/docs/*"],
        exclude_patterns=["/docs/internal-*"],
    )

    assert result.found is True
    assert result.urls == ["https://example.com/docs/intro"]


@respx.mock
def test_max_urls_truncation():
    urls_xml_entries = "".join(
        f"<url><loc>https://example.com/page-{i}</loc></url>" for i in range(10)
    )
    respx.get(f"{ROOT}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{ROOT}/sitemap.xml").mock(
        return_value=httpx.Response(
            200,
            text=f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls_xml_entries}</urlset>',
        )
    )

    result = discover_via_sitemap(ROOT, max_urls=3)

    assert result.total_found == 10
    assert len(result.urls) == 3
    assert result.truncated is True


def test_manual_urls_mix_of_valid_invalid_and_internal():
    urls = [
        "https://example.com/page1",
        "not a url",
        "ftp://example.com/file",
        "http://127.0.0.1/admin",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/router",
        "https://example.com/page1",  # duplicate, should be silently deduped
    ]

    result = discover_via_manual_urls(urls)

    assert result.valid_urls == ["https://example.com/page1"]
    invalid_map = {item["url"]: item["reason"] for item in result.invalid_urls}
    assert "not a url" in invalid_map
    assert "ftp://example.com/file" in invalid_map
    assert "scheme" in invalid_map["ftp://example.com/file"]
    assert "internal" in invalid_map["http://127.0.0.1/admin"].lower()
    assert "internal" in invalid_map["http://10.0.0.5/internal"].lower()
    assert "internal" in invalid_map["http://192.168.1.1/router"].lower()
