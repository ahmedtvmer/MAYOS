"""Provider measurement for the assistant web search (#976).

Runs a fixed set of Egyptian and Arabic machine and food-price queries
against each configured provider and prints result counts, freshness,
latency and cost, with the top titles for manual quality review. No key
for a provider means it is skipped.

Usage (server):
    WEB_SEARCH_PROVIDER=brave BRAVE_SEARCH_API_KEY=... python \\
        scripts/web_search_provider_measurement.py
    WEB_SEARCH_PROVIDER=tavily TAVILY_API_KEY=... python \\
        scripts/web_search_provider_measurement.py
"""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from service.web_search import (  # noqa: E402
    MAX_RESULTS,
    PROVIDER_PRICE_PER_QUERY,
    _fetch_provider_results,
    _provider_key,
    configured_provider,
)

#: (kind, query, words a good result set should mention)
QUERIES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("machine", "Hammer Strength iso-lateral row machine", ("row", "lat")),
    ("machine", "plate-loaded seated chest press machine", ("chest", "press")),
    ("machine", "seated cable row machine what muscles", ("back", "row")),
    ("machine", "smith machine squat", ("squat", "smith")),
    ("machine", "مكينة تجديف بالكابل في الجيم", ("تجديف", "row")),
    ("machine", "leg press machine muscles worked", ("leg", "press")),
    ("food_price", "سعر القوانص كيلو مصر", ("قوانص", "جنيه", "EGP")),
    ("food_price", "سعر كيلو الفراخ البلدي اليوم مصر", ("فراخ", "جنيه", "EGP")),
    ("food_price", "سعر البيض كرتونة مصر اليوم", ("بيض", "جنيه", "EGP")),
    ("food_price", "سعر كيلو الارز المصري", ("أرز", "جنيه", "EGP")),
    ("food_price", "سعر كيلو العدس في مصر", ("عدس", "جنيه", "EGP")),
    ("food_price", "chicken gizzards price per kg Egypt", ("gizzard", "EGP")),
    ("food_price", "سعر كيلو المكرونة مصر", ("مكرونة", "جنيه", "EGP")),
    ("food_price", "لبن كامل الدسم سعر اللتر مصر", ("لبن", "جنيه", "EGP")),
)


def _run(provider: str, key: str) -> int:
    price = PROVIDER_PRICE_PER_QUERY.get(provider, 0.0)
    latencies: list[float] = []
    covered = 0
    print(f"\n=== {provider} (list price ${price:.3f}/query) ===")
    print(f"{'query':<52} {'n':>2} {'ms':>6}  hits  top result")
    for kind, query, wanted in QUERIES:
        started = time.perf_counter()
        try:
            results = _fetch_provider_results(provider, query, key)[:MAX_RESULTS]
        except Exception as error:
            print(f"{query[:52]:<52}  FAIL {type(error).__name__}")
            continue
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        latencies.append(elapsed_ms)
        haystack = " ".join(
            f"{result.title} {result.snippet}".casefold() for result in results
        )
        hits = [word for word in wanted if word.casefold() in haystack]
        covered += bool(hits)
        top = results[0].title[:60] if results else "—"
        print(f"{query[:52]:<52} {len(results):>2} {elapsed_ms:>6.0f}  {len(hits)}/{len(wanted)}    {top}")
    if latencies:
        print(
            f"\ncoverage: {covered}/{len(QUERIES)} queries returned a result mentioning the topic"
            f"\nlatency ms: median {statistics.median(latencies):.0f},"
            f" p95 {sorted(latencies)[int(len(latencies) * 0.95) - 1]:.0f}"
            f"\nestimated cost: ${len(latencies) * price:.3f} for {len(latencies)} live queries"
        )
    return 0


def main() -> int:
    provider = configured_provider()
    key = _provider_key(provider)
    if not key:
        print(f"No {provider.upper()} API key configured; set the key env var to measure it.")
        return 2
    return _run(provider, key)


if __name__ == "__main__":
    raise SystemExit(main())
