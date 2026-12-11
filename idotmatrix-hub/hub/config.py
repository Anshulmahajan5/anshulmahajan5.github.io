"""Settings: defaults, load/save to data/config.json, and secret masking for the UI."""

from __future__ import annotations

import copy
import json
import os
import secrets
import sys
from pathlib import Path

def _data_dir() -> Path:
    """Where settings live: the `data` folder next to Pixel Hub (portable), so it's found
    no matter how the app was started (double-click, Start with Windows...)."""
    env = os.environ.get("PIXELHUB_DATA")
    if env:
        return Path(env)
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    d = base / "data"
    try:
        d.mkdir(exist_ok=True)
        probe = d / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        return d
    except OSError:  # e.g. installed somewhere read-only -> per-user folder
        root = Path(os.environ.get("APPDATA") or Path.home() / ".config")
        return root / "PixelHub"


DATA_DIR = _data_dir()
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

# Per-screen options: id -> [(key, label, type, default, extra)]
#   type: bool | num | select (extra = [(value, label), ...]) ; help text optional as 6th item
_ROW_CHOICES = [("cpu", "CPU %"), ("ram", "RAM %"), ("gpu", "GPU %"), ("gpu_temp", "GPU temp"),
                ("net_down", "Download speed"), ("net_up", "Upload speed"), ("none", "(empty)")]
