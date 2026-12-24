"""Crowdsourced Players' food prices: catalog sync and median resolution (ADR 132, #1158).

Privacy rule: only the median shop price (and converted plan price), the count
of Players, and the newest date (YYYY-MM-DD) may leave this module. No single
Player's price, account id, or username may appear in any response, log,
analytics event, or model prompt.
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from core.food_buying import (
    FoodBuyingEntry,
    food_ids_for_buy_name,
    get_food_buying,
    plan_price_from_bought,
)
from service.schedule import timezone_for_versions
from utils.env_flags import env_flag

logger = logging.getLogger(__name__)

PLAYERS_PRICES_ENABLED_ENV = "PLAYERS_PRICES_ENABLED"
MIN_PLAYERS_FOR_PRICE = 5
PRICE_WINDOW_DAYS = 60
OUTLIER_MIN_RATIO = 0.5
OUTLIER_MAX_RATIO = 2.0
CAIRO_TIMEZONE = "Africa/Cairo"


def players_prices_enabled() -> bool:
    """Off switch ``PLAYERS_PRICES_ENABLED``, default on."""
    return env_flag(PLAYERS_PRICES_ENABLED_ENV, default=True)


def _expected_bought_unit(entry: FoodBuyingEntry) -> str:
    return "unit" if entry.buy_unit == "egg" else "kg"


def _parse_utc(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _mayos_shop_price(
    listed: dict[str, Any] | None,
    entry: FoodBuyingEntry,
) -> float | None:
    if listed is None or entry.bought_per_plan_gram is None:
        return None
    plan_price = float(listed["price_egp"])
    listed_unit = str(listed["unit"])
    factor = entry.bought_per_plan_gram
    if entry.buy_unit == "egg":
        return plan_price if listed_unit == "unit" else plan_price / (factor * 1000.0)
    return plan_price / factor


def is_cairo_timezone(ledger: Any) -> bool:
    """True when the Player's latest training schedule timezone is Africa/Cairo."""
    versions = ledger.list_training_schedules(ledger.ledger_id)
    if not versions:
        return False
    return timezone_for_versions(versions, "") == CAIRO_TIMEZONE


def _eligible_override_row(override: dict[str, Any]) -> tuple[str, float, str, str] | None:
    if str(override.get("basis") or "plan") != "bought":
        return None
    food_id = str(override.get("food_id") or "").strip()
    entry = get_food_buying(food_id)
    if entry is None or entry.bought_per_plan_gram is None:
        return None
    unit = str(override.get("unit") or "").strip()
    if unit != _expected_bought_unit(entry):
        return None
    try:
        price = float(override["price_egp"])
    except (TypeError, ValueError, KeyError):
        return None
    if price <= 0:
        return None
    set_at = str(override.get("updated_at") or "").strip()
    if not set_at:
        return None
    return (food_id, price, unit, set_at)


def sync_player_price_change(
    db: Any,
    account_id: str | None,
    ledger: Any,
    food_id: str,
) -> None:
    """Best-effort mirror of one Player's changed food price(s) into the catalog.

    The ledger stays the source of truth: any catalog failure is swallowed and
    logged without personal data, never failing the Player's save or delete.
    """
    if db is None or not account_id or ledger is None:
        return
    try:
        cleaned_id = str(food_id).strip()
        if not cleaned_id:
            return
        entry = get_food_buying(cleaned_id)
        group_ids = (
            list(food_ids_for_buy_name(entry.buy_name_en))
            if entry is not None
            else [cleaned_id]
        )
        if cleaned_id not in group_ids:
            group_ids.append(cleaned_id)
        cairo = is_cairo_timezone(ledger)
        upserts: list[tuple[str, float, str, str]] = []
        deletes: list[str] = []
        for fid in dict.fromkeys(group_ids):
            override = ledger.get_food_price_override(fid)
            row = _eligible_override_row(override) if override is not None else None
            if row is not None:
                upserts.append(row)
            else:
                deletes.append(fid)
        db.sync_account_food_price_rows(
            str(account_id),
            upserts=upserts,
            deletes=deletes,
            is_cairo=cairo,
        )
    except Exception as exc:
        logger.warning(
            "Players' prices catalog sync failed after price update (%s)",
            type(exc).__name__,
        )


def sync_all_player_food_prices(
    db: Any,
    now: datetime | None = None,
) -> dict[str, int]:
    """Idempotent repair pass over all live Player ledgers into ``player_food_prices``.

    Fills in earlier prices, refreshes changed timezones, removes deleted
    prices, and prunes inactive/deleted accounts. One unreadable ledger never
    stops the pass and never logs personal data.
    """
    _ = now  # kept for signature parity with other sweep tasks
    counts = {"synced": 0, "pruned": 0, "errors": 0, "skipped": 0}
    counts["pruned"] = int(db.prune_inactive_player_food_prices())
    for account in db.list_accounts():
        if not account.get("is_player") or not db.is_live_account(account):
            continue
        account_id = str(account["account_id"])
        ledger_id = str(account["ledger_id"])
        if not db.ledger_exists(ledger_id):
            try:
                db.replace_account_food_prices(account_id, (), is_cairo=False)
            except Exception as exc:
                counts["errors"] += 1
                logger.warning(
                    "Players' prices sync failed clearing missing ledger (%s)",
                    type(exc).__name__,
                )
            continue
        try:
            with db.open_ledger(ledger_id) as ledger:
                cairo = is_cairo_timezone(ledger)
                overrides = ledger.list_food_price_overrides()
            rows = [
                row
                for override in overrides
                if (row := _eligible_override_row(override)) is not None
            ]
            db.replace_account_food_prices(account_id, rows, is_cairo=cairo)
            counts["synced"] += 1
        except Exception as exc:
            counts["errors"] += 1
            logger.warning(
                "Players' prices daily sync skipped one unreadable ledger (%s)",
                type(exc).__name__,
            )
    return counts


