"""Pixel-art cards for a 32x32 LED frame.

Every screen is a "card": a rounded 1-px border in the card's accent color, a
header row (icon + time), a body, and often a progress bar along the bottom -
the same language as the mockups, scaled down to 32x32 real pixels.
"""

from __future__ import annotations

import math
import time as _time
from datetime import datetime

from PIL import Image, ImageDraw

from .font import BIG_H, big_width, draw_big, draw_text, sanitize, text_width

SIZE = 32
BLACK = (0, 0, 0)
WHITE = (240, 240, 240)
SOFT = (170, 170, 185)
DIM = (80, 80, 95)
TRACK = (35, 35, 45)
GREEN = (40, 220, 90)
RED = (235, 40, 50)

LINE_CHARS = 7  # 3x5 font: 7 chars = 27 px, fits inside the border

# Default accent colors per card (editable in the control panel).
DEFAULT_COLORS = {
    "clock": (60, 110, 235),
    "weather_pc": (30, 170, 235),
    "pc": (40, 210, 90),
    "apps": (110, 100, 240),
    "unread": (200, 200, 210),
    "notifications": (245, 200, 30),
    "music": (190, 70, 235),
    "mail": (30, 150, 245),
    "slack": (170, 70, 235),
    "phone": (245, 200, 30),
    "meeting": (40, 215, 90),
    "render": (255, 140, 20),
    "alarm": (240, 50, 50),
}

# --------------------------------------------------------------------------
# Icons ('.' transparent, '#' = accent color, letters = PALETTE)
# --------------------------------------------------------------------------
PALETTE = {
    "W": (235, 235, 235), "G": (120, 120, 130), "Y": (255, 200, 0), "O": (255, 120, 0),
    "B": (40, 120, 255), "C": (120, 200, 255), "R": (224, 30, 90), "K": (54, 197, 240),
    "E": (46, 182, 125), "S": (236, 178, 46), "D": (20, 20, 30),
}

ICONS: dict[str, list[str]] = {
    "sun": [".....Y.....", "..Y.....Y..", "....YYY....", "...YYYYY...", "Y..YYYYY..Y",
            "...YYYYY...", "....YYY....", "..Y.....Y..", ".....Y....."],
    "moon": ["...YYY.....", "..YYY......", ".YYY.......", ".YY........", ".YY........",
             ".YYY.....Y.", "..YYYY.YY..", "...YYYYY...", "..........."],
    "partly": [".Y..Y......", "...YYY.....", "Y.YYYWWW...", "..YYWWWWW..", "...WWWWWWW.",
               "..WWWWWWWWW", "..WWWWWWWWW", "...GGGGGGG.", "..........."],
    "cloud": ["...........", "....WWW....", "..WWWWWW...", ".WWWWWWWWW.", "WWWWWWWWWWW",
              "WWWWWWWWWWW", ".GGGGGGGGG.", "...........", "..........."],
    "rain": ["....WWW....", "..WWWWWW...", ".WWWWWWWWW.", "WWWWWWWWWWW", ".GGGGGGGGG.",
             "...........", ".B..B..B...", "B..B..B....", "..........."],
    "snow": ["....WWW....", "..WWWWWW...", ".WWWWWWWWW.", "WWWWWWWWWWW", ".GGGGGGGGG.",
             "...........", ".C...C...C.", "...C...C...", ".C...C...C."],
    "storm": ["....GGG....", "..GGGGGG...", ".GGGGGGGGG.", "GGGGGGGGGGG", ".GGGYGGGGG.",
              "...YY......", "..YYYY.....", "....Y......", "...Y......."],
    "fog": ["...........", "GGGGGGGG...", "...........", "..GGGGGGGGG", "...........",
            "GGGGGGGGG..", "...........", "..GGGGGGGG.", "..........."],
    "mail": ["#########", "##.....##", "#.#...#.#", "#..#.#..#", "#...#...#", "#.......#", "#########"],
    "slack": ["..K.E..", "..K.E..", "RRKRERR", "..K.E..", "SSKSESS", "..K.E..", "..K.E.."],
    "bell": ["...#...", "..###..", ".#####.", ".#####.", ".#####.", "#######", "...#..."],
    "chat": ["#######", "#.....#", "#.#.#.#", "#.....#", "#######", ".##....", ".#....."],
    "note": ["..#####", "..#...#", "..#...#", "..#...#", "###.###", "###.###"],
    "calendar": [".#.....#.", "#########", "#########", "#.......#", "#.#.#.#.#",
                 "#.......#", "#.#.#.#.#", "#########"],
    "clapper": ["W.W.W.W.W", "WWWWWWWWW", ".........", "#########", "#.......#", "#.......#", "#########"],
    "laptop": [".#######.", ".#DDDDD#.", ".#DDDDD#.", ".#DDDDD#.", ".#######.", "#########"],
    "chip": [".#.#.#.", "#######", ".#...#.", "##...##", ".#...#.", "#######", ".#.#.#."],
    "alarm": ["##.....##", "#.#####.#", ".#.....#.", "#...#...#", "#...#...#",
              "#...##..#", "#.......#", ".#.....#.", "..#####.."],
    "grid": ["###.###", "#.#.#.#", "###.###", ".......", "###.###", "#.#.#.#", "###.###"],
}


