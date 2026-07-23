"""Multi-tenant content-ingestion discovery and fetch pipeline.

Public API:
    discover_via_sitemap(root_url, include_patterns=None, exclude_patterns=None, max_urls=500)
    discover_via_manual_urls(urls)
    fetch_and_clean(urls, respect_robots=True)

See README.md for setup and usage examples.
"""

from .discovery import discover_via_manual_urls, discover_via_sitemap
from .fetcher import fetch_and_clean
from .models import ManualDiscoveryResult, PageResult, SitemapDiscoveryResult

__all__ = [
    "discover_via_sitemap",
    "discover_via_manual_urls",
    "fetch_and_clean",
    "PageResult",
    "SitemapDiscoveryResult",
    "ManualDiscoveryResult",
]
