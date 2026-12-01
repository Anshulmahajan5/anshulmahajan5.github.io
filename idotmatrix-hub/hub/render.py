"""Draws every screen as a 32x32 Pillow image (or a list of GIF frames)."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from PIL import Image, ImageDraw

from .font import GLYPH_H, draw_text, sanitize, text_width

SIZE = 32
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
GRAY = (90, 90, 90)
DIM = (60, 60, 60)

# --------------------------------------------------------------------------
# Pixel-art icons. One char per pixel; '.' is transparent.
# --------------------------------------------------------------------------
PALETTE = {
    "W": (235, 235, 235),
    "G": (120, 120, 130),
    "Y": (255, 200, 0),
    "O": (255, 120, 0),
    "B": (40, 120, 255),
    "C": (120, 200, 255),
    "R": (224, 30, 90),
    "K": (54, 197, 240),
    "E": (46, 182, 125),
    "S": (236, 178, 46),
    "N": (60, 200, 90),
    "P": (180, 90, 255),
}

ICONS: dict[str, list[str]] = {
    # ---- weather (11x9) ----
    "sun": [
        ".....Y.....",
        "..Y.....Y..",
        "....YYY....",
        "...YYYYY...",
        "Y..YYYYY..Y",
        "...YYYYY...",
        "....YYY....",
        "..Y.....Y..",
        ".....Y.....",
    ],
    "moon": [
        "...YYY.....",
        "..YYY......",
        ".YYY.......",
        ".YY........",
        ".YY........",
        ".YYY.....Y.",
        "..YYYY.YY..",
        "...YYYYY...",
        "...........",
    ],
    "partly": [
        ".Y..Y......",
        "...YYY.....",
        "Y.YYYWWW...",
        "..YYWWWWW..",
        "...WWWWWWW.",
        "..WWWWWWWWW",
        "..WWWWWWWWW",
        "...GGGGGGG.",
        "...........",
    ],
    "cloud": [
        "...........",
        "....WWW....",
        "..WWWWWW...",
        ".WWWWWWWWW.",
        "WWWWWWWWWWW",
        "WWWWWWWWWWW",
        ".GGGGGGGGG.",
        "...........",
        "...........",
    ],
    "rain": [
        "....WWW....",
        "..WWWWWW...",
        ".WWWWWWWWW.",
        "WWWWWWWWWWW",
        ".GGGGGGGGG.",
        "...........",
        ".B..B..B...",
        "B..B..B....",
        "...........",
    ],
    "snow": [
        "....WWW....",
        "..WWWWWW...",
        ".WWWWWWWWW.",
        "WWWWWWWWWWW",
        ".GGGGGGGGG.",
        "...........",
        ".C...C...C.",
        "...C...C...",
        ".C...C...C.",
    ],
    "storm": [
        "....GGG....",
        "..GGGGGG...",
        ".GGGGGGGGG.",
        "GGGGGGGGGGG",
        ".GGGYGGGGG.",
        "...YY......",
        "..YYYY.....",
        "....Y......",
        "...Y.......",
    ],
    "fog": [
        "...........",
        "GGGGGGGG...",
        "...........",
        "..GGGGGGGGG",
        "...........",
        "GGGGGGGGG..",
        "...........",
        "..GGGGGGGG.",
        "...........",
    ],
    # ---- sources (7x7 / 9x7) ----
    "mail": [
        "#########",
        "##.....##",
        "#.#...#.#",
        "#..#.#..#",
        "#...#...#",
        "#.......#",
        "#########",
    ],
    "slack": [
        "..K.E..",
        "..K.E..",
        "RRKRERR",
        "..K.E..",
        "SSKSESS",
        "..K.E..",
        "..K.E..",
    ],
    "bell": [
        "...#...",
        "..###..",
        ".#####.",
        ".#####.",
        ".#####.",
        "#######",
        "...#...",
    ],
    "chat": [
        "#######",
        "#.....#",
        "#.#.#.#",
        "#.....#",
        "#######",
        ".##....",
        ".#.....",
    ],
    "dot": [
        ".###.",
        "#####",
        "#####",
        "#####",
        ".###.",
    ],
}


def icon_size(name: str) -> tuple[int, int]:
    rows = ICONS[name]
    return len(rows[0]), len(rows)


def draw_icon(draw: ImageDraw.ImageDraw, xy, name: str, color=None) -> None:
    """Draw an icon. '#' pixels use `color`; letters use PALETTE."""
    x0, y0 = xy
    for y, row in enumerate(ICONS[name]):
        for x, c in enumerate(row):
            if c == ".":
                continue
            fill = color if c == "#" else PALETTE.get(c, color or WHITE)
            draw.point((x0 + x, y0 + y), fill=fill)


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (SIZE, SIZE), BLACK)
    return img, ImageDraw.Draw(img)


def _centered_x(text: str, scale: int = 1) -> int:
    return max(0, (SIZE - text_width(text, scale)) // 2)


def weather_icon_for(code: int | None, is_day: bool = True) -> str:
    """Map an Open-Meteo WMO weather code to an icon name."""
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


# --------------------------------------------------------------------------
# Screens
# --------------------------------------------------------------------------
def render_home(
    now: datetime,
    weather: dict | None,
    badges: Iterable[tuple[str, tuple[int, int, int], int]] = (),
    hour24: bool = True,
    clock_color=(255, 255, 255),
) -> Image.Image:
    """Clock on top, weather in the middle, unread badges (or date) at the bottom.

    badges: (icon_name, color, count) tuples - only non-zero ones are shown.
    """
    img, d = _canvas()

    # --- clock: two big digit pairs (6x10 each digit) and a 2px colon ---
    hour = now.hour if hour24 else (now.hour % 12 or 12)
    hh, mm = f"{hour:02d}", f"{now.minute:02d}"
    if not hour24 and hh.startswith("0"):
        hh = " " + hh[1]
    draw_text(d, (0, 1), hh, clock_color, scale=2)
    d.rectangle((15, 4, 16, 5), fill=clock_color)
    d.rectangle((15, 8, 16, 9), fill=clock_color)
    draw_text(d, (18, 1), mm, clock_color, scale=2)

    # --- weather row ---
    if weather and weather.get("temp") is not None:
        icon = weather_icon_for(weather.get("code"), weather.get("is_day", True))
        draw_icon(d, (0, 13), icon)
        temp = f"{round(weather['temp'])}"
        tw = text_width(temp, scale=2)
        tx = min(SIZE - tw - 4, 13 + max(0, (15 - tw) // 2))
        tcol = _temp_color(weather["temp"], weather.get("unit", "C"))
        x = draw_text(d, (tx, 13), temp, tcol, scale=2)
        draw_text(d, (x - 1, 13), "°", tcol)
    else:
        draw_text(d, (_centered_x("NO WX"), 15), "NO WX", GRAY)

    # --- bottom row: badges if anything unread, otherwise the date ---
    active = [(n, c, k) for n, c, k in badges if k > 0][:3]
    if active:
        x = 0
        for name, color, count in active:
            d.rectangle((x, 25, x + 2, 29), fill=color)  # colored marker bar
            label = "9+" if count > 9 else str(count)
            x = draw_text(d, (x + 4, 25), label, WHITE) + 2
    else:
        date = now.strftime("%a %d").upper()
        draw_text(d, (_centered_x(date), 25), date, GRAY)
    return img


def _temp_color(temp: float, unit: str = "C"):
    c = temp if unit.upper() == "C" else (temp - 32) * 5 / 9
    if c <= 5:
        return (120, 200, 255)
    if c <= 18:
        return (120, 255, 200)
    if c <= 28:
        return (255, 220, 80)
    if c <= 35:
        return (255, 140, 40)
    return (255, 60, 40)


def render_summary(rows: list[dict]) -> Image.Image:
    """Up to 4 rows of `icon/marker  LABEL  value`.

    rows: dicts with keys label, value, color, and optional icon.
    """
    img, d = _canvas()
    for i, row in enumerate(rows[:4]):
        y = 1 + i * 8
        color = tuple(row.get("color", WHITE))
        d.rectangle((0, y, 1, y + GLYPH_H - 1), fill=color)
        value = sanitize(str(row.get("value", "")))[:4]
        vw = text_width(value)
        label_room = (SIZE - vw - 4 - 3) // 4  # chars that fit before the value
        label = sanitize(str(row.get("label", "")))[: max(1, label_room)]
        draw_text(d, (3, y), label, color)
        draw_text(d, (SIZE - vw, y), value, WHITE)
    if not rows:
        draw_text(d, (_centered_x("ALL"), 9), "ALL", (60, 200, 90))
        draw_text(d, (_centered_x("CLEAR"), 17), "CLEAR", (60, 200, 90))
    return img


def render_alert(
    source: str,
    icon: str,
    color,
    sender: str,
    message: str,
    step: int = 2,
    frame_ms: int = 70,
    max_frames: int = 140,
    max_chars: int = 48,
) -> tuple[list[Image.Image], list[int]]:
    """Animated alert: header (icon + source), sender line, big scrolling message.

    Returns (frames, durations_ms) suitable for an animated GIF.
    """
    source = sanitize(source)[:5].upper()
    sender = sanitize(sender)
    message = sanitize(message)[:max_chars] or "NEW MESSAGE"

    def base(flash: bool) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        img, d = _canvas()
        if flash:
            d.rectangle((0, 0, SIZE - 1, 9), fill=tuple(int(c * 0.35) for c in color))
        iw, ih = icon_size(icon)
        draw_icon(d, (1, 1 + (7 - ih) // 2 if ih < 8 else 1), icon, color)
        draw_text(d, (iw + 3, 2), source, WHITE if flash else color)
        return img, d

    frames: list[Image.Image] = []
    durations: list[int] = []

    # 1) attention flash
    for i in range(4):
        img, _ = base(flash=(i % 2 == 0))
        frames.append(img)
        durations.append(250)

    # 2) scrolling body (sender stays static: fewer changed pixels = smaller GIF)
    sender = sender[:8]
    msg_w = text_width(message, scale=2)
    travel = msg_w + SIZE
    n = min(max_frames, travel // step + 1)
    for i in range(n):
        img, d = base(flash=False)
        draw_text(d, (_centered_x(sender), 12), sender, (200, 200, 200))
        draw_text(d, (SIZE - i * step, 20), message, WHITE, scale=2)
        frames.append(img)
        durations.append(frame_ms)
    return frames, durations


def render_text_card(lines: list[tuple[str, tuple[int, int, int]]]) -> Image.Image:
    """Simple centered multi-line card (used for startup / errors)."""
    img, d = _canvas()
    top = (SIZE - len(lines) * 7 + 2) // 2
    for i, (text, color) in enumerate(lines[:4]):
        text = sanitize(text)[:8]
        draw_text(d, (_centered_x(text), top + i * 7), text, color)
    return img