def icon_size(name: str) -> tuple[int, int]:
    rows = ICONS[name]
    return len(rows[0]), len(rows)


def draw_icon(d: ImageDraw.ImageDraw, xy, name: str, color=None, scale: int = 1) -> None:
    x0, y0 = xy
    for y, row in enumerate(ICONS[name]):
        for x, c in enumerate(row):
            if c != ".":
                fill = color if c == "#" else PALETTE.get(c, color or WHITE)
                px, py = x0 + x * scale, y0 + y * scale
                d.rectangle((px, py, px + scale - 1, py + scale - 1), fill=fill)


def weather_icon_for(code: int | None, is_day: bool = True) -> str:
    if code is None:
        return "cloud"
    if code == 0:
        return "sun" if is_day else "moon"
    if code in (1, 2):
        return "partly" if is_day else "moon"
    if code == 3:
        return "cloud"
    if code in (45, 48):
        return "fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    if 51 <= code <= 82:
        return "rain"
    return "cloud"


def weather_word(code: int | None) -> str:
    return {"sun": "CLEAR", "moon": "CLEAR", "partly": "PARTLY", "cloud": "CLOUDY", "fog": "FOG",
            "snow": "SNOW", "storm": "STORM", "rain": "RAIN"}[weather_icon_for(code)]


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------
def _dim(color, f: float):
    return tuple(int(c * f) for c in color)


# Border brightness (0-1). The border pixels are lit on every screen, so they're
# dimmed by default to spread LED wear more evenly. Set by the screen director.
STYLE = {"border": 0.6}


