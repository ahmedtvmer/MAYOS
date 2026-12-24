"""Food buying conversion factors loader and validator (#1157).

Maps curated Food library rows (usually cooked) to what a Player actually buys
at the shop: a grouped buy name in English and Arabic, a shop category, a buy
unit (``kg`` or ``egg``), and ``bought_per_plan_gram`` (or ``None`` when no
reliable conversion exists).
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
FOOD_BUYING_PATH = DATA_DIR / "food_buying.csv"

BUYING_CATEGORIES: tuple[str, ...] = (
    "meat",
    "eggs",
    "grains",
    "veg",
    "fruit",
    "dairy",
    "nuts",
    "oils",
    "sweet",
    "other",
)
VALID_BUYING_CATEGORIES: frozenset[str] = frozenset(BUYING_CATEGORIES)
CATEGORY_ORDER: dict[str, int] = {
    category: index for index, category in enumerate(BUYING_CATEGORIES)
}
VALID_BUY_UNITS: frozenset[str] = frozenset({"kg", "egg"})
REQUIRED_COLUMNS: frozenset[str] = frozenset(
    {
        "food_id",
        "buy_name_en",
        "buy_name_ar",
        "category",
        "buy_unit",
        "bought_per_plan_gram",
    }
)


@dataclass(frozen=True)
class FoodBuyingEntry:
    food_id: str
    buy_name_en: str
    buy_name_ar: str
    category: str
    buy_unit: str
    bought_per_plan_gram: float | None
    source: str = ""
    note: str = ""


def validate_food_buying(path: Path = FOOD_BUYING_PATH) -> dict[str, FoodBuyingEntry]:
    """Read and validate a food buying CSV file, returning entries keyed by ``food_id``."""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        fieldnames = set(reader.fieldnames or ())
        missing_columns = sorted(REQUIRED_COLUMNS - fieldnames)
        if missing_columns:
            raise ValueError(
                f"food_buying CSV is missing required columns: {missing_columns!r}"
            )

        entries: dict[str, FoodBuyingEntry] = {}
        buy_name_specs: dict[str, tuple[str, str, str]] = {}

        for row_num, row in enumerate(reader, start=2):
            food_id = (row.get("food_id") or "").strip()
            if not food_id:
                raise ValueError(f"Row {row_num}: empty food_id.")
            if food_id in entries:
                raise ValueError(f"Row {row_num}: duplicate food_id {food_id!r}.")

            buy_name_en = (row.get("buy_name_en") or "").strip()
            buy_name_ar = (row.get("buy_name_ar") or "").strip()
            if not buy_name_en:
                raise ValueError(f"Row {row_num} ({food_id}): missing buy_name_en.")
            if not buy_name_ar:
                raise ValueError(f"Row {row_num} ({food_id}): missing buy_name_ar.")

            category = (row.get("category") or "").strip()
            if category not in VALID_BUYING_CATEGORIES:
                raise ValueError(
                    f"Row {row_num} ({food_id}): unknown category {category!r}."
                )

            buy_unit = (row.get("buy_unit") or "").strip()
            if buy_unit not in VALID_BUY_UNITS:
                raise ValueError(
                    f"Row {row_num} ({food_id}): invalid buy_unit {buy_unit!r}."
                )

            raw_factor = (row.get("bought_per_plan_gram") or "").strip()
            factor: float | None
            if not raw_factor:
                factor = None
            else:
                try:
                    factor = float(raw_factor)
                except ValueError:
                    raise ValueError(
                        f"Row {row_num} ({food_id}): invalid bought_per_plan_gram {raw_factor!r}."
                    ) from None
                if not math.isfinite(factor) or factor <= 0:
                    raise ValueError(
                        f"Row {row_num} ({food_id}): bought_per_plan_gram must be finite and > 0, got {raw_factor!r}."
                    )

            spec = (category, buy_unit, buy_name_ar)
            existing_spec = buy_name_specs.get(buy_name_en)
            if existing_spec is None:
                buy_name_specs[buy_name_en] = spec
            elif existing_spec != spec:
                raise ValueError(
                    f"Row {row_num} ({food_id}): buy_name_en {buy_name_en!r} disagrees on "
                    f"(category, buy_unit, buy_name_ar): {spec!r} != {existing_spec!r}."
                )

            entries[food_id] = FoodBuyingEntry(
                food_id=food_id,
                buy_name_en=buy_name_en,
                buy_name_ar=buy_name_ar,
                category=category,
                buy_unit=buy_unit,
                bought_per_plan_gram=factor,
                source=(row.get("source") or "").strip(),
                note=(row.get("note") or "").strip(),
            )

    if not entries:
        raise ValueError("food_buying CSV must contain at least one row.")
    return entries


@lru_cache(maxsize=4)
def load_food_buying(path: Path = FOOD_BUYING_PATH) -> dict[str, FoodBuyingEntry]:
    """Load and validate the food buying table once per path."""
    return validate_food_buying(path)


@lru_cache(maxsize=4)
def _buy_name_index(path: Path = FOOD_BUYING_PATH) -> dict[str, tuple[str, ...]]:
    grouped: dict[str, list[str]] = {}
    for food_id, entry in load_food_buying(path).items():
        grouped.setdefault(entry.buy_name_en, []).append(food_id)
    return {name: tuple(ids) for name, ids in grouped.items()}


def get_food_buying(
    food_id: str, path: Path = FOOD_BUYING_PATH
) -> FoodBuyingEntry | None:
    """Return the buying entry for ``food_id``, or ``None`` if unlisted."""
    return load_food_buying(path).get(str(food_id))


def food_ids_for_buy_name(
    buy_name_en: str, path: Path = FOOD_BUYING_PATH
) -> tuple[str, ...]:
    """Return all ``food_id``s sharing ``buy_name_en``, in CSV order."""
    return _buy_name_index(path).get(str(buy_name_en), ())


def plan_price_from_bought(bought_price_egp: float, entry: FoodBuyingEntry) -> float:
    """Convert a bought-basis price to EGP per kg of plan grams (ADR 131)."""
    if entry.bought_per_plan_gram is None:
        raise ValueError(
            f"Food {entry.food_id!r} has no buying factor for bought-basis pricing."
        )
    if entry.buy_unit == "egg":
        return float(bought_price_egp) * entry.bought_per_plan_gram * 1000.0
    return float(bought_price_egp) * entry.bought_per_plan_gram


def needs_basis_check(
    food_id: str,
    basis: str,
    unit: str,
    path: Path = FOOD_BUYING_PATH,
) -> bool:
    """True only for a saved plan-basis price per kg on a non-egg food whose factor is neither blank nor 1."""
    if basis != "plan" or unit != "kg":
        return False
    entry = get_food_buying(food_id, path)
    if entry is None or entry.bought_per_plan_gram is None:
        return False
    if entry.buy_unit == "egg":
        return False
    return entry.bought_per_plan_gram != 1.0


__all__ = [
    "BUYING_CATEGORIES",
    "CATEGORY_ORDER",
    "FOOD_BUYING_PATH",
    "FoodBuyingEntry",
    "VALID_BUYING_CATEGORIES",
    "VALID_BUY_UNITS",
    "food_ids_for_buy_name",
    "get_food_buying",
    "load_food_buying",
    "needs_basis_check",
    "plan_price_from_bought",
    "validate_food_buying",
]