def run_daily_sync(
    db: Any,
    now: datetime | None = None,
    *,
    force: bool = False,
) -> dict[str, int]:
    """Runs the Players' prices repair pass at most once per UTC day unless forced."""
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    today_utc = moment.astimezone(UTC).date().isoformat()
    if not force and db.get_player_food_prices_last_synced_day() == today_utc:
        return {"synced": 0, "pruned": 0, "errors": 0, "skipped": 1}
    counts = sync_all_player_food_prices(db, now=moment)
    db.set_player_food_prices_last_synced_day(today_utc)
    return counts


def resolve_players_prices(
    store: Any,
    food_ids: Iterable[str],
    *,
    mayos_prices: dict[str, dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Computes Players' median prices for ``food_ids`` in one catalog query.

    Returns a dict keyed by ``food_id`` containing only the aggregate median
    (converted to plan-gram price per kg plus the bought shop price),
    ``players_count``, and newest ``checked_on`` date (YYYY-MM-DD).
    """
    if not players_prices_enabled() or store is None:
        return {}
    if not callable(getattr(store, "list_eligible_player_food_prices", None)):
        return {}

    wanted_entries: dict[str, FoodBuyingEntry] = {}
    for raw_id in food_ids:
        fid = str(raw_id or "").strip()
        if not fid or fid in wanted_entries:
            continue
        entry = get_food_buying(fid)
        if entry is not None and entry.bought_per_plan_gram is not None:
            wanted_entries[fid] = entry
    if not wanted_entries:
        return {}

    # Expand to all sibling food_ids sharing each buy_name_en so foods sharing
    # a buying name share one deduplicated pool of Players (one price per Player).
    expanded_entries: dict[str, FoodBuyingEntry] = {}
    for entry in wanted_entries.values():
        for sibling_id in food_ids_for_buy_name(entry.buy_name_en):
            sibling_entry = get_food_buying(sibling_id)
            if sibling_entry is not None and sibling_entry.bought_per_plan_gram is not None:
                expanded_entries[sibling_id] = sibling_entry
        expanded_entries[entry.food_id] = entry

    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    cutoff = moment - timedelta(days=PRICE_WINDOW_DAYS)
    sql_cutoff_iso = (cutoff - timedelta(days=1)).isoformat()

    try:
        raw_rows = store.list_eligible_player_food_prices(
            list(expanded_entries.keys()),
            since_iso=sql_cutoff_iso,
        )
    except Exception:
        return {}

    # Deduplicate to one price per (buy_name_en, account_id): newest set_at wins.
    per_group_player: dict[str, dict[str, tuple[datetime, float, str]]] = {}
    for row in raw_rows:
        fid = str(row.get("food_id") or "")
        entry = expanded_entries.get(fid)
        if entry is None:
            continue
        if str(row.get("unit") or "") != _expected_bought_unit(entry):
            continue
        parsed_at = _parse_utc(row.get("set_at"))
        if parsed_at is None or parsed_at < cutoff:
            continue
        price = float(row["price_egp"])
        if price <= 0:
            continue
        account_id = str(row.get("account_id") or "")
        if not account_id:
            continue
        day_str = parsed_at.date().isoformat()
        group = per_group_player.setdefault(entry.buy_name_en, {})
        existing = group.get(account_id)
        if existing is None or parsed_at > existing[0]:
            group[account_id] = (parsed_at, price, day_str)

    mayos_map = mayos_prices or {}
    resolved: dict[str, dict[str, Any]] = {}
    for fid, entry in wanted_entries.items():
        group = per_group_player.get(entry.buy_name_en)
        if not group or len(group) < MIN_PLAYERS_FOR_PRICE:
            continue
        candidates = [(price, day_str) for _ts, price, day_str in group.values()]
        ref_shop_price = _mayos_shop_price(mayos_map.get(fid), entry)
        if ref_shop_price is not None and ref_shop_price > 0:
            center = ref_shop_price
        else:
            center = float(statistics.median(price for price, _ in candidates))
        low = center * OUTLIER_MIN_RATIO
        high = center * OUTLIER_MAX_RATIO
        kept = [(price, day_str) for price, day_str in candidates if low <= price <= high]
        if len(kept) < MIN_PLAYERS_FOR_PRICE:
            continue
        median_shop_price = round(float(statistics.median(price for price, _ in kept)), 2)
        newest_day = max(day_str for _, day_str in kept)
        resolved[fid] = {
            "price_egp": round(plan_price_from_bought(median_shop_price, entry), 2),
            "unit": "kg",
            "label": "Players' price",
            "price_source": "players",
            "players_count": len(kept),
            "checked_on": newest_day,
            "source": None,
            "stale": False,
            "basis": "bought",
            "bought_price_egp": median_shop_price,
            "bought_unit": _expected_bought_unit(entry),
            "needs_basis_check": False,
        }
    return resolved


__all__ = [
    "CAIRO_TIMEZONE",
    "MIN_PLAYERS_FOR_PRICE",
    "OUTLIER_MAX_RATIO",
    "OUTLIER_MIN_RATIO",
    "PLAYERS_PRICES_ENABLED_ENV",
    "PRICE_WINDOW_DAYS",
    "is_cairo_timezone",
    "players_prices_enabled",
    "resolve_players_prices",
    "run_daily_sync",
    "sync_all_player_food_prices",
    "sync_player_price_change",
]
