"""Discovery of pages to ingest: via sitemap.xml or a manually supplied list.

Neither function in this module fetches page *content* -- they only resolve
the set of URLs to process. Per the product's privacy requirements, the
sitemap URL list must be shown to the developer for explicit review/approval
before `fetch_and_clean` is ever called on it.
"""

from __future__ import annotations

import fnmatch
import logging
from urllib.parse import urljoin, urlparse

import httpx
from lxml import etree

from .models import ManualDiscoveryResult, SitemapDiscoveryResult
from ._urlsafety import validate_url

logger = logging.getLogger(__name__)

DEFAULT_MAX_URLS = 500
_REQUEST_TIMEOUT = 15.0

# Namespaces used by the sitemap protocol (sitemaps.org).
_SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def _find_sitemap_url_from_robots(robots_text: str) -> str | None:
    """Extract the first 'Sitemap:' directive from a robots.txt body."""
    for line in robots_text.splitlines():
        line = line.strip()
        if line.lower().startswith("sitemap:"):
            return line.split(":", 1)[1].strip()
    return None


def _fetch_text(client: httpx.Client, url: str) -> str | None:
    try:
        resp = client.get(url, timeout=_REQUEST_TIMEOUT, follow_redirects=True)
        if resp.status_code == 200:
            return resp.text
        return None
    except httpx.HTTPError as exc:
        logger.debug("Failed to fetch %s: %s", url, exc)
        return None


def _parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[str]]:
    """Parse a sitemap XML document.

    Returns (page_urls, child_sitemap_urls). Exactly one of the two lists
    will be populated depending on whether this is a <urlset> or a
    <sitemapindex>.
    """
    try:
        root = etree.fromstring(xml_text.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        logger.warning("Malformed sitemap XML: %s", exc)
        return [], []

    tag = etree.QName(root).localname

    if tag == "sitemapindex":
        child_urls = [
            loc.text.strip()
            for loc in root.findall(".//sm:sitemap/sm:loc", namespaces=_SITEMAP_NS)
            if loc.text
        ]
        return [], child_urls

    if tag == "urlset":
        page_urls = [
            loc.text.strip()
            for loc in root.findall(".//sm:url/sm:loc", namespaces=_SITEMAP_NS)
            if loc.text
        ]
        return page_urls, []

    logger.warning("Unrecognized sitemap root element: %s", tag)
    return [], []


def _matches_any(url: str, patterns: list[str]) -> bool:
    path = urlparse(url).path or "/"
    return any(fnmatch.fnmatch(path, pattern) for pattern in patterns)


def discover_via_sitemap(
    root_url: str,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
    max_urls: int = DEFAULT_MAX_URLS,
    client: httpx.Client | None = None,
) -> SitemapDiscoveryResult:
    """Discover pages via robots.txt / sitemap.xml.

    Does NOT fetch page content. The returned URL list is meant to be shown
    to a developer for review before `fetch_and_clean` is called.
    """
    root_url = root_url.rstrip("/")
    print(f"Discovering sitemap for {root_url} (max {max_urls} URLs)")
    owns_client = client is None
    client = client or httpx.Client(
         headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 "
                    "(KHTML, like Gecko) "
                    "Chrome/120 Safari/537.36"
                ),
                "Accept": (
                    "text/html,application/xhtml+xml,"
                    "application/xml;q=0.9,*/*;q=0.8"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
            follow_redirects=True,
            timeout=20,
    )
    print(f"Using HTTP client {client.__class__.__name__} (owns_client={owns_client})")

    try:
        robots_url = f"{root_url}/robots.txt"
        sitemap_url: str | None = None

        robots_text = _fetch_text(client, robots_url)
        if robots_text:
            declared = _find_sitemap_url_from_robots(robots_text)
            print(f"Found sitemap directive in robots.txt: {declared}")
            if declared:
                # Sitemap directives may be relative or absolute.
                sitemap_url = urljoin(root_url + "/", declared)

        if not sitemap_url:
            fallback_url = f"{root_url}/sitemap.xml"

            fallback_text = _fetch_text(client, fallback_url)

            print(
                 f"Sitemap check: {fallback_url}, "
                 f"found={fallback_text is not None}, "
                 f"length={len(fallback_text) if fallback_text else 0}"
            )
            if fallback_text is not None:
                sitemap_url = fallback_url
            

        if not sitemap_url:
            return SitemapDiscoveryResult(
                found=False,
                sitemap_url=None,
                urls=[],
                total_found=0,
                truncated=False,
                reason="no sitemap found at robots.txt or /sitemap.xml",
            )

        xml_text = _fetch_text(client, sitemap_url)
        if xml_text is None:
            return SitemapDiscoveryResult(
                found=False,
                sitemap_url=sitemap_url,
                urls=[],
                total_found=0,
                truncated=False,
                reason=f"sitemap URL {sitemap_url} could not be fetched",
            )

        page_urls, child_sitemap_urls = _parse_sitemap_xml(xml_text)

        # Recurse exactly one level into a sitemap index.
        for child_url in child_sitemap_urls:
            child_text = _fetch_text(client, child_url)
            if child_text is None:
                logger.warning("Could not fetch child sitemap %s", child_url)
                continue
            child_pages, _grandchild_sitemaps = _parse_sitemap_xml(child_text)
            page_urls.extend(child_pages)

        # Deduplicate, preserving order.
        seen: set[str] = set()
        deduped: list[str] = []
        for u in page_urls:
            if u not in seen:
                seen.add(u)
                deduped.append(u)

        if include_patterns:
            deduped = [u for u in deduped if _matches_any(u, include_patterns)]
        if exclude_patterns:
            deduped = [u for u in deduped if not _matches_any(u, exclude_patterns)]

        total_found = len(deduped)
        truncated = total_found > max_urls
        final_urls = deduped[:max_urls]

        return SitemapDiscoveryResult(
            found=True,
            sitemap_url=sitemap_url,
            urls=final_urls,
            total_found=total_found,
            truncated=truncated,
            reason=None,
        )
    finally:
        if owns_client:
            client.close()


def discover_via_manual_urls(urls: list[str]) -> ManualDiscoveryResult:
    """Validate and deduplicate a manually supplied list of URLs.

    Rejects malformed URLs, non-http(s) schemes, and internal/private
    addresses (SSRF protection). Invalid URLs are never silently dropped --
    they're returned with a reason so the caller can surface them.
    """
    seen: set[str] = set()
    valid_urls: list[str] = []
    invalid_urls: list[dict] = []

    for url in urls:
        if url in seen:
            continue
        seen.add(url)

        is_valid, reason = validate_url(url)
        if is_valid:
            valid_urls.append(url)
        else:
            invalid_urls.append({"url": url, "reason": reason})

    return ManualDiscoveryResult(valid_urls=valid_urls, invalid_urls=invalid_urls)
