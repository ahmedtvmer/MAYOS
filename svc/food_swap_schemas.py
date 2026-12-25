"""Food swap request and response boundaries, separate from shared Nutrition schemas."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class AdjustedFoodOut(BaseModel):
    role: str
    food_id: str
    name: str | None = None
    arabic_name: str | None = None
    grams_before: float
    grams_after: float


class FoodSwapCandidateOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    food: dict[str, Any]
    allowed: bool
    grams: float | None = None
    totals: dict[str, float] | None = None
    adjusted_foods: list[AdjustedFoodOut] = Field(default_factory=list)
    #: New meal minus the first one, only when it ends clearly off (#1220).
    meal_gap: dict[str, float] | None = None
    limit_warning: dict[str, Any] | None = None
    price: dict[str, Any] | None = None


class FoodSwapCandidatesOut(BaseModel):
    staples: list[FoodSwapCandidateOut]
    search: list[FoodSwapCandidateOut]
