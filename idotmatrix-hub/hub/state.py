"""Shared state that sources write to and the display loop reads from."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

Color = tuple[int, int, int]


@dataclass
class Alert:
    source: str  # short header text, e.g. "MAIL", "DM", "@YOU", "WHATS"
    icon: str  # icon name from render.ICONS
    color: Color
    sender: str
    message: str
    created: float = field(default_factory=time.time)


@dataclass
class Counter:
    label: str
    count: int
    color: Color
    icon: str = "bell"
    expires: float | None = None  # unix time; None = until changed


@dataclass
class Status:
    label: str
    value: str
    color: Color
    expires: float | None = None


class HubState:
    def __init__(self) -> None:
        self.weather: dict | None = None
        self.counters: dict[str, Counter] = {}
        self.statuses: dict[str, Status] = {}
        self.alerts: asyncio.Queue[Alert] = asyncio.Queue()
        self.changed = asyncio.Event()

    # ---- writers -------------------------------------------------------
    def poke(self) -> None:
        self.changed.set()

    def set_weather(self, weather: dict) -> None:
        self.weather = weather
        self.poke()

    def set_count(
        self,
        key: str,
        label: str,
        count: int,
        color: Color,
        icon: str = "bell",
        ttl: float | None = None,
    ) -> None:
        if count <= 0:
            self.counters.pop(key, None)
        else:
            self.counters[key] = Counter(
                label, int(count), tuple(color), icon,
                time.time() + ttl if ttl else None,
            )
        self.poke()

    def bump(self, key: str, label: str, color: Color, icon: str = "bell", ttl: float | None = None) -> None:
        current = self.counters.get(key)
        self.set_count(key, label, (current.count if current else 0) + 1, color, icon, ttl)

    def clear(self, key: str | None = None) -> None:
        if key is None:
            self.counters.clear()
        else:
            self.counters.pop(key, None)
        self.poke()

    def set_status(self, key: str, label: str, value: str, color: Color, ttl: float | None = None) -> None:
        self.statuses[key] = Status(label, value, tuple(color), time.time() + ttl if ttl else None)
        self.poke()

    def remove_status(self, key: str) -> None:
        self.statuses.pop(key, None)
        self.poke()

    def push_alert(self, alert: Alert) -> None:
        self.alerts.put_nowait(alert)
        self.poke()

    # ---- readers -------------------------------------------------------
    def prune(self) -> None:
        now = time.time()
        for d in (self.counters, self.statuses):
            for k in [k for k, v in d.items() if v.expires and v.expires < now]:
                del d[k]

    def badges(self) -> list[tuple[str, Color, int]]:
        self.prune()
        return [(c.icon, c.color, c.count) for c in self.counters.values()]

    def summary_rows(self) -> list[dict]:
        self.prune()
        rows = [
            {"label": c.label, "value": "99" if c.count > 99 else str(c.count), "color": c.color}
            for c in self.counters.values()
        ]
        rows += [{"label": s.label, "value": s.value, "color": s.color} for s in self.statuses.values()]
        return rows
