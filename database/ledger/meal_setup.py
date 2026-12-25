"""Private per-Player Meal setup, separate from Nutrition plan versions."""

import json

from utils.env_flags import env_flag


def vegan_option_enabled() -> bool:
    """Kill switch for the Fasting / vegan option; off reads it as Vegetarian (#1177)."""
    return env_flag("VEGAN_OPTION_ENABLED", default=True)


class LedgerMealSetupMixin:
    def get_meal_setup(self):
        row = self.conn.execute("SELECT * FROM meal_setup WHERE id=1").fetchone()
        if row is None:
            setup = {"meal_count": 3, "training_time": "evening",
                     "restrictions": {"allergies": [], "dislikes": [], "vegetarian": False}}
        else:
            setup = {"meal_count": row["meal_count"], "training_time": row["training_time"],
                     "restrictions": json.loads(row["restrictions_json"])}
        if not vegan_option_enabled():
            setup["restrictions"].pop("vegan", None)
        # Saved health conditions shape food choices everywhere meals are read (#1061).
        reader = getattr(self, "list_health_conditions", None)
        conditions = [item["condition"] for item in reader()] if callable(reader) else []
        setup["restrictions"]["health_conditions"] = conditions
        return setup

    def save_meal_setup(self, setup):
        self.conn.execute(
            "INSERT INTO meal_setup(id,meal_count,training_time,restrictions_json) VALUES(1,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET meal_count=excluded.meal_count, "
            "training_time=excluded.training_time, restrictions_json=excluded.restrictions_json",
            (setup["meal_count"], setup["training_time"], json.dumps({
                key: value for key, value in setup["restrictions"].items() if key != "health_conditions"
            })),
        )
