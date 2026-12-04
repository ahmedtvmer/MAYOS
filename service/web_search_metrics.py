"""Fail-soft web-search measurements registered by the API (#976).

Mirrors ``service.inference_metrics``: the agent layer records through a
module hook, the monitoring tile registers the sink at startup, and a
failure anywhere in measurement never affects the answer.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

WEB_SEARCH_OUTCOMES = frozenset(
    {"ok", "cache_hit", "no_results", "refused", "error", "timeout"}
)
_recorder: Callable[[str, str, float, float], None] | None = None


def set_recorder(recorder: Callable[[str, str, float, float], None] | None) -> None:
    """Register the monitoring sink without importing the API layer."""
    global _recorder
    _recorder = recorder


def record_web_search(provider: str, outcome: str, latency_ms: float, cost_usd: float) -> None:
    """Drop failed measurements; monitoring must never affect an answer."""
    try:
        if _recorder is not None:
            _recorder(
                provider,
                outcome if outcome in WEB_SEARCH_OUTCOMES else "error",
                latency_ms,
                cost_usd,
            )
    except Exception:
        logger.warning("Web-search monitoring measurement failed; the answer continues.")
