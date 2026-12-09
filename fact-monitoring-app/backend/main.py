import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.config import APPEND_INTERVAL_SECONDS, DIST_DIR, ENABLE_MQTT_INGESTOR
from backend.db import (
    DEFAULT_CONFIG,
    DEFAULT_PROFILE,
    acknowledge_alarm,
    acknowledge_all_alarms,
    create_tag,
    delete_tag,
    fetch_telemetry_rows,
    get_alarms,
    get_all_tags,
    get_kv,
    init_state_db,
    set_kv,
    sync_live_alarms,
    update_tag,
)
from backend.mqtt_ingestor import MqttTelemetryIngestor

ingestor = MqttTelemetryIngestor()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_state_db()
    if ENABLE_MQTT_INGESTOR:
        ingestor.start()
    yield
    if ENABLE_MQTT_INGESTOR:
        ingestor.stop()


app = FastAPI(title="FACT-UC Central Monitoring API", version="4.2.18", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class NewTagPayload(BaseModel):
    tag: str
    param: str
    plant: str
    area: str
    unit: str
    limit_high: float
    limit_high_high: float | None = None
    baseline_value: float = 0.0
    modbus_register: int | None = Field(default=None, alias="register")
    calibration: str = "Valid"
    is_hardware_live: bool = False
    channel_key: str | None = None


class UpdateTagPayload(BaseModel):
    tag: str | None = None
    param: str | None = None
    plant: str | None = None
    area: str | None = None
    unit: str | None = None
    limit_high: float | None = None
    limit_high_high: float | None = None
    baseline_value: float | None = None
    modbus_register: int | None = Field(default=None, alias="register")
    calibration: str | None = None
    is_hardware_live: bool | None = None
    channel_key: str | None = None


def _seconds_ago(ts_str: str | None) -> int | None:
    if not ts_str:
        return None
    try:
        clean = ts_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return max(0, int((datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()))
    except Exception:
        return None


def _merge_live_tags(tags: list[dict[str, Any]], latest_row: dict[str, Any] | None) -> list[dict[str, Any]]:
    channels = latest_row["channels"] if latest_row else {}
    ago = _seconds_ago(latest_row["received_at"]) if latest_row else None
    merged = []
    for t in tags:
        is_live = bool(t["is_hardware_live"])
        ch_key = (t.get("channel_key") or t["tag"]).upper()
        ch = channels.get(ch_key) if is_live else None
        if is_live:
            live_val = ch["value"] if ch and ch["value"] is not None else t["baseline_value"]
            live_ma = ch["ma"] if ch and ch["ma"] is not None else round(4.0 + (live_val / max(t["limit_high"], 1.0)) * 12.0, 2)
            live_raw = ch["raw"] if ch else None
            fault = bool(ch["fault"]) if ch else False
            online = (ch is not None and ch["value"] is not None) and (not fault)
            tone = "warning" if (fault or live_val >= t["limit_high"]) else "normal"
            last_seen = (
                f"{ago} sec ago" if (ago is not None and ago < 120)
                else f"{max(1, ago // 60)} min ago" if ago is not None
                else "Waiting"
            )
            quality = "Fault" if fault else ("Good" if online else "No signal")
        else:
            live_val = 0.0
            live_ma = 0.0
            live_raw = None
            fault = False
            online = False
            tone = "normal"
            last_seen = "Offline"
            quality = "No signal"

        merged.append({
            "id": t["id"],
            "tag": t["tag"],
            "param": t["param"],
            "plant": t["plant"],
            "area": t["area"],
            "unit": t["unit"],
            "value": round(float(live_val), 2),
            "ma": round(float(live_ma), 2),
            "raw": live_raw,
            "fault": fault,
            "limit": float(t["limit_high"]),
            "highHigh": float(t["limit_high_high"]),
            "register": int(t["register"]),
            "online": online,
            "tone": tone,
            "lastSeen": last_seen,
            "quality": quality,
            "calibration": t["calibration"],
            "isHardwareLive": is_live,
            "channelKey": (t.get("channel_key") or "").upper(),
        })
    return merged


@app.get("/api/health")
def health():
    rows, total, source = fetch_telemetry_rows(limit=1, offset=0)
    latest = rows[0] if rows else None
    return {
        "status": "ok",
        "source": source,
        "totalRecords": total,
        "lastWrite": latest["received_at"] if latest else None,
        "lastWriteSecondsAgo": _seconds_ago(latest["received_at"]) if latest else None,
        "scanIntervalSeconds": APPEND_INTERVAL_SECONDS,
        "mqttIngestorEnabled": ENABLE_MQTT_INGESTOR,
        "mqttConnected": ingestor.connected if ENABLE_MQTT_INGESTOR else None,
    }


@app.get("/api/dashboard")
def get_dashboard():
    rows, total_records, source = fetch_telemetry_rows(limit=40, offset=0)
    latest = rows[0] if rows else None
    raw_tags = get_all_tags()
    sync_live_alarms(latest, raw_tags)
    tags = _merge_live_tags(raw_tags, latest)
    alarms = get_alarms(hours=720)

    online_count = sum(1 for t in tags if t["online"])
    offline_count = len(tags) - online_count
    active_alarms = [a for a in alarms if a["state"] in ("Active", "Unacknowledged")]
    critical_or_high = sum(1 for a in active_alarms if a["level"] in ("Critical", "High"))
    advisory_count = sum(1 for a in active_alarms if a["level"] == "Advisory")
    health_pct = round((online_count / max(len(tags), 1)) * 100, 1)

    # Put all live UNO R4 hardware tags first, followed by key plant sensors
    live_tags = [t for t in tags if t["isHardwareLive"]]
    live_names = {t["tag"] for t in live_tags}
    fallback_names = ["AT207", "AT208", "HC903G", "AT1002", "AI2105"]
    by_name = {t["tag"]: t for t in tags}
    critical_sensors = live_tags + [by_name[name] for name in fallback_names if name in by_name and name not in live_names]

    chrono_rows = list(reversed(rows[:24]))
    trend_series = [
        {
            "time": r["received_at"][11:19] if len(r["received_at"]) >= 19 else r["received_at"],
            "AT2608": r["channels"]["AT2608"]["value"],
            "AT2605": r["channels"]["AT2605"]["value"],
            "AT2126": r["channels"]["AT2126"]["value"],
            "HC901G": r["channels"]["HC901G"]["value"],
        }
        for r in chrono_rows
    ]

    area_rows = [
        {"name": "Ammonia plant", "screens": 13, "health": 92, "status": f"{max(1, critical_or_high)} attention" if critical_or_high else "Nominal"},
        {"name": "Captive power", "screens": 5, "health": 100, "status": "Nominal"},
        {"name": "Fertilizer plant", "screens": 4, "health": 98, "status": "Nominal"},
        {"name": "Utilities & ETP", "screens": 2, "health": 96, "status": f"{advisory_count} advisory" if advisory_count else "Nominal"},
    ]

    return {
        "source": source,
        "deviceIp": latest["device_ip"] if latest else "192.168.1.50",
        "lastWrite": latest["received_at"] if latest else None,
        "lastWriteSecondsAgo": _seconds_ago(latest["received_at"]) if latest else None,
        "kpis": {
            "totalTags": len(tags),
            "onlineCount": online_count,
            "offlineCount": offline_count,
            "activeAlarms": critical_or_high,
            "advisoryAlarms": advisory_count,
            "systemHealth": health_pct,
            "historianCount": total_records,
        },
        "criticalSensors": critical_sensors,
        "tags": tags,
        "alarms": alarms[:10],
        "areaRows": area_rows,
        "trendSeries": trend_series,
    }


@app.get("/api/trends/{tag}")
def get_tag_trends(tag: str, range: str = Query("8H", pattern="^(1H|8H|24H|7D)$")):
    hours_map = {"1H": 1, "8H": 8, "24H": 24, "7D": 168}
    limit_map = {"1H": 60, "8H": 120, "24H": 200, "7D": 300}
    hours = hours_map[range]
    rows, _, source = fetch_telemetry_rows(limit=limit_map[range], offset=0, hours=hours)
    if not rows:
        rows, _, source = fetch_telemetry_rows(limit=limit_map[range], offset=0)

    raw_tags = get_all_tags()
    match = next((t for t in raw_tags if t["tag"].upper() == tag.upper()), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Tag {tag} not found")

    latest_row = rows[0] if rows else None
    merged_tag = _merge_live_tags([match], latest_row)[0]

    points = []
    if match["is_hardware_live"] and rows:
        key = (match.get("channel_key") or match["tag"]).upper()
        for r in reversed(rows):
            ch = r["channels"].get(key)
            if ch and ch["value"] is not None:
                ts = r["received_at"]
                label = ts[11:16] if len(ts) >= 16 else ts
                points.append({
                    "time": ts,
                    "label": label,
                    "value": float(ch["value"]),
                    "ma": float(ch["ma"]) if ch["ma"] is not None else None,
                    "raw": ch["raw"],
                    "fault": bool(ch["fault"]),
                })

    vals = [p["value"] for p in points] if points else [0.0]
    return {
        "source": source,
        "range": range,
        "tag": merged_tag,
        "stats": {
            "current": merged_tag["value"] if merged_tag["online"] else 0.0,
            "average": round(sum(vals) / len(vals), 2) if points else 0.0,
            "minimum": round(min(vals), 2) if points else 0.0,
            "maximum": round(max(vals), 2) if points else 0.0,
            "limit": merged_tag["limit"],
            "loopCurrentMa": merged_tag["ma"] if merged_tag["online"] else 0.0,
            "rawAdc": merged_tag["raw"],
            "dataQualityPct": 100.0 if merged_tag["online"] else 0.0,
        },
        "points": points,
    }


@app.get("/api/historian")
def get_historian(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    hours: int | None = Query(None, ge=1, le=720),
):
    rows, total, source = fetch_telemetry_rows(limit=limit, offset=offset, hours=hours)
    return {"source": source, "total": total, "limit": limit, "offset": offset, "rows": rows}


@app.get("/api/historian/export")
def export_historian(hours: int | None = Query(None)):
    rows, _, _ = fetch_telemetry_rows(limit=1000, offset=0, hours=hours)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "received_at", "device_ip", "mqtt_topic",
        "at2608_val", "at2608_ma", "at2608_raw", "at2608_fault",
        "at2605_val", "at2605_ma", "at2605_raw", "at2605_fault",
        "at2126_val", "at2126_ma", "at2126_raw", "at2126_fault",
        "hc901g_val", "hc901g_ma", "hc901g_raw", "hc901g_fault",
    ])
    for r in rows:
        c = r["channels"]
        writer.writerow([
            r["id"], r["received_at"], r["device_ip"], r["mqtt_topic"],
            c["AT2608"]["value"], c["AT2608"]["ma"], c["AT2608"]["raw"], c["AT2608"]["fault"],
            c["AT2605"]["value"], c["AT2605"]["ma"], c["AT2605"]["raw"], c["AT2605"]["fault"],
            c["AT2126"]["value"], c["AT2126"]["ma"], c["AT2126"]["raw"], c["AT2126"]["fault"],
            c["HC901G"]["value"], c["HC901G"]["ma"], c["HC901G"]["raw"], c["HC901G"]["fault"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=fact_historian_export.csv"},
    )


@app.get("/api/alarms")
def list_alarms(hours: int = Query(24), severity: str = Query("All severity")):
    alarms = get_alarms(hours=hours, severity=severity)
    all_alarms = get_alarms(hours=720, severity="All severity")
    return {
        "alarms": alarms,
        "totalRetained": len(all_alarms),
        "counts": {
            "critical": sum(1 for a in all_alarms if a["level"] == "Critical" and a["state"] != "Cleared"),
            "high": sum(1 for a in all_alarms if a["level"] == "High" and a["state"] != "Cleared"),
            "advisory": sum(1 for a in all_alarms if a["level"] == "Advisory" and a["state"] != "Cleared"),
            "cleared": sum(1 for a in alarms if a["state"] == "Cleared"),
        },
    }


@app.post("/api/alarms/{alarm_id}/acknowledge")
def ack_single_alarm(alarm_id: int):
    if not acknowledge_alarm(alarm_id):
        raise HTTPException(status_code=404, detail="Alarm not found")
    return {"ok": True}


@app.post("/api/alarms/acknowledge-all")
def ack_all():
    count = acknowledge_all_alarms()
    return {"ok": True, "acknowledged": count}


@app.get("/api/alarms/export")
def export_alarms(hours: int = Query(720), severity: str = Query("All severity")):
    alarms = get_alarms(hours=hours, severity=severity)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "level", "state", "created_at", "tag", "message", "area", "value", "duration"])
    for a in alarms:
        writer.writerow([a["id"], a["level"], a["state"], a["created_at"], a["tag"], a["message"], a["area"], a["value"], a["duration"]])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=fact_alarms_export.csv"},
    )


