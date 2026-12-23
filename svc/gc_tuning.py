"""Garbage-collection freeze helper for long-lived process objects (#1134).

Standard-library only. Moves objects that survive startup and initial cache
warmup out of Python's cyclic garbage collector via ``gc.freeze()`` so later
generation-2 collections only scan newly allocated objects.
"""

from __future__ import annotations

import gc
import os
import time

from utils.logger import MayosLogger

logger = MayosLogger().get_logger(__name__)

_DISABLED_VALUES = frozenset({"0", "false", "off", "no"})


def is_gc_freeze_enabled() -> bool:
    """Return True unless disabled by SKIP_LLM_LOAD or MAYOS_GC_FREEZE."""
    if os.getenv("SKIP_LLM_LOAD") == "true":
        return False
    raw = os.getenv("MAYOS_GC_FREEZE")
    if raw is None:
        return True
    return raw.strip().lower() not in _DISABLED_VALUES


def freeze_long_lived_objects(*, collect: bool, stage: str) -> None:
    """Freeze currently tracked objects so future full collections skip them.

    Does nothing when disabled. Never raises: logs any error and returns.
    """
    if not is_gc_freeze_enabled():
        return
    try:
        started = time.monotonic()
        if collect:
            gc.collect()
        gc.freeze()
        elapsed_ms = (time.monotonic() - started) * 1000.0
        logger.info(
            "GC freeze complete (stage=%s frozen=%d elapsed_ms=%.1f).",
            stage,
            gc.get_freeze_count(),
            elapsed_ms,
        )
    except Exception:
        logger.exception("GC freeze failed (stage=%s).", stage)
