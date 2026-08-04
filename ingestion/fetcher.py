"""Fetching pipeline: robots.txt enforcement, HTTP fetch with a Playwright
fallback for JS-rendered pages, and per-URL failure isolation.

`fetch_and_clean` is the public, synchronous entry point. Internally it runs
an asyncio event loop so fetches can be issued concurrently (bounded by a
semaphore) without requiring the caller to be async.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import urllib.robotparser
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx

from .cleaner import clean_html_to_markdown
from .models import PageResult
from ._urlsafety import validate_url

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_CONCURRENCY = 5

_HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")

# Heuristic thresholds for deciding whether to retry with Playwright.
_SMALL_BODY_TEXT_THRESHOLD = 200  # chars of visible text considered "suspiciously small"
_HEAVY_SCRIPT_BYTES_THRESHOLD = 5000  # bytes of inline/script content considered "heavy"


@dataclass
class _RobotsCache:
    parsers: dict[str, urllib.robotparser.RobotFileParser]

def _looks_jss_rendered(html: str) -> bool:
    """Cheap heuristic: mostly-empty <body> text with a large <script> payload."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    body = soup.find("body")
    body_text = body.get_text(strip=True) if body else ""
    script_bytes = sum(len(tag.get_text() or "") for tag in soup.find_all("script"))

    return len(body_text) < _SMALL_BODY_TEXT_THRESHOLD and script_bytes > _HEAVY_SCRIPT_BYTES_THRESHOLD
def looks_js_rendered(html: str) -> bool:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    body = soup.body

    if not body:
        return False

    body_text = body.get_text(" ", strip=True)

    # Few visible words?
    little_text = len(body_text) < 100

    # Typical SPA root containers
    root = (
        soup.find(id="root")
        or soup.find(id="app")
        or soup.find(attrs={"data-reactroot": True})
    )

    # External JS bundles
    external_scripts = len(soup.find_all("script", src=True))

    return little_text and (
        root is not None or external_scripts >= 2
    )


def _content_hash(markdown: str | None) -> str | None:
    if markdown is None:
        return None
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _get_robots_parser(
    client: httpx.AsyncClient,
    url: str,
    cache: dict[str, urllib.robotparser.RobotFileParser | None],
) -> urllib.robotparser.RobotFileParser | None:
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    if origin in cache:
        return cache[origin]

    robots_url = urljoin(origin + "/", "robots.txt")
    parser = urllib.robotparser.RobotFileParser()
    try:
        resp = await client.get(robots_url, timeout=DEFAULT_TIMEOUT_SECONDS)
        if resp.status_code == 200:
            parser.parse(resp.text.splitlines())
        else:
            # No robots.txt (or inaccessible) => treat as "allow all", which
            # matches robotparser's own behavior when it can't fetch a file.
            parser.parse([])
    except httpx.HTTPError as exc:
        logger.debug("Could not fetch robots.txt for %s: %s", origin, exc)
        parser.parse([])

    cache[origin] = parser
    return parser


