"""Overview card thresholds (#965).

One table drives the card colours, the copy that explains them and the Discord
alerts, so the page and the alerts can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["ok", "warn", "bad", "none"]

# Below these samples a percentage is noise: one error in twenty requests is 5%.
MIN_API_REQUESTS = 100
MIN_CHAT_TURNS = 20

STATUS_LABELS: dict[Status, str] = {
    "ok": "Normal",
    "warn": "Worth a look",
    "bad": "Needs action",
    "none": "Too few to judge",
}


@dataclass(frozen=True)
class Threshold:
    """Amber from ``amber``; red past ``red``. Lower-is-worse cards flip both."""

    amber: float
    red: float
    higher_is_worse: bool = True

    def grade(self, value: float) -> Status:
        if self.higher_is_worse:
            if value > self.red:
                return "bad"
            return "warn" if value >= self.amber else "ok"
        if value < self.red:
            return "bad"
        return "warn" if value < self.amber else "ok"


THRESHOLDS: dict[str, Threshold] = {
    # UptimeRobot 7 day uptime, percent: green >= 99.9, amber 99.5-99.9, red < 99.5.
    "uptime": Threshold(amber=99.9, red=99.5, higher_is_worse=False),
    # 5xx share of API and streaming requests, percent: green < 0.5, red > 1.
    "api_errors": Threshold(amber=0.5, red=1.0),
    # API p95 without streams and probes, ms: green < 300, red > 1000.
    "api_speed": Threshold(amber=300, red=1000),
    # Player chat p95 time to first token, ms: green < 3000, red > 6000 (the first-token deadline).
    "chat_first_word": Threshold(amber=3000, red=6000),
    # Failed plus timed-out inference turns, percent: green < 2, red > 5.
    "ai_failures": Threshold(amber=2, red=5),
    # App connection failures per 1,000 API requests: green < 1, red > 5.
    "connection_failures": Threshold(amber=1, red=5),
    # Worst of CPU, memory and disk, percent: green < 70, red > 85.
    "server": Threshold(amber=70, red=85),
    # New unresolved Sentry issues in the window: green 0, amber 1-2, red >= 3.
    "sentry": Threshold(amber=1, red=2),
}


@dataclass(frozen=True)
class Card:
    key: str
    label: str
    section: str
    value: str
    detail: str
    status: Status
    # Uptime and Sentry already alert on their own (UptimeRobot, Sentry to Discord).
    alerts: bool = True
