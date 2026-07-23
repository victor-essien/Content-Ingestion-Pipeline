"""HTML cleanup and Markdown conversion.

Strips boilerplate (nav, header, footer, scripts, styles, cookie banners),
locates the main content area, and converts it to Markdown so downstream
chunking can split on heading structure.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup
from markdownify import markdownify as md_convert

# Tags that are never part of "main content".
_STRIP_TAGS = ["nav", "header", "footer", "script", "style", "aside", "noscript"]

# Class/id substrings commonly used for cookie banners, ads, and other
# boilerplate that isn't caught by tag stripping alone.
_STRIP_CLASS_PATTERNS = [
    "cookie", "consent", "gdpr", "advert", "ad-container", "ads-",
    "banner", "popup", "modal", "subscribe", "newsletter-signup",
    "social-share", "sidebar",
]


def _strip_boilerplate(soup: BeautifulSoup) -> None:
    for tag_name in _STRIP_TAGS:
        for tag in soup.find_all(tag_name):
            tag.decompose()

    pattern = re.compile("|".join(_STRIP_CLASS_PATTERNS), re.IGNORECASE)
    for tag in soup.find_all(class_=pattern):
        tag.decompose()
    for tag in soup.find_all(id=pattern):
        tag.decompose()


def _find_main_content(soup: BeautifulSoup):
    """Locate the main content node.

    Prefers <main> or <article>. Falls back to a readability-style heuristic:
    the element with the largest amount of direct text among block-level
    candidates.
    """
    main = soup.find("main")
    if main is not None:
        return main

    article = soup.find("article")
    if article is not None:
        return article

    candidates = soup.find_all(["div", "section"])
    if not candidates:
        return soup.body or soup

    best = max(candidates, key=lambda tag: len(tag.get_text(strip=True)), default=None)
    if best is not None and len(best.get_text(strip=True)) > 0:
        return best

    return soup.body or soup


def extract_title_and_description(soup: BeautifulSoup) -> tuple[str | None, str | None]:
    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else None

    meta_desc_tag = soup.find("meta", attrs={"name": "description"})
    meta_description = None
    if meta_desc_tag is not None:
        meta_description = meta_desc_tag.get("content", "").strip() or None

    return title, meta_description


def clean_html_to_markdown(html: str) -> tuple[str, str | None, str | None]:
    """Clean raw HTML and convert the main content to Markdown.

    Returns (content_markdown, title, meta_description).
    """
    soup = BeautifulSoup(html, "lxml")

    title, meta_description = extract_title_and_description(soup)

    _strip_boilerplate(soup)

    main_content = _find_main_content(soup)

    # heading_style="ATX" preserves "# Heading" style markdown, which keeps
    # h1-h4 structure intact for downstream heading-based chunking.
    markdown = md_convert(str(main_content), heading_style="ATX")

    # Collapse excessive blank lines left behind by stripped elements.
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()

    return markdown, title, meta_description