def card(color, glow: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Black canvas with a rounded 1-px border in `color`."""
    img = Image.new("RGB", (SIZE, SIZE), BLACK)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, SIZE - 1, SIZE - 1), outline=_dim(color, STYLE["border"]))
    for x, y in ((0, 0), (SIZE - 1, 0), (0, SIZE - 1), (SIZE - 1, SIZE - 1)):
        d.point((x, y), fill=BLACK)
    if glow:
        d.rectangle((1, 1, SIZE - 2, SIZE - 2), outline=_dim(color, 0.35))
    return img, d


def time_text(now: datetime, hour24: bool) -> str:
    if hour24:
        return now.strftime("%H:%M")
    return f"{now.hour % 12 or 12}:{now.minute:02d}"


def tight_width(text: str) -> int:
    """Width of text drawn with draw_tight (':' is only 1 px wide)."""
    return sum(1 if ch == ":" else 3 for ch in text) + max(0, len(text) - 1)


def draw_tight(d, xy, text: str, color) -> None:
    x, y = xy
    for ch in text:
        if ch == ":":
            d.point((x, y + 1), fill=color)
            d.point((x, y + 3), fill=color)
            x += 2
        else:
            draw_text(d, (x, y), ch, color)
            x += 4


def header(d, icon: str, color, now: datetime, hour24: bool, badge: int = 0) -> None:
    """Icon top-left, small time top-right, optional red badge on the icon."""
    w, h = icon_size(icon)
    draw_icon(d, (2, 2 + max(0, (7 - h) // 2)), icon, color)
    if badge:
        bx = 2 + w - 2
        d.rectangle((bx, 1, bx + 2, 3), fill=RED)
    t = time_text(now, hour24)
    draw_tight(d, (SIZE - 2 - tight_width(t), 3), t, SOFT)


def bar(d, y: int, frac: float, color, x0: int = 2, x1: int = SIZE - 3, h: int = 2) -> None:
    frac = max(0.0, min(1.0, frac))
    d.rectangle((x0, y, x1, y + h - 1), fill=TRACK)
    fill_to = x0 + round((x1 - x0 + 1) * frac) - 1
    if fill_to >= x0:
        d.rectangle((x0, y, fill_to, y + h - 1), fill=color)


def centered(d, y: int, text: str, color) -> None:
    text = text[:LINE_CHARS]
    draw_text(d, ((SIZE - text_width(text)) // 2, y), text, color)


def wrap(text: str, width: int = LINE_CHARS) -> list[str]:
    """Word-wrap for the 3x5 font; long words are hard-split."""
    words, lines, cur = sanitize(text).upper().split(), [], ""
    for w in words:
        while len(w) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(w[:width])
            w = w[width:]
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def page(lines: list[str], per_page: int, page_seconds: float = 2.5, now: float | None = None) -> list[str]:
    """Pick the page of `lines` to show right now (rotates over time)."""
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)] or [[""]]
    idx = int((now or _time.time()) / page_seconds) % len(pages)
    return pages[idx]


def age_text(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 1:
        return "NOW"
    if m < 60:
        return f"{m}M"
    h = m // 60
    return f"{h}H" if h < 24 else f"{h // 24}D"


def mmss(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}:{(seconds % 3600) // 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


def level_bars(d, x: int, y_base: int, frac: float, color, n: int = 4) -> None:
    """Little signal-style bars (like the mockup), lit up to `frac`."""
    lit = round(frac * n)
    for i in range(n):
        hgt = 2 + i
        d.rectangle((x + i * 2, y_base - hgt + 1, x + i * 2, y_base), fill=color if i < lit else TRACK)


def human_rate(bps: float) -> str:
    if bps >= 1e6:
        v = bps / 1e6
        return (f"{v:.1f}" if v < 10 else f"{int(v)}") + "M"
    if bps >= 1e3:
        return f"{int(bps / 1e3)}K"
    return f"{int(bps)}B"


# --------------------------------------------------------------------------
# Cards
# --------------------------------------------------------------------------
def card_clock(now, weather, pc, color, hour24=True, online=True, opts=None):
    o = opts or {}
    img, d = card(color)
    if online:
        d.rectangle((28, 2, 29, 3), fill=GREEN)
    t = time_text(now, hour24)
    tw = big_width(t)
    if hour24:
        draw_big(d, ((SIZE - tw) // 2, 6), t, WHITE)
    else:
        ampm = "AM" if now.hour < 12 else "PM"
        total = tw + 2 + text_width(ampm)
        x = draw_big(d, ((SIZE - total) // 2, 6), t, WHITE)
        draw_text(d, (x + 2, 8), ampm, SOFT)
    if o.get("show_date", True):
        centered(d, 15, now.strftime("%a %d").upper(), SOFT)
    if o.get("show_weather", True) and weather and weather.get("temp") is not None:
        draw_icon(d, (2, 20), weather_icon_for(weather.get("code"), weather.get("is_day", True)))
        draw_text(d, (14, 22), f"{round(weather['temp'])}°", WHITE)
    if o.get("show_cpu", True) and pc:
        level_bars(d, 25, 28, pc.get("cpu", 0) / 100, color, n=3)
    return img


METRICS = {
    "cpu": ("CPU", lambda p: f"{int(p.get('cpu') or 0)}%", (90, 170, 255)),
    "ram": ("RAM", lambda p: f"{int(p.get('ram') or 0)}%", (40, 210, 90)),
    "gpu": ("GPU", lambda p: "-" if p.get("gpu") is None else f"{int(p['gpu'])}%", (170, 90, 255)),
    "gpu_temp": ("TEMP", lambda p: "-" if p.get("gpu_temp") is None else f"{int(p['gpu_temp'])}°", (255, 120, 60)),
    "net_down": ("DL", lambda p: human_rate(p.get("net_down", 0)), (200, 200, 210)),
    "net_up": ("UL", lambda p: human_rate(p.get("net_up", 0)), (200, 200, 210)),
}


def card_weather_pc(weather, pc, color, opts=None):
    o = opts or {}
    img, d = card(color)
    if weather and weather.get("temp") is not None:
        draw_icon(d, (2, 2), weather_icon_for(weather.get("code"), weather.get("is_day", True)))
        temp = f"{round(weather['temp'])}°"
        draw_big(d, (SIZE - 2 - big_width(temp), 3), temp, WHITE)
    else:
        centered(d, 4, "NO WX", DIM)
    d.line((2, 12, SIZE - 3, 12), fill=_dim(color, 0.6))
    pc = pc or {}
    keys = [o.get("row1", "cpu"), o.get("row2", "ram"), o.get("row3", "net_down")]
    for i, key in enumerate(keys):
        if key not in METRICS:
            continue
        label, fmt, col = METRICS[key]
        value = fmt(pc)
        y = 14 + i * 6
        draw_text(d, (2, y), label, col)
        draw_text(d, (SIZE - 2 - text_width(value), y), value, WHITE)
    return img


def card_pc(pc, color, opts=None):
    o = opts or {}
    img, d = card(color)
    pc = pc or {}
    draw_icon(d, (2, 2), "laptop", (60, 150, 255))
    d.rectangle((28, 2, 29, 3), fill=GREEN)
    level_bars(d, 13, 7, pc.get("cpu", 0) / 100, (60, 200, 230), n=6)
    rows = [("CPU", pc.get("cpu"), (90, 170, 255)), ("RAM", pc.get("ram"), (40, 210, 90))]
    if o.get("show_gpu", True) and pc.get("gpu") is not None:
        rows.append(("GPU", pc.get("gpu"), (170, 90, 255)))
    for i, (label, val, col) in enumerate(rows):
        y = 10 + i * 6
        v = int(val or 0)
        draw_text(d, (2, y), label, col)
        draw_text(d, (14, y), f"{min(v, 99):02d}", WHITE)
        bar(d, y + 1, v / 100, col, x0=22, x1=29, h=3)
    y = 10 + len(rows) * 6
    if y <= 24 and o.get("show_net", True):
        down = "↓" + human_rate(pc.get("net_down", 0))
        up = "↑" + human_rate(pc.get("net_up", 0))
        draw_text(d, (2, y), down, SOFT)
        if text_width(down) + text_width(up) + 2 <= SIZE - 4:
            draw_text(d, (SIZE - 2 - text_width(up), y), up, SOFT)
    return img


def card_apps(apps: list[dict], color):
    """apps: [{label, running, color}] - green dot = running."""
    img, d = card(color)
    draw_icon(d, (2, 2), "grid", color)
    draw_text(d, (11, 3), "APPS", SOFT)
    for i, app in enumerate(apps[:4]):
        y = 11 + i * 5
        label = sanitize(app.get("label", "?")).upper()[:5]
        draw_text(d, (2, y), label, tuple(app.get("color", WHITE)))
        dot = GREEN if app.get("running") else DIM
        d.rectangle((27, y + 1, 29, y + 3), fill=dot)
    return img


def card_unread(rows: list[dict], color):
    img, d = card(color)
    for i, row in enumerate(rows[:4]):
        y = 3 + i * 7
        col = tuple(row.get("color", WHITE))
        value = sanitize(str(row.get("value", "")))[:3]
        label = sanitize(str(row.get("label", ""))).upper()[: 6 - len(value) // 2]
        d.rectangle((2, y, 3, y + 4), fill=col)
        draw_text(d, (5, y), label[:4], col)
        draw_text(d, (SIZE - 2 - text_width(value), y), value, WHITE)
    if not rows:
        centered(d, 10, "ALL", GREEN)
        centered(d, 17, "CLEAR", GREEN)
    return img


def card_notifications(items: list[dict], now: datetime, color, hour24=True):
    """Recent phone/app notifications: [{label, color, time}] newest first."""
    img, d = card(color)
    header(d, "bell", color, now, hour24, badge=len(items))
    shown = items[:3] if len(items) <= 3 else items[:2]
    for i, it in enumerate(shown):
        y = 11 + i * 6
        draw_text(d, (2, y), sanitize(it["label"]).upper()[:4], tuple(it.get("color", WHITE)))
        a = age_text(now.timestamp() - it["time"])
        draw_text(d, (SIZE - 2 - text_width(a), y), a, SOFT)
    if len(items) > 3:
        draw_text(d, (2, 23), f"+{len(items) - 2} MORE", DIM)
    if not items:
        centered(d, 16, "NONE", DIM)
    return img


def card_music(music: dict, now: datetime, color, hour24=True, opts=None):
    o = opts or {}
    img, d = card(color)
    draw_icon(d, (2, 2), "note", color)
    t = now.timestamp()
    static = (3, 5, 2, 4, 3)  # still equalizer: no extra frame updates
    for i in range(5):
        if not music.get("playing"):
            h = 1
        elif o.get("animate"):
            h = 2 + int(3 * (1 + math.sin(t * 3.1 + i * 1.7)) / 2 + (i % 2))
        else:
            h = static[i]
        d.rectangle((19 + i * 2, 8 - h, 19 + i * 2, 7), fill=(60, 150, 255))
    title = wrap(music.get("title") or "UNKNOWN")
    artist = wrap(music.get("artist") or "") if o.get("show_artist", True) else [""]
    if artist == [""]:  # use both lines for the title
        lines = page(title, 2, 4)
        for i, line in enumerate(lines):
            draw_text(d, (2, 10 + i * 6), line, color)
    else:
        draw_text(d, (2, 10), page(title, 1, 4)[0], color)
        draw_text(d, (2, 16), page(artist, 1, 4)[0], SOFT)
    pos, dur = music.get("position") or 0, music.get("duration") or 0
    if dur and o.get("show_time", True):
        draw_tight(d, (2, 22), mmss(pos), WHITE)
        right = mmss(dur)
        draw_tight(d, (SIZE - 2 - tight_width(right), 22), right, DIM)
    if dur and o.get("show_bar", True):
        bar(d, 28, pos / dur, color)
    if not dur:
        draw_text(d, (2, 22), "PLAYING" if music.get("playing") else "PAUSED", SOFT)
    return img


def card_message(kind_icon: str, color, sender: str, text: str, now: datetime,
                 remaining: float, hour24=True, badge: int = 0, age: str | None = None,
                 layout: str = "detail", show_text: bool = True):
    """Mail / Slack / phone notification.

    layout "detail": header, sender, 2 paged lines of text, timer bar
           "count":  big icon + big unread number
           "sender": who it's from, nothing about the content
    """
    if layout == "count":
        img, d = card(color)
        w, h = icon_size(kind_icon)
        draw_icon(d, ((SIZE - w * 2) // 2, 3), kind_icon, color, scale=2)
        n = str(max(1, badge)) if badge < 100 else "99"
        total = big_width(n) + 2 + text_width("NEW")
        x = draw_big(d, ((SIZE - total) // 2, 19), n, WHITE)
        draw_text(d, (x + 2, 21), "NEW", SOFT)
        bar(d, 28, remaining, color)
        return img
    img, d = card(color)
    header(d, kind_icon, color, now, hour24, badge=badge)
    if layout == "sender":
        draw_text(d, (2, 10), "FROM", DIM)
        for i, line in enumerate(wrap(sender)[:2]):
            draw_text(d, (2, 16 + i * 6), line, color)
        bar(d, 28, remaining, color)
        return img
    if not show_text:
        text = "NEW MESSAGE"
    s = sanitize(sender).upper()
    if age:
        s = s[: LINE_CHARS - len(age) - 1]
        draw_text(d, (SIZE - 2 - text_width(age), 10), age, DIM)
    draw_text(d, (2, 10), s[:LINE_CHARS], color)
    for i, line in enumerate(page(wrap(text), 2)):
        draw_text(d, (2, 16 + i * 6), line, WHITE if i == 0 else SOFT)
    bar(d, 28, remaining, color)
    return img


def card_meeting(meeting: dict, now: datetime, color, hour24=True, window_min: int = 15, opts=None):
    o = opts or {}
    img, d = card(color)
    header(d, "calendar", color, now, hour24)
    secs = meeting["start"].timestamp() - now.timestamp()
    if o.get("show_title", True):
        lines = wrap(meeting.get("title") or "MEETING")
        draw_text(d, (2, 11), page(lines, 1, 4)[0], color)
    else:
        draw_text(d, (2, 11), "MEETING", color)
    if secs > 0 and o.get("style", "minutes") == "mmss":
        cd = mmss(secs)
        draw_big(d, ((SIZE - big_width(cd)) // 2, 18), cd, GREEN if secs > 120 else (255, 200, 0))
        bar(d, 27, 1 - secs / (window_min * 60), color)
    elif secs >= 60:
        mins = math.ceil(secs / 60)  # changes once a minute -> one frame update per minute
        big = f"{mins // 60}:{mins % 60:02d}" if mins >= 60 else str(mins)
        unit = "H" if mins >= 60 else "MIN"
        total = big_width(big) + 2 + text_width(unit)
        x = draw_big(d, ((SIZE - total) // 2, 18), big, GREEN if mins > 2 else (255, 200, 0))
        draw_text(d, (x + 2, 20), unit, SOFT)
        bar(d, 27, 1 - mins / max(1, window_min), color)
    elif secs > 0:
        draw_text(d, ((SIZE - text_width("NOW", 2)) // 2, 17), "NOW", (255, 200, 0), scale=2)
    else:
        centered(d, 18, "NOW", (255, 200, 0))
        centered(d, 24, "JOIN!", WHITE)
    return img


def card_render(render: dict, now: datetime, color, opts=None):
    o = opts or {}
    img, d = card(color)
    draw_icon(d, (2, 2), "clapper", color)
    jobs = int(render.get("jobs") or 1)
    if jobs > 1:
        name = f"{jobs}JOB"[:4] if jobs < 10 else "9+JB"
    elif o.get("show_name", True):
        name = sanitize(render.get("name") or "RENDER").upper()[:4]
    else:
        name = ""
    draw_text(d, (SIZE - 2 - text_width(name), 3), name, color)
    prog = render.get("progress")
    cx, cy = 15.5, 17.5
    for ang in range(0, 360, 4):
        a = math.radians(ang - 90)
        if prog is None:  # unknown progress: rotating arc
            lit = ((ang - now.timestamp() * 120) % 360) < 90
        else:
            lit = ang < prog * 360
        col = color if lit else TRACK
        for r in (6.6, 7.6):
            d.point((round(cx + r * math.cos(a)), round(cy + r * math.sin(a))), fill=col)
    label = f"{int(prog * 100)}%" if prog is not None else "..."
    draw_text(d, (16 - text_width(label) // 2, 16), label, WHITE)
    eta = render.get("eta")
    elapsed = now.timestamp() - (render.get("started") or now.timestamp())
    mode = o.get("bottom", "eta")
    if mode == "frames" and render.get("frames"):
        frame = int(render.get("frame") or 0)
        bottom, col = f"{frame}/{int(render['frames'])}", SOFT
    elif mode == "eta" and eta:
        bottom, col = mmss(eta), SOFT
    else:
        bottom, col = mmss(elapsed), DIM
    draw_tight(d, ((SIZE - tight_width(bottom)) // 2, 26), bottom, col)
    return img


def card_alarm(alarm: dict, now: datetime, color, hour24=True, opts=None):
    o = opts or {}
    flash = o.get("flash", True) and int(now.timestamp() / 2) % 2 == 0  # toggles every 2 s
    img, d = card(color if flash else (255, 200, 0), glow=flash)
    draw_icon(d, (11, 2), "alarm", (255, 200, 0) if flash else color)
    centered(d, 13, "WAKE UP", WHITE)
    m = alarm.get("meeting") or {}
    if m.get("start"):
        t = time_text(m["start"], hour24)
        centered(d, 19, t, (255, 200, 0))
    if o.get("show_meeting", True):
        title = wrap(m.get("title") or "")
        centered(d, 25, page(title, 1, 4)[0], SOFT)
    return img


def effect_preview(style: int, colors: list, t: float) -> Image.Image:
    """Rough still of a built-in frame animation (the frame draws the real thing)."""
    import colorsys
    import random

    img = Image.new("RGB", (SIZE, SIZE), BLACK)
    d = ImageDraw.Draw(img)
    rnd = random.Random(int(t))
    cols = [tuple(c) for c in colors] or [WHITE]
    if style in (1, 6, 2):
        if style == 2:
            hue = (t / 20) % 1
            bg = tuple(int(c * 60) for c in colorsys.hsv_to_rgb(hue, 1, 1))
            d.rectangle((0, 0, SIZE - 1, SIZE - 1), fill=bg)
        n = 70 if style == 1 else 260
        for _ in range(n):
            c = WHITE if style == 2 else rnd.choice(cols)
            d.point((rnd.randrange(SIZE), rnd.randrange(SIZE)), fill=c)
        return img
    for x in range(SIZE):
        for y in range(SIZE):
            pos = {0: y, 3: x, 4: x + y, 5: x - y}.get(style, x) / (SIZE * (2 if style in (4, 5) else 1))
            r, g, b = colorsys.hsv_to_rgb((pos + t / 10) % 1, 1, 1)
            if style == 5 and (x + y + int(t * 3)) % 6:
                continue
            d.point((x, y), fill=(int(r * 255), int(g * 255), int(b * 255)))
    return img


def card_text(lines: list[tuple[str, tuple]], color=(60, 200, 90)):
    img, d = card(color)
    top = (SIZE - len(lines) * 7 + 2) // 2
    for i, (text, col) in enumerate(lines[:4]):
        centered(d, top + i * 7, sanitize(text).upper(), col)
    return img
