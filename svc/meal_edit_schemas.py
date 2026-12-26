"""Request boundaries for changing a planned meal's foods (#1271)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from service.meal_edit import MAX_FOODS, MAX_GRAMS, MIN_GRAMS


class MealTargetIn(BaseModel):
    plan_version_id: int = Field(ge=1)
    day_type: Literal["training_day", "rest_day"]
    slot: Literal["breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner"]


class MealFoodIn(BaseModel):
    food_id: str = Field(min_length=1, max_length=100)
    grams: float = Field(ge=MIN_GRAMS, le=MAX_GRAMS, allow_inf_nan=False)


class MealEditIn(MealTargetIn):
    scope: Literal["today", "always"]
    entry_date: date | None = None
    foods: list[MealFoodIn] = Field(min_length=1, max_length=MAX_FOODS)

    @model_validator(mode="after")
    def _check(self) -> "MealEditIn":
        if self.scope == "today" and self.entry_date is None:
            raise ValueError("entry_date is required when scope is 'today'.")
        if len({food.food_id for food in self.foods}) != len(self.foods):
            raise ValueError("Each food can be in the meal once.")
        return self
