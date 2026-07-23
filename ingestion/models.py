"""Data models shared across the ingestion package.

These are plain dataclasses (not pydantic) to keep the module dependency-light
and because the shapes here are simple, internal transport objects rather than
externally-validated API payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class PageResult:
    """Result of fetching and cleaning a single URL."""

    url: str
    status: str  # "success" | "skipped_not_html" | "blocked_robots" | "failed"
    title: str | None
    meta_description: str | None
    content_markdown: str | None  # None if status != "success"
    fetch_method: str | None  # "http" | "playwright"
    error_reason: str | None  # populated when status != "success"
    fetched_at: datetime
    content_hash: str | None  # sha256 of content_markdown, for change detection


@dataclass
class SitemapDiscoveryResult:
    """Result of attempting sitemap-based discovery."""

    found: bool
    sitemap_url: str | None
    urls: list[str] = field(default_factory=list)
    total_found: int = 0
    truncated: bool = False
    reason: str | None = None


@dataclass
class ManualDiscoveryResult:
    """Result of validating a manually supplied URL list."""

    valid_urls: list[str] = field(default_factory=list)
    invalid_urls: list[dict] = field(default_factory=list)  # [{"url": str, "reason": str}]
