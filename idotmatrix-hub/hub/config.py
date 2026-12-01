"""Settings: defaults, load/save to data/config.json, and secret masking for the UI."""

from __future__ import annotations

import copy
import json
import secrets
from pathlib import Path

DATA_DIR = Path("data")
CONFIG_PATH = DATA_DIR / "config.json"
MASK = "••••••••"
SECRET_KEYS = {"password", "user_token", "app_token"}

SCREENS = {
    # name: (label, description)
    "clock": ("Clock", "Big clock, date, weather and CPU bars"),
    "weather_pc": ("Weather + PC", "Weather on top, CPU / RAM / download below"),
    "pc": ("PC usage", "CPU, RAM, GPU bars and network speed"),
    "apps": ("App status", "Green dot when an app is running"),
    "notifications": ("Notifications", "Recent phone notifications"),
    "unread": ("Unread counts", "Mail / Slack / app unread counters"),
    "music": ("Now playing", "Song, artist, time and progress"),
    "mail": ("New mail", "Sender + subject when an email arrives"),
    "slack": ("Slack", "DMs and mentions"),
    "phone": ("Phone alert", "A phone notification as it arrives"),
    "meeting": ("Meeting countdown", "Counts down to your next meeting"),
    "render": ("Render", "Render progress ring with ETA"),
    "alarm": ("Alarm", "Wake-up alarm before your first meeting"),
}

PRIORITY_ITEMS = {
    "alarm": "Alarm ringing",
    "alert": "New mail / Slack / phone alert",
    "meeting": "Meeting starting soon",
    "music": "Music playing",
    "render": "Render in progress",
    "idle": "Idle rotation (clock, weather, PC...)",
}

DEFAULTS: dict = {
    "device": {"address": "", "brightness": 60, "hour24": False},
    "display": {
        "priority": [{"id": "alarm", "on": True}, {"id": "alert", "on": True},
                     {"id": "meeting", "on": True}, {"id": "music", "on": True},
                     {"id": "render", "on": True}, {"id": "idle", "on": True}],
        "idle_screens": {"clock": True, "weather_pc": True, "pc": True, "apps": True,
                         "notifications": True, "unread": True},
        "idle_seconds": 10,
        "alert_seconds": 20,
        "refresh_seconds": 2,
        "meeting_window_minutes": 15,
        "colors": {},
        "quiet": {"enabled": True, "start": "23:30", "end": "07:00", "brightness": 10, "alerts": False},
    },
    "weather": {"enabled": True, "city": "Mumbai", "latitude": None, "longitude": None,
                "unit": "C", "refresh_minutes": 15},
    "pc": {
        "enabled": True,
        "gpu": True,
        "apps": [
            {"label": "Teams", "match": "teams", "color": "#6264e6"},
            {"label": "Chrome", "match": "chrome", "color": "#fabe1e"},
            {"label": "Spotify", "match": "spotify", "color": "#1ed760"},
        ],
    },
    "music": {"enabled": True, "show_paused": False},
    "render": {
        "enabled": True,
        "watch_processes": True,
        "processes": ["blender", "keyshot", "aerender", "afterfx", "adobe media encoder",
                      "resolve", "cinema 4d", "maya", "3dsmax", "houdini"],
        "cpu_threshold": 60,
    },
    "mail": {"enabled": False, "poll_seconds": 60, "accounts": []},
    "slack": {
        "enabled": False, "user_token": "", "app_token": "",
        "notify_dms": True, "notify_mentions": True, "notify_here_channel": False,
        "keywords": [], "muted_channel_ids": [], "clear_after_minutes": 30,
    },
    "phone": {"enabled": True, "port": 8765, "key": "", "clear_after_minutes": 30},
    "calendar": {
        "enabled": False,
        "alarm_enabled": True,
        "lead_minutes": 30,
        "check_time": "19:00",
        "close_window_minutes": 120,
        "close_interval_minutes": 5,
        "calendar_ids": ["primary"],
        "only_with_attendees": False,
        "ignore_words": ["focus time", "lunch", "ooo"],
        "ring_minutes": 10,
        "snooze_minutes": 5,
        "sound": True,
    },
    "system": {"keep_awake": True, "open_browser": True, "ui_port": 8766},
}

LEAD_OPTIONS = [(15, "15 minutes"), (30, "30 minutes"), (45, "45 minutes"),
                (60, "1 hour"), (90, "1 hour 30 minutes"), (120, "2 hours")]


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load() -> dict:
    DATA_DIR.mkdir(exist_ok=True)
    stored = {}
    if CONFIG_PATH.exists():
        stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg = deep_merge(DEFAULTS, stored)
    if not cfg["phone"]["key"]:
        cfg["phone"]["key"] = secrets.token_urlsafe(12)
        save(cfg)
    return cfg


def save(cfg: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def masked(cfg: dict):
    """Copy of cfg with secrets replaced by MASK (for sending to the browser)."""
    if isinstance(cfg, dict):
        return {k: (MASK if k in SECRET_KEYS and v else masked(v)) for k, v in cfg.items()}
    if isinstance(cfg, list):
        return [masked(v) for v in cfg]
    return cfg


def unmask(new, old):
    """Put real secrets back where the browser sent MASK."""
    if isinstance(new, dict):
        old = old if isinstance(old, dict) else {}
        return {k: (old.get(k, "") if v == MASK else unmask(v, old.get(k))) for k, v in new.items()}
    if isinstance(new, list):
        old = old if isinstance(old, list) else []
        out = []
        for i, v in enumerate(new):
            match = old[i] if i < len(old) else None
            if isinstance(v, dict) and "username" in v:
                # mail accounts: match by identity, not position (rows can be deleted)
                match = next((o for o in old if isinstance(o, dict)
                              and o.get("username") == v.get("username")
                              and o.get("host") == v.get("host")), match)
            out.append(unmask(v, match))
        return out
    return new


def hex_to_rgb(value, default=(200, 200, 200)):
    if isinstance(value, (list, tuple)) and len(value) == 3:
        return tuple(int(c) for c in value)
    try:
        v = str(value).lstrip("#")
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, TypeError):
        return default