SCREEN_OPTIONS: dict[str, list[tuple]] = {
    "clock": [
        ("show_date", "Show date", "bool", True, None),
        ("show_weather", "Show weather", "bool", True, None),
        ("show_cpu", "Show CPU bars", "bool", True, None),
        ("native", "Use the frame's own built-in clock", "bool", False, None,
         "Zero image uploads while the clock is showing - kindest to the frame, but uses the frame's own clock design"),
        ("native_style", "Built-in clock style", "select", 0, [(i, f"Style {i + 1}") for i in range(8)]),
    ],
    "weather_pc": [
        ("row1", "Row 1", "select", "cpu", _ROW_CHOICES),
        ("row2", "Row 2", "select", "ram", _ROW_CHOICES),
        ("row3", "Row 3", "select", "net_down", _ROW_CHOICES),
    ],
    "pc": [
        ("show_gpu", "GPU bar (NVIDIA)", "bool", True, None),
        ("show_net", "Network speed line", "bool", True, None),
    ],
    "apps": [],
    "notifications": [
        ("max_age_hours", "Keep notifications for (hours)", "num", 2, None),
    ],
    "unread": [],
    "music": [
        ("show_artist", "Show artist", "bool", True, None),
        ("show_time", "Show time", "bool", True, None),
        ("show_bar", "Show progress bar", "bool", True, None),
        ("animate", "Animated equalizer", "bool", False, None, "Looks lively but uploads a new frame every refresh"),
    ],
    "mail": [
        ("layout", "Layout", "select", "detail", [("detail", "Sender + subject"), ("count", "Big unread count"),
                                                  ("sender", "Sender only (private)")]),
        ("seconds", "Show for (seconds)", "num", 20, None),
    ],
    "slack": [
        ("show_text", "Show message text", "bool", True, None, "Turn off for privacy - shows who, not what"),
        ("seconds", "Show for (seconds)", "num", 20, None),
    ],
    "phone": [
        ("show_text", "Show notification text", "bool", True, None, "Turn off for privacy"),
        ("seconds", "Show for (seconds)", "num", 15, None),
    ],
    "meeting": [
        ("style", "Countdown", "select", "minutes", [("minutes", "Minutes (8 MIN) - fewer updates"),
                                                    ("mmss", "Minutes:seconds (8:35) - updates every second")]),
        ("show_title", "Show meeting title", "bool", True, None),
    ],
    "render": [
        ("bottom", "Bottom line", "select", "eta", [("eta", "Time left (ETA)"), ("elapsed", "Time elapsed"),
                                                    ("frames", "Frame number")]),
        ("show_name", "Show job name", "bool", True, None),
    ],
    "alarm": [
        ("flash", "Flash the border", "bool", True, None, "Flashing = one frame update every 2 s while ringing"),
        ("show_meeting", "Show meeting name", "bool", True, None),
    ],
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
    "device": {"address": "", "brightness": 45, "hour24": False},
    "care": {
        "update_mode": "gentle",      # gentle | balanced | live
        "max_brightness": 70,
        "border_brightness": 60,      # % - the always-lit border pixels
        "away_action": "dim",         # none | dim | off  (no keyboard/mouse for away_minutes)
        "away_minutes": 10,
        "away_brightness": 10,
        "night_action": "dim",        # dim | off  (during quiet hours)
        "wake_for_alerts": True,      # light up for new mail/messages even when off
    },
    "display": {
        "priority": [{"id": "alarm", "on": True}, {"id": "alert", "on": True},
                     {"id": "meeting", "on": True}, {"id": "music", "on": True},
                     {"id": "render", "on": True}, {"id": "idle", "on": True}],
        "idle_screens": {"clock": True, "weather_pc": True, "pc": True, "apps": True,
                         "notifications": True, "unread": True},
        "idle_seconds": 20,
        "alert_seconds": 20,
        "refresh_seconds": 2,
        "meeting_window_minutes": 15,
        # When nothing is going on: the frame's own built-in animations (no image uploads)
        # or your own GIF (uploaded once, then the frame loops it by itself).
        "idle_animation": {
            "source": "effect",          # off | effect | own (frame's own GIF from the iDotMatrix app) | gif
            "effect": 1,                 # used when only one is picked (older settings)
            "effects": [1, 5, 6, 2],     # built-in animations to cycle through (see EFFECTS)
            "cycle_minutes": 3,          # switch to the next one every N minutes
            "colors": ["#ff2d75", "#00c8ff", "#ffd000", "#28d75a"],
            "trigger": "away",           # away (no keyboard/mouse) | quiet (no alerts/music/renders)
            "when": "mix",               # mix (animation, then clock/PC screens) | only
            "anim_minutes": 5,
            "start_after_minutes": 2,
        },
        "colors": {},
        "screen_opts": {sid: {o[0]: o[3] for o in opts} for sid, opts in SCREEN_OPTIONS.items()},
        "quiet": {"enabled": True, "start": "23:30", "end": "07:00", "brightness": 10, "alerts": False},
    },
    "weather": {"enabled": True, "city": "Mumbai", "latitude": None, "longitude": None,
                "unit": "C", "refresh_minutes": 15},
    "pc": {
        "enabled": True,
        "gpu": True,
        "apps": [
            {"label": "Chrome", "match": "chrome", "color": "#fabe1e"},
            {"label": "Spotify", "match": "spotify", "color": "#1ed760"},
        ],
    },
    "music": {"enabled": True, "show_paused": False},
    "render": {
        "enabled": True,
        "watch_processes": True,
        "detect_blender_background": True,
        "processes": ["keyshot", "aerender", "afterfx", "adobe media encoder",
                      "resolve", "cinema 4d", "maya", "3dsmax", "houdini"],
        "cpu_threshold": 60,
        "notify_done": True,
    },
    "mail": {"enabled": False, "poll_seconds": 60, "accounts": []},
    "slack": {
        "enabled": False, "user_token": "", "app_token": "",
        "notify_dms": True, "notify_mentions": True, "notify_here_channel": False,
        "keywords": [], "muted_channel_ids": [], "clear_after_minutes": 30,
    },
    "pc_notify": {
        "enabled": True,                 # Windows only - reads this PC's notification pop-ups
        "all_apps": False,
        "apps": ["Slack", "WhatsApp", "Outlook", "Mail", "Gmail", "Discord", "Telegram"],
        "ignore": [],
        "clear_after_minutes": 30,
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
    "system": {"keep_awake": True, "open_browser": True, "ui_port": 8766,
               "autostart": False, "start_minimized": False,
               # what the frame shows when Pixel Hub closes or steps aside for the iDotMatrix app:
               # own (its own content / GIF from the iDotMatrix app) | clock | animation | off | none
               "handback": "own",
               "pause_minutes": 30,
               "performance": "eco", "low_priority": True},
}

EFFECTS = [
    (1, "Sparkles on black (gentlest - most LEDs off)"),
    (5, "Rainbow sweep on black"),
    (6, "Color sparkles"),
    (2, "White sparkles, color fade"),
    (0, "Rainbow - horizontal (all LEDs on)"),
    (3, "Rainbow - vertical (all LEDs on)"),
    (4, "Rainbow - diagonal (all LEDs on)"),
]

UPDATE_MODES = {"gentle": 15, "balanced": 6, "live": 2}  # min seconds between routine frame updates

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


def _migrate(cfg: dict) -> bool:
    """One-time updates to saved settings. Returns True if anything changed."""
    done = cfg.setdefault("_migrations", [])
    changed = False
    if "no-teams" not in done:  # the user asked for Teams to be removed everywhere
        cfg["pc"]["apps"] = [a for a in cfg["pc"].get("apps", [])
                             if "teams" not in f"{a.get('label', '')} {a.get('match', '')}".lower()]
        cfg["pc_notify"]["apps"] = [a for a in cfg["pc_notify"].get("apps", []) if "teams" not in a.lower()]
        done.append("no-teams")
        changed = True
    return changed


def load() -> dict:
    DATA_DIR.mkdir(exist_ok=True)
    stored = {}
    if CONFIG_PATH.exists():
        stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg = deep_merge(DEFAULTS, stored)
    if _migrate(cfg):
        save(cfg)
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
