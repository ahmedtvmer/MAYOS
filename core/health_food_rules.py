"""Food rules for saved health conditions (#1061), conservative and in code.

* blood_pressure: salty processed foods (pickles, processed cheese, cured
  meats, instant noodles, salted fish) leave meal suggestions.
* diabetes: added sugar and sweet drinks leave meal suggestions.
* anemia: tea and coffee leave meals (kept away from iron-rich meals), and
  iron-rich foods are preferred where a choice exists.
* kidney, liver, kidney_failure, liver_failure: no food filter; protein is
  capped in the targets (or withheld until the doctor's number arrives).

Matching reads the food's category and its English and Arabic names. These
are food-choice filters only: no salt or sugar numbers (Thomas, 2026-12-16).
"""

from __future__ import annotations

import re
from typing import Any

_SALTY_CATEGORIES = frozenset({
    "sausages and luncheon meats", "cold cuts and cured meats", "frankfurters", "sausages", "bacon",
})
_SALTY = re.compile(
    r"pickle|pickled|processed cheese|cheese spread|instant noodle|ramen|indomie|luncheon|"
    r"pastrami|salami|cured|salted fish|feseekh|fesikh|herring|bouillon|stock cube|"
    r"مخلل|طرشي|جبن(?:ة)?\s*(?:مطبوخ|نستو|شيدر\s*مطبوخ)|اندومي|إندومي|لانشون|بسطرم|سلامي|فسيخ|رنج|ملوحة|مرقة\s*مكعب",
    re.IGNORECASE,
)
_SUGARY_CATEGORIES = frozenset({"sweets", "candy", "soft drinks", "sugars", "desserts"})
_SUGARY = re.compile(
    r"\bsugar(?!\s*snap)|syrup|soda\b|cola|soft drink|juice drink|candy|chocolate|jam\b|jelly|"
    r"honey|halawa|halva|basbousa|konafa|kunafa|cake|cookie|biscuit|doughnut|donut|"
    r"سكر|شربات|مربى|مربّى|عسل|حلاوة|حلويات|بسبوسة|كنافة|جاتوه|كيك|بسكويت|شوكولات|مياه\s*غازية|كولا|عصير\s*معلب",
    re.IGNORECASE,
)
_TEA_COFFEE = re.compile(r"\btea\b|coffee|espresso|nescafe|شاي|قهوة|نسكافيه", re.IGNORECASE)
_IRON_RICH = re.compile(
    r"liver|beef|lamb|veal|lentil|bean|chickpea|spinach|molokhia|"
    r"كبد|لحم|بتلو|عدس|فول|فاصوليا|حمص|سبانخ|ملوخية",
    re.IGNORECASE,
)

FILTERING_CONDITIONS = ("blood_pressure", "diabetes", "anemia")


def _text(food: dict[str, Any]) -> str:
    parts = [food.get("name"), food.get("source_name"), food.get("arabic_name"),
             *(food.get("aliases_en") or []), *(food.get("aliases_ar") or [])]
    return " ".join(str(part) for part in parts if part)


def condition_reasons(food: dict[str, Any], conditions: list[str] | tuple[str, ...]) -> list[str]:
    """``health:<condition>`` for each saved condition that rules this food out."""
    if not conditions:
        return []
    text = _text(food)
    category = str(food.get("category") or "").strip().casefold()
    reasons = []
    if "blood_pressure" in conditions and (category in _SALTY_CATEGORIES or _SALTY.search(text)):
        reasons.append("health:blood_pressure")
    if "diabetes" in conditions and (category in _SUGARY_CATEGORIES or _SUGARY.search(text)):
        reasons.append("health:diabetes")
    if "anemia" in conditions and _TEA_COFFEE.search(text):
        reasons.append("health:anemia")
    return reasons


def iron_rich(food: dict[str, Any]) -> bool:
    return bool(_IRON_RICH.search(_text(food)))