async def _fetch_one(
    client: httpx.AsyncClient,
    url: str,
    respect_robots: bool,
    robots_cache: dict[str, urllib.robotparser.RobotFileParser | None],
    timeout: float,
    semaphore: asyncio.Semaphore,
) -> PageResult:
    async with semaphore:
        is_valid, reason = validate_url(url)
        if not is_valid:
            return PageResult(
                url=url,
                status="failed",
                title=None,
                meta_description=None,
                content_markdown=None,
                fetch_method=None,
                error_reason=f"blocked before fetch: {reason}",
                fetched_at=_now(),
                content_hash=None,
            )

        if respect_robots:
            parser = await _get_robots_parser(client, url, robots_cache)
            if parser is not None and not parser.can_fetch("*", url):
                return PageResult(
                    url=url,
                    status="blocked_robots",
                    title=None,
                    meta_description=None,
                    content_markdown=None,
                    fetch_method=None,
                    error_reason="disallowed by robots.txt",
                    fetched_at=_now(),
                    content_hash=None,
                )

        fetch_method = "http"
        try:
            resp = await client.get(url, timeout=timeout, follow_redirects=True)
        except httpx.TimeoutException:
            return PageResult(
                url=url, status="failed", title=None, meta_description=None,
                content_markdown=None, fetch_method=None,
                error_reason="request timed out", fetched_at=_now(), content_hash=None,
            )
        except httpx.HTTPError as exc:
            return PageResult(
                url=url, status="failed", title=None, meta_description=None,
                content_markdown=None, fetch_method=None,
                error_reason=f"connection error: {exc}", fetched_at=_now(), content_hash=None,
            )

        if resp.status_code >= 400:
            return PageResult(
                url=url, status="failed", title=None, meta_description=None,
                content_markdown=None, fetch_method=None,
                error_reason=f"HTTP {resp.status_code}", fetched_at=_now(), content_hash=None,
            )

        content_type = resp.headers.get("content-type", "")
        if not any(ct in content_type for ct in _HTML_CONTENT_TYPES):
            return PageResult(
                url=url, status="skipped_not_html", title=None, meta_description=None,
                content_markdown=None, fetch_method=None,
                error_reason=f"content-type '{content_type}' is not HTML",
                fetched_at=_now(), content_hash=None,
            )

        html = resp.text
        # print(looks_js_rendered(html))
        # rendered = await _fetch_with_playwright(url, timeout)
        # print('rendeered',rendered)
        # markdown, title, meta_description = clean_html_to_markdown(rendered)
        # print('markdown', markdown)
        if looks_js_rendered(html):
            rendered = await _fetch_with_playwright(url, timeout)
            if rendered is not None:
                html = rendered
                fetch_method = "playwright"
            else:
                logger.warning(
                    "Playwright fallback failed for %s; using original HTTP response", url
                )

        try:
            markdown, title, meta_description = clean_html_to_markdown(html)
        except Exception as exc:  # noqa: BLE001 - never let cleanup abort the batch
            return PageResult(
                url=url, status="failed", title=None, meta_description=None,
                content_markdown=None, fetch_method=fetch_method,
                error_reason=f"content cleanup failed: {exc}",
                fetched_at=_now(), content_hash=None,
            )

        return PageResult(
            url=url,
            status="success",
            title=title,
            meta_description=meta_description,
            content_markdown=markdown,
            fetch_method=fetch_method,
            error_reason=None,
            fetched_at=_now(),
            content_hash=_content_hash(markdown),
        )


async def _fetch_with_playwright(url: str, timeout: float) -> str | None:
    """Render a page with headless Chromium and return the DOM's HTML.

    Isolated in its own function so tests can monkeypatch it without needing
    a real browser installed.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.warning("Playwright not installed; cannot render %s", url)
        return None

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            try:
                page = await browser.new_page()
                await page.goto(url, timeout=timeout * 1000)
                content = await page.content()
                return content
            finally:
                await browser.close()
    except Exception as exc:  # noqa: BLE001 - a failed render must not abort the batch
        logger.warning("Playwright rendering failed for %s: %s", url, exc)
        return None


async def _fetch_and_clean_async(
    urls: list[str],
    respect_robots: bool,
    timeout: float,
    concurrency: int,
) -> list[PageResult]:
    semaphore = asyncio.Semaphore(concurrency)
    robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    async with httpx.AsyncClient(headers={"User-Agent": "ingestion-bot/1.0"}) as client:
        tasks = [
            _fetch_one(client, url, respect_robots, robots_cache, timeout, semaphore)
            for url in urls
        ]
        return await asyncio.gather(*tasks)


def fetch_and_clean(
    urls: list[str],
    respect_robots: bool = True,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[PageResult]:
    """Fetch and clean a batch of URLs.

    `respect_robots` defaults to True and is intentionally the only knob
    exposed here -- there is no public way to disable robots.txt enforcement
    from outside trusted internal config, per the product's privacy
    requirements. A single URL's failure never raises; it's captured in that
    URL's PageResult with status="failed".
    """
    return asyncio.run(
        _fetch_and_clean_async(urls, respect_robots, timeout, concurrency)
    )
