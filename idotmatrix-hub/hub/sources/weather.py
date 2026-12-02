"""Current weather from Open-Meteo (free, no API key)."""

from __future__ import annotations

import asyncio
import logging

import aiohttp

from ..state import HubState
from ..system import http_session

log = logging.getLogger("hub.weather")

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


async def _resolve_location(session: aiohttp.ClientSession, cfg: dict) -> tuple[float, float]:
    if cfg.get("latitude") is not None and cfg.get("longitude") is not None:
        return float(cfg["latitude"]), float(cfg["longitude"])
    city = cfg.get("city")
    if not city:
        raise ValueError("weather: set either city or latitude+longitude in config.toml")
    async with session.get(GEOCODE_URL, params={"name": city, "count": 1}) as r:
        r.raise_for_status()
        data = await r.json()
    if not data.get("results"):
        raise ValueError(f"weather: could not find city {city!r}")
    hit = data["results"][0]
    log.info("weather: %s -> %s, %s (%.3f, %.3f)", city, hit.get("name"), hit.get("country"),
             hit["latitude"], hit["longitude"])
    _place[0] = ", ".join(x for x in (hit.get("name"), hit.get("country")) if x)
    return hit["latitude"], hit["longitude"]


_place = [""]


async def run(state: HubState, cfg: dict) -> None:
    unit = cfg.get("unit", "C").upper()
    interval = max(300, int(cfg.get("refresh_minutes", 15)) * 60)
    async with http_session() as session:
        lat = lon = None
        while True:
            try:
                if lat is None:
                    lat, lon = await _resolve_location(session, cfg)
                params = {
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,weather_code,is_day",
                    "temperature_unit": "fahrenheit" if unit == "F" else "celsius",
                }
                async with session.get(FORECAST_URL, params=params) as r:
                    r.raise_for_status()
                    cur = (await r.json())["current"]
                state.set_weather({
                    "temp": cur["temperature_2m"],
                    "code": cur["weather_code"],
                    "is_day": bool(cur.get("is_day", 1)),
                    "unit": unit,
                })
                log.info("weather: %s°%s code=%s", cur["temperature_2m"], unit, cur["weather_code"])
                from datetime import datetime

                state.status("weather", True, f"{_place[0] or 'Your location'}: {cur['temperature_2m']}°{unit} "
                                              f"(updated {datetime.now():%H:%M})")
                await asyncio.sleep(interval)
            except ValueError as exc:
                log.error("%s", exc)
                state.status("weather", False, str(exc).replace("weather: ", "") + " - check the spelling, or set latitude/longitude")
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("weather fetch failed: %s (retrying in 2 min)", exc)
                hint = ""
                if "CERTIFICATE" in str(exc).upper():
                    hint = " - HTTPS certificate problem; run 'pip install --upgrade certifi'"
                elif "connect" in str(exc).lower() or "name" in str(exc).lower():
                    hint = " - can't reach open-meteo.com; check internet, VPN or firewall"
                state.status("weather", False, f"Can't get weather: {exc}{hint}. Retrying in 2 min.")
                await asyncio.sleep(120)
