# ingestion

Discovery, fetching, and cleanup of web pages for a content-ingestion
pipeline. This module does **not** do embedding, chunking, or storage —
it produces a list of `PageResult` objects (clean Markdown + metadata) for
a downstream module to consume.

## 1. Prerequisites

- **Python 3.11+**
- **Playwright needs its own browser binaries**, installed separately from
  the `pip install`. Installing the `playwright` Python package is not
  enough — you must also run `playwright install chromium` (see Setup
  below). Skipping this step is the most common reason this module fails
  on a fresh machine.

## 2. Setup

```bash
# Clone/enter the project directory
git clone <repo-url> ingestion-service
cd ingestion-service

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install Playwright's browser binary (chromium only, to keep the install light)
playwright install chromium
```

## 3. Environment variables

None are required to run with defaults. The following function parameters
can be overridden in code (there are no env vars for these — pass them
explicitly if you need non-default values):

| Parameter | Where | Default | Purpose |
|---|---|---|---|
| `timeout` | `fetch_and_clean` | `15.0` (seconds) | Per-request HTTP/Playwright timeout |
| `concurrency` | `fetch_and_clean` | `5` | Max concurrent fetches in a batch |
| `max_urls` | `discover_via_sitemap` | `500` | Cap on URLs returned before truncation |
| `respect_robots` | `fetch_and_clean` | `True` | Enforce robots.txt disallow rules (cannot be disabled from a public API) |

## 4. Running the test suite

Run the full suite:

```bash
pytest tests/ -v
```

Run a single file during development:

```bash
pytest tests/test_fetcher.py -v
```

Tests use [`respx`](https://lundberg.github.io/respx/) to mock HTTP calls
and monkeypatch the Playwright fallback, so no real network access or
browser binary is needed to run them.

## 5. Running it manually

This end-to-end snippet discovers a sitemap, prints the URL list, fetches a
small subset, and prints one cleaned result — useful to sanity-check the
whole pipeline on your machine.

```python
from ingestion import discover_via_sitemap, fetch_and_clean

# Step 1: discover candidate URLs (does not fetch page content)
discovery = discover_via_sitemap("https://example.com")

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

    # Step 3: fetch and clean
    results = fetch_and_clean(sample_urls)

    for result in results:
        print(f"\n{result.url} -> {result.status} (via {result.fetch_method})")
        if result.status == "success":
            print("Title:", result.title)
            print(result.content_markdown[:300], "...")
        else:
            print("Reason:", result.error_reason)
```

## 6. Troubleshooting

**`playwright._impl._api_types.Error: Executable doesn't exist...`**
The `playwright` pip package was installed but the browser binary wasn't.
Run `playwright install chromium` (see Setup, step 2).

**SSL / certificate errors on some corporate networks**
Corporate proxies that do TLS inspection often present a certificate that
`httpx`'s default trust store doesn't recognize. Point `httpx` (and
Playwright, if it also fails) at your organization's CA bundle, typically
via the `SSL_CERT_FILE` environment variable, or ask your IT/security team
for the correct bundle path. Avoid disabling certificate verification —
that reopens the SSRF/MITM risks this module is built to guard against.

**A page keeps returning `status: "failed"` with a timeout reason**
This usually means the target site is slow to respond or is rate-limiting
concurrent connections from your IP. Try lowering `concurrency` (e.g. to 2)
and/or raising `timeout` (e.g. to 30) when calling `fetch_and_clean`. If
only a couple of specific URLs fail, check whether the site is blocking
non-browser user agents.

## 7. Project structure

```
ingestion/
├── __init__.py       # Public API: discover_via_sitemap, discover_via_manual_urls, fetch_and_clean
├── models.py          # PageResult, SitemapDiscoveryResult, ManualDiscoveryResult dataclasses
├── discovery.py        # Sitemap parsing + manual URL validation (no page fetching)
├── fetcher.py         # HTTP fetch, robots.txt enforcement, Playwright fallback, concurrency control
├── cleaner.py          # HTML boilerplate stripping + Markdown conversion
└── _urlsafety.py       # Shared SSRF/URL validation used by discovery.py and fetcher.py

tests/
├── test_discovery.py
├── test_fetcher.py
├── test_cleaner.py
└── fixtures/
    └── sample.html     # Sample HTML used to verify cleanup behavior
```
