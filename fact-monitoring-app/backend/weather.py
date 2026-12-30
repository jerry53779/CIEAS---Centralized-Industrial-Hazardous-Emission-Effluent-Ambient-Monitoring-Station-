"""Free, zero-API-key Weather & Wind Service for FACT-UC dispersion modeling.

Priority:
1. On-site AWS / Anemometer injected via MQTT (hook: set_aws_weather)
2. Open-Meteo public forecast API (free, no key, cached 10 min)
3. MET Norway locationforecast 2.0 compact API (free, no key, compliant User-Agent)
4. Safe cached / offline baseline (explicitly labeled so operators know it's fallback)
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db import SITE_CENTER_LAT, SITE_CENTER_LON, get_kv, set_kv

IST = timezone(timedelta(hours=5, minutes=30))
CACHE_TTL_SECONDS = 600.0
AWS_STALE_SECONDS = 300.0

_MEM_CACHE: dict[str, Any] | None = None
_MEM_CACHE_TS: float = 0.0
_AWS_LIVE: dict[str, Any] | None = None
_AWS_LIVE_TS: float = 0.0


def compass_label(deg: float) -> str:
    dirs = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    idx = int(((deg % 360.0) + 11.25) // 22.5) % 16
    return dirs[idx]


def estimate_stability_class(
    wind_speed_ms: float,
    is_day: bool = True,
    cloud_cover_pct: float = 50.0,
) -> str:
    """Standard Turner / Pasquill-Gifford stability class (A-F) from wind speed, day/night, and cloud cover."""
    u = max(0.0, float(wind_speed_ms))
    cc = max(0.0, min(100.0, float(cloud_cover_pct)))

    if is_day:
        # Solar insolation proxy from cloud cover
        if cc < 30.0:
            insolation = "strong"
        elif cc < 70.0:
            insolation = "moderate"
        else:
            insolation = "slight"

        if u < 2.0:
            return {"strong": "A", "moderate": "B", "slight": "B"}[insolation]
        if u < 3.0:
            return {"strong": "B", "moderate": "B", "slight": "C"}[insolation]
        if u < 5.0:
            return {"strong": "B", "moderate": "C", "slight": "C"}[insolation]
        if u < 6.0:
            return {"strong": "C", "moderate": "D", "slight": "D"}[insolation]
        return "D"

    # Nighttime stability classes
    if u < 2.0:
        return "F" if cc < 50.0 else "E"
    if u < 3.0:
        return "F" if cc < 50.0 else "E"
    if u < 5.0:
        return "E" if cc < 50.0 else "D"
    return "D"


def set_aws_weather(payload: dict[str, Any]) -> None:
    """Hook for future physical MQTT anemometer / Automated Weather Station."""
    global _AWS_LIVE, _AWS_LIVE_TS
    wind_speed = float(payload["wind_speed_ms"])
    wind_dir = float(payload["wind_dir_from_deg"]) % 360.0
    temp_c = float(payload.get("temperature_c", 28.0))
    humidity = float(payload.get("humidity_pct", 70.0))
    cloud_cover = float(payload.get("cloud_cover_pct", 40.0))
    hour = datetime.now(IST).hour
    is_day = bool(payload.get("is_day", 6 <= hour < 18))
    stab = str(payload.get("stability_class") or estimate_stability_class(wind_speed, is_day, cloud_cover)).upper()

    _AWS_LIVE = {
        "source": "aws-mqtt",
        "sourceLabel": "On-site AWS (MQTT Live)",
        "isLive": True,
        "lat": float(payload.get("lat", SITE_CENTER_LAT)),
        "lon": float(payload.get("lon", SITE_CENTER_LON)),
        "windSpeedMs": round(wind_speed, 2),
        "windDirFromDeg": round(wind_dir, 1),
        "windDirFromCompass": compass_label(wind_dir),
        "windDirToDeg": round((wind_dir + 180.0) % 360.0, 1),
        "windDirToCompass": compass_label((wind_dir + 180.0) % 360.0),
        "temperatureC": round(temp_c, 1),
        "humidityPct": round(humidity, 1),
        "cloudCoverPct": round(cloud_cover, 0),
        "isDay": is_day,
        "stabilityClass": stab,
        "observedAt": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        "hourly": [],
    }
    _AWS_LIVE_TS = time.monotonic()


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "FACT-UC-CIEAS-Monitor/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_open_meteo(lat: float, lon: float) -> dict[str, Any]:
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat:.5f}&longitude={lon:.5f}"
        f"&current=temperature_2m,relative_humidity_2m,cloud_cover,wind_speed_10m,wind_direction_10m,is_day"
        f"&hourly=wind_speed_10m,wind_direction_10m,temperature_2m,cloud_cover,is_day"
        f"&wind_speed_unit=ms&forecast_days=1&timezone=Asia%2FKolkata"
    )
    data = _http_get_json(url)
    cur = data.get("current") or {}
    ws = float(cur.get("wind_speed_10m", 2.5))
    wd = float(cur.get("wind_direction_10m", 270.0)) % 360.0
    temp = float(cur.get("temperature_2m", 28.0))
    hum = float(cur.get("relative_humidity_2m", 70.0))
    cc = float(cur.get("cloud_cover", 40.0))
    is_day = bool(cur.get("is_day", 1))
    stab = estimate_stability_class(ws, is_day, cc)

    hourly_out = []
    h = data.get("hourly") or {}
    times = h.get("time") or []
    h_ws = h.get("wind_speed_10m") or []
    h_wd = h.get("wind_direction_10m") or []
    h_t = h.get("temperature_2m") or []
    h_cc = h.get("cloud_cover") or []
    h_day = h.get("is_day") or []
    now_hour_prefix = datetime.now(IST).strftime("%Y-%m-%dT%H")
    start_idx = next((i for i, t in enumerate(times) if str(t).startswith(now_hour_prefix)), 0)
    for i in range(start_idx, min(len(times), start_idx + 6)):
        h_s = float(h_ws[i]) if i < len(h_ws) and h_ws[i] is not None else ws
        h_d = float(h_wd[i]) if i < len(h_wd) and h_wd[i] is not None else wd
        h_c = float(h_cc[i]) if i < len(h_cc) and h_cc[i] is not None else cc
        h_dy = bool(h_day[i]) if i < len(h_day) and h_day[i] is not None else is_day
        hourly_out.append({
            "time": str(times[i])[11:16],
            "windSpeedMs": round(h_s, 2),
            "windDirFromDeg": round(h_d % 360.0, 1),
            "temperatureC": round(float(h_t[i]) if i < len(h_t) and h_t[i] is not None else temp, 1),
            "stabilityClass": estimate_stability_class(h_s, h_dy, h_c),
        })

    return {
        "source": "open-meteo",
        "sourceLabel": "Open-Meteo (Free, no key)",
        "isLive": True,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "windSpeedMs": round(ws, 2),
        "windDirFromDeg": round(wd, 1),
        "windDirFromCompass": compass_label(wd),
        "windDirToDeg": round((wd + 180.0) % 360.0, 1),
        "windDirToCompass": compass_label((wd + 180.0) % 360.0),
        "temperatureC": round(temp, 1),
        "humidityPct": round(hum, 1),
        "cloudCoverPct": round(cc, 0),
        "isDay": is_day,
        "stabilityClass": stab,
        "observedAt": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        "hourly": hourly_out,
    }


def _fetch_met_norway(lat: float, lon: float) -> dict[str, Any]:
    url = f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={lat:.4f}&lon={lon:.4f}"
    data = _http_get_json(url, headers={"User-Agent": "FACT-UC-CIEAS-Monitor/1.0 (environmental-monitoring)"})
    ts_list = (data.get("properties") or {}).get("timeseries") or []
    if not ts_list:
        raise RuntimeError("Empty MET Norway timeseries")
    details = ((ts_list[0].get("data") or {}).get("instant") or {}).get("details") or {}
    ws = float(details.get("wind_speed", 2.5))
    wd = float(details.get("wind_from_direction", 270.0)) % 360.0
    temp = float(details.get("air_temperature", 28.0))
    hum = float(details.get("relative_humidity", 70.0))
    cc = float(details.get("cloud_area_fraction", 40.0))
    hour = datetime.now(IST).hour
    is_day = 6 <= hour < 18
    return {
        "source": "met-norway",
        "sourceLabel": "MET Norway (Free, no key)",
        "isLive": True,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "windSpeedMs": round(ws, 2),
        "windDirFromDeg": round(wd, 1),
        "windDirFromCompass": compass_label(wd),
        "windDirToDeg": round((wd + 180.0) % 360.0, 1),
        "windDirToCompass": compass_label((wd + 180.0) % 360.0),
        "temperatureC": round(temp, 1),
        "humidityPct": round(hum, 1),
        "cloudCoverPct": round(cc, 0),
        "isDay": is_day,
        "stabilityClass": estimate_stability_class(ws, is_day, cc),
        "observedAt": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        "hourly": [],
    }


def _default_offline_weather(lat: float, lon: float) -> dict[str, Any]:
    hour = datetime.now(IST).hour
    is_day = 6 <= hour < 18
    ws, wd, cc = 3.0, 270.0, 40.0
    return {
        "source": "default-offline",
        "sourceLabel": "Offline Baseline (No Internet / AWS)",
        "isLive": False,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "windSpeedMs": ws,
        "windDirFromDeg": wd,
        "windDirFromCompass": compass_label(wd),
        "windDirToDeg": 90.0,
        "windDirToCompass": "E",
        "temperatureC": 29.0,
        "humidityPct": 72.0,
        "cloudCoverPct": cc,
        "isDay": is_day,
        "stabilityClass": estimate_stability_class(ws, is_day, cc),
        "observedAt": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        "hourly": [],
    }


def get_current_weather(
    lat: float = SITE_CENTER_LAT,
    lon: float = SITE_CENTER_LON,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return current wind/weather from AWS MQTT, cached Open-Meteo, MET Norway, or offline baseline."""
    global _MEM_CACHE, _MEM_CACHE_TS

    # 1. Fresh physical AWS reading takes highest priority
    if _AWS_LIVE is not None and (time.monotonic() - _AWS_LIVE_TS) < AWS_STALE_SECONDS:
        return dict(_AWS_LIVE)

    # 2. In-memory cache (10 min)
    if not force_refresh and _MEM_CACHE is not None and (time.monotonic() - _MEM_CACHE_TS) < CACHE_TTL_SECONDS:
        return dict(_MEM_CACHE)

    # 3. Try free no-key APIs
    for fetcher in (_fetch_open_meteo, _fetch_met_norway):
        try:
            wx = fetcher(lat, lon)
            _MEM_CACHE = wx
            _MEM_CACHE_TS = time.monotonic()
            try:
                set_kv("weather_cache", wx)
            except Exception:
                pass
            return dict(wx)
        except Exception:
            continue

    # 4. Persistent last-known cache from app_state.db
    try:
        cached = get_kv("weather_cache", {})
        if cached and "windSpeedMs" in cached:
            out = {**cached, "isLive": False, "source": "cached-offline", "sourceLabel": f"Last Cached ({cached.get('source', 'api')})"}
            return out
    except Exception:
        pass

    return _default_offline_weather(lat, lon)
