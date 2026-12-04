"""Catalog-side web-search cache: public results keyed by normalized query (#976).

One row per (provider, normalized query). The payload is a JSON list of
public results — machine names, snippets, links, dates — never personal data:
the query has already passed the service-layer privacy guard before it can
reach this cache. Rows are pruned after 7 days; a read past the age limit
counts as a miss and overwrites the row on the next write.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

#: Results are public facts but prices go stale; a week keeps them honest (#976).
WEB_SEARCH_CACHE_TTL_DAYS = 7
#: Amortized prune, like ``model_limit_hits``: one sweep per N writes.
_PRUNE_EVERY_WRITES = 25


class RegistryWebSearchCacheMixin:
    """Read/write access to the shared web-search result cache."""

    _web_search_cache_writes = 0

    def get_cached_web_search(self, cache_key: str) -> list[dict[str, Any]] | None:
        """The cached result list, or ``None`` on a miss (absent or too old)."""
        self.ensure_account_schema()
        cutoff = (datetime.now(UTC) - timedelta(days=WEB_SEARCH_CACHE_TTL_DAYS)).isoformat()
        with self._catalog_lock:
            row = self.catalog_conn.execute(
                "SELECT payload_json FROM web_search_cache WHERE cache_key = ? AND created_at >= ?",
                (str(cache_key), cutoff),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(str(row[0]))
        except (ValueError, TypeError):
            return None
        return payload if isinstance(payload, list) else None

    def set_cached_web_search(
        self, cache_key: str, provider: str, results: list[dict[str, Any]]
    ) -> None:
        """Stores one public result list; failures never break the search."""
        self.ensure_account_schema()
        try:
            with self._catalog_lock:
                self.catalog_conn.execute(
                    "INSERT OR REPLACE INTO web_search_cache (cache_key, provider, payload_json, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        str(cache_key),
                        str(provider),
                        json.dumps(results, ensure_ascii=False),
                        datetime.now(UTC).isoformat(),
                    ),
                )
                self._commit_catalog()
        except sqlite3.Error:
            return
        RegistryWebSearchCacheMixin._web_search_cache_writes += 1
        if RegistryWebSearchCacheMixin._web_search_cache_writes % _PRUNE_EVERY_WRITES == 0:
            self.prune_web_search_cache()

    def prune_web_search_cache(self) -> None:
        """Drops rows past the 7-day age; called amortized, safe to call directly."""
        cutoff = (datetime.now(UTC) - timedelta(days=WEB_SEARCH_CACHE_TTL_DAYS)).isoformat()
        try:
            with self._catalog_lock:
                self.catalog_conn.execute(
                    "DELETE FROM web_search_cache WHERE created_at < ?", (cutoff,)
                )
                self._commit_catalog()
        except sqlite3.Error:
            return
