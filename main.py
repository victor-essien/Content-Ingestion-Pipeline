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
