"""Food swap request boundaries, separate from shared Nutrition schemas."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class FoodSwapTargetIn(BaseModel):
    plan_version_id: int = Field(ge=1)
    day_type: Literal["training_day", "rest_day"]
    slot: Literal["breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner"]
    role: Literal["protein", "carb", "vegetable_fat"]


class FoodSwapIn(FoodSwapTargetIn):
    food_id: str = Field(min_length=1, max_length=100)
    scope: Literal["always", "today"] = "always"
    entry_date: date | None = None

    @model_validator(mode="after")
    def _require_entry_date_for_today(self) -> "FoodSwapIn":
        if self.scope == "today" and self.entry_date is None:
            raise ValueError("entry_date is required when scope is 'today'.")
        return self


class TodaySwapUndoIn(BaseModel):
    entry_date: date
    day_type: Literal["training_day", "rest_day"]
    slot: Literal["breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner"]
    role: Literal["protein", "carb", "vegetable_fat"]
