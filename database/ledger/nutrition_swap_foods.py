"""Resolve explicit Food swaps against the current visible Food library."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.meal_setup import restriction_reasons
from database.food_library.lookup import _food

if TYPE_CHECKING:
    from database.ledger.handle import TrainingLedger


#: Staples whose name did not match their nutrition record (#1215). New plans never
#: use them; meals already saved with one stay readable until the Player rebuilds.
RETIRED_STAPLES = frozenset({
    "173756",   # shown as Boiled chickpeas, record is raw chickpeas
    "173784",   # shown as Boiled split peas, record is silken tofu
    "170034",   # shown as Boiled potato, record is baked potato skin
    "173946",   # shown as Peach, record is blackberries
    "2709647",  # shown as Raw cauliflower, record is cooked broccoli
})


def library_food(ledger: TrainingLedger, food_id):
    if not ledger.conn.execute(
        "SELECT 1 FROM catalog.sqlite_master WHERE type='table' AND name='foods'"
    ).fetchone():
        return None
    row = ledger.conn.execute(
        "SELECT * FROM catalog.foods WHERE id=? AND hidden=0", (food_id,),
    ).fetchone()
    return _food(row) if row else None


def swap_allowed(food, restrictions):
    return bool(food and (food["reviewed"] or not food["staple_roles"])
                and not set(restriction_reasons(food, restrictions)) - {"disliked"})