@app.get("/api/tags")
def list_tags():
    rows, _, _ = fetch_telemetry_rows(limit=1, offset=0)
    latest = rows[0] if rows else None
    return {"tags": _merge_live_tags(get_all_tags(), latest)}


@app.post("/api/tags")
def add_tag(payload: NewTagPayload):
    try:
        created = create_tag(payload.model_dump(by_alias=True))
        rows, _, _ = fetch_telemetry_rows(limit=1, offset=0)
        latest = rows[0] if rows else None
        if created["is_hardware_live"] and latest:
            sync_live_alarms(latest, [created])
        return {"tag": _merge_live_tags([created], latest)[0]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/tags/{tag_id}")
def edit_tag(tag_id: int, payload: UpdateTagPayload):
    data = payload.model_dump(by_alias=True, exclude_none=True)
    try:
        updated = update_tag(tag_id, data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Tag not found")
    rows, _, _ = fetch_telemetry_rows(limit=1, offset=0)
    latest = rows[0] if rows else None
    sync_live_alarms(latest, [updated])
    return {"tag": _merge_live_tags([updated], latest)[0]}


@app.delete("/api/tags/{tag_id}")
def remove_tag(tag_id: int):
    if not delete_tag(tag_id):
        raise HTTPException(status_code=404, detail="Tag not found")
    return {"ok": True}


@app.get("/api/tags/export")
def export_tags():
    rows, _, _ = fetch_telemetry_rows(limit=1, offset=0)
    tags = _merge_live_tags(get_all_tags(), rows[0] if rows else None)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "tag", "plant", "area", "param", "register", "unit", "value", "limit", "highHigh", "online", "quality", "calibration"])
    for t in tags:
        writer.writerow([t["id"], t["tag"], t["plant"], t["area"], t["param"], t["register"], t["unit"], t["value"], t["limit"], t["highHigh"], t["online"], t["quality"], t["calibration"]])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=fact_tag_register.csv"},
    )


@app.get("/api/config")
def read_config():
    stored = get_kv("config", DEFAULT_CONFIG)
    merged = {**DEFAULT_CONFIG, **stored}
    merged["toggles"] = {**DEFAULT_CONFIG["toggles"], **(stored.get("toggles") or {})}
    if not merged.get("recipients"):
        merged["recipients"] = DEFAULT_CONFIG["recipients"]
    return merged


@app.put("/api/config")
def save_config(payload: dict[str, Any]):
    payload["lastSaved"] = datetime.now().astimezone().strftime("Today at %H:%M")
    return set_kv("config", payload)


@app.get("/api/profile")
def read_profile():
    return get_kv("profile", DEFAULT_PROFILE)


@app.put("/api/profile")
def save_profile(payload: dict[str, Any]):
    return set_kv("profile", payload)


if DIST_DIR.exists():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(DIST_DIR / "index.html"))
