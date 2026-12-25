"""Pure ASGI middleware that counts successful signed-in actions by route template (ADR 130, #1136)."""

from __future__ import annotations

import logging
from typing import Any

from service.account_activity import ACTIVITIES, AccountActivityBuffer

logger = logging.getLogger(__name__)

#: Fixed mapping from (HTTP method, FastAPI route template) to activity name.
ACTIVITY_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/chat/messages"): "chat",
    ("POST", "/workouts/sessions"): "workout",
    ("GET", "/nutrition/meals"): "meal_plan_opened",
    ("GET", "/nutrition/shopping-list"): "shopping_list_opened",
    ("POST", "/nutrition/meals/log"): "meal_ticked",
    ("PUT", "/nutrition/adherence"): "meal_ticked",
    ("POST", "/nutrition/food-log"): "food_logged",
    ("POST", "/nutrition/food-log/quick-add"): "food_logged",
    ("POST", "/nutrition/food-log/copy-meal"): "food_logged",
    ("POST", "/nutrition/food-log/chat-items"): "food_logged",
    ("POST", "/nutrition/water"): "water_logged",
    ("POST", "/profile/weight"): "weight_logged",
    ("POST", "/profile/injuries"): "injury_reported",
    ("POST", "/programs/active/edits"): "program_changed",
    ("POST", "/programs/active/substitutions"): "program_changed",
    ("POST", "/programs/active/repeat-from-week-1"): "program_changed",
    ("POST", "/onboarding/intake/confirm"): "setup_finished",
}

assert set(ACTIVITY_ROUTES.values()).issubset(ACTIVITIES)


class AccountActivityMiddleware:
    """Pure ASGI middleware that observes response status and route template."""

    def __init__(self, app: Any, buffer: AccountActivityBuffer) -> None:
        self.app = app
        self.buffer = buffer

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status = 500

        async def capture(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            # Activity recording must never replace a response or the application's error.
            try:
                if 200 <= status < 300:
                    state = scope.get("state")
                    if isinstance(state, dict) and not state.get("activity_skip"):
                        account_id = state.get("activity_account_id")
                        if account_id:
                            route_obj = scope.get("route")
                            route = getattr(route_obj, "path", None)
                            method = str(scope.get("method", "")).upper()
                            activity = ACTIVITY_ROUTES.get((method, route)) if route else None
                            if activity is not None:
                                self.buffer.record_action(str(account_id), activity)
            except Exception:
                logger.exception("Account activity recording failed")
