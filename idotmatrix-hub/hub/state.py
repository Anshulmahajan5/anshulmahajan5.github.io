"""Live data shared by sources, the screen director and the control panel."""

from __future__ import annotations

import asyncio
import collections
import logging
import time
from dataclasses import dataclass, field

Color = tuple[int, int, int]


@dataclass
class Alert:
    kind: str  # "mail" | "slack" | "phone"
    icon: str
    color: Color | None  # None = use the card's theme color
    sender: str
    text: str
    badge: int = 0
    created: float = field(default_factory=time.time)


@dataclass
class Counter:
    label: str
    count: int
    color: Color
    icon: str = "bell"
    expires: float | None = None


@dataclass
class Status:
    label: str
    value: str
    color: Color
    expires: float | None = None


class HubState:
    def __init__(self) -> None:
        self.weather: dict | None = None
        self.pc: dict = {}
        self.apps: list[dict] = []
        self.music: dict | None = None  # title, artist, position, duration, playing, updated
        self.render: dict | None = None  # name, progress, eta, started, updated, source
        self.counters: dict[str, Counter] = {}
        self.statuses: dict[str, Status] = {}
        self.notifications: collections.deque[dict] = collections.deque(maxlen=30)
        self.alerts: collections.deque[Alert] = collections.deque(maxlen=50)
        self.recent_alerts: collections.deque[dict] = collections.deque(maxlen=20)
        self.calendar: dict = {"connected": False, "message": "Not connected"}
        self.meetings: list[dict] = []  # today's + tomorrow's meetings (start/end datetimes)
        self.alarm: dict = {"ringing": False}
        self.device: dict = {"status": "starting", "address": ""}
        self.screen: str = ""
        self.frame_png: bytes = b""
        self.forced: tuple[str, float] | None = None  # (screen, until)
        self.proc_names: set[str] = set()
        self.self_usage: dict = {}
        self.frame_mode: dict = {}
        self.writes = collections.deque(maxlen=200_000)
        self.render_tracker = None
        self.source_status: dict[str, dict] = {}  # shown in the control panel
        self.manual_off = False
        self.pcn_log = collections.deque(maxlen=25)  # notifications Windows reported  # frame switched off from the tray / control panel
        self.changed = asyncio.Event()

    def poke(self) -> None:
        self.changed.set()

    def status(self, name: str, ok: bool, message: str) -> None:
        """Human-readable health of a source (e.g. "Connected as @anshul")."""
        import time as _t

        self.source_status[name] = {"ok": ok, "message": message, "time": _t.time()}

    def set_weather(self, weather: dict) -> None:
        self.weather = weather
        self.poke()

    # ---- counters / statuses -------------------------------------------
    def set_count(self, key, label, count, color, icon="bell", ttl=None) -> None:
        if count <= 0:
            self.counters.pop(key, None)
        else:
            self.counters[key] = Counter(label, int(count), tuple(color), icon,
                                         time.time() + ttl if ttl else None)
        self.poke()

    def bump(self, key, label, color, icon="bell", ttl=None) -> None:
        cur = self.counters.get(key)
        self.set_count(key, label, (cur.count if cur else 0) + 1, color, icon, ttl)

    def clear(self, key: str | None = None) -> None:
        if key is None:
            self.counters.clear()
        else:
            self.counters.pop(key, None)
        self.poke()

    def set_status(self, key, label, value, color, ttl=None) -> None:
        self.statuses[key] = Status(label, value, tuple(color), time.time() + ttl if ttl else None)
        self.poke()

    def remove_status(self, key) -> None:
        self.statuses.pop(key, None)
        self.poke()

    def prune(self) -> None:
        now = time.time()
        for d in (self.counters, self.statuses):
            for k in [k for k, v in d.items() if v.expires and v.expires < now]:
                del d[k]

    def unread_rows(self) -> list[dict]:
        self.prune()
        rows = [{"key": k, "label": c.label, "value": "99" if c.count > 99 else str(c.count), "color": c.color}
                for k, c in self.counters.items()]
        rows += [{"key": k, "label": s.label, "value": s.value, "color": s.color} for k, s in self.statuses.items()]
        return rows

    # ---- alerts ----------------------------------------------------------
    def push_alert(self, alert: Alert) -> None:
        self.alerts.append(alert)
        self.recent_alerts.appendleft({"kind": alert.kind, "sender": alert.sender,
                                       "text": alert.text, "time": alert.created})
        self.poke()


class UILogHandler(logging.Handler):
    """Keeps the last few hundred log lines for the control panel."""

    def __init__(self, maxlen: int = 300) -> None:
        super().__init__()
        self.lines: collections.deque[dict] = collections.deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append({"t": record.created, "level": record.levelname,
                               "name": record.name, "msg": record.getMessage()})
        except Exception:  # noqa: BLE001
            pass
