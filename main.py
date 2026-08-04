from pathlib import Path
from urllib.parse import urlparse
import hashlib
import re

from ingestion import discover_via_sitemap, fetch_and_clean


def _sanitize_filename(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/") or "root"
    if parsed.query:
        query_hash = hashlib.sha256(parsed.query.encode("utf-8")).hexdigest()[:8]
        path = f"{path}_{query_hash}"
    if parsed.fragment:
        fragment_hash = hashlib.sha256(parsed.fragment.encode("utf-8")).hexdigest()[:8]
        path = f"{path}_{fragment_hash}"

    filename = f"{parsed.netloc}_{path}.md"
    filename = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)
    return filename[:255]


def _save_markdown(url: str, markdown: str, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    filename = _sanitize_filename(url)
    path = directory / filename
    path.write_text(markdown, encoding="utf-8")
    return path


# Step 1: discover candidate URLs (does not fetch page content)
discovery = discover_via_sitemap("https://loca8t.com")

if not discovery.found:
    print("No sitemap found:", discovery.reason)
else:
    print(f"Found {discovery.total_found} URLs (showing first 5):")
    for url in discovery.urls[:5]:
        print(" -", url)

    # Step 2: this is the review/approval step — in the real product, a
    # developer confirms this list before anything gets fetched. Here we
    # just take a small subset directly.
    sample_urls = discovery.urls[:3]
    # sample_url = ['https://loca8t.com/']
    print(f"Sample URLs to fetch: {sample_urls}")
    # Step 3: fetch and clean
    results = fetch_and_clean(sample_urls)
    print(f"Fetched {len(results)} pages (showing first 3):")
    output_dir = Path(__file__).parent

    for result in results:
        # print(f"\n{result.url} -> {result.status} (via {result.fetch_method})")
        if result.status == "success":
            print("Title:", result.title)
            print(result.content_markdown[:300], "...")
            saved_path = _save_markdown(result.url, result.content_markdown, output_dir)
            print("Saved markdown:", saved_path)
        else:
            print("Reason:", result.error_reason)
