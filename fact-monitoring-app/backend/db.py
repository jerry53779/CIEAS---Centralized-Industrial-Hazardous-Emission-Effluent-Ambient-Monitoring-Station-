import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.config import APP_STATE_DB_PATH, SQLITE_TELEMETRY_PATH, SUPABASE_DB_URL

LIVE_CHANNELS = ("at2608", "at2605", "at2126", "hc901g")
TAG_TO_CHANNEL = {
    "AT2608": "at2608",
    "AT2605": "at2605",
    "AT2126": "at2126",
    "HC901G": "hc901g",
}

ALL_TAG_NAMES = (
    "AT1001 AT1002 AT1003 AT1004 AT2608 AT2605 AT2609 FT2601 AT207 AT208 AT209 AT210 "
    "HC101 HC102 HC103 HC901G HC902G HC903G HC904G HC905G HC906G HC907G HC908G HC909G "
    "HC910G HC911G HC912G HC913G AT1005 AT1006 AT1007 AT1008 HC915G HC916G HC917G "
    "AT2126 AT2107 AT2127 AI2105 AI2106 AI1013 AT903 AT904 AT905 AT2128 AT906 AT907 "
    "HC2101 HC2102 HC2103 AI6823 AIT6823 AIL6823 FI6823 AT2619 AT3403 AT3402 AIT6350 "
    "AIT6351 CH60_PM AIT5350 AIT5351 CH63_PM AIL1331A FI1214 AIL1333"
).split(" ")

OFFLINE_INDEXES = {39, 53, 62}

KNOWN_OVERRIDES = {
    "AT2608": {"param": "Ammoniacal nitrogen", "value": 18.52, "unit": "mg/L", "limit": 25.0, "area": "ETP outlet 1"},
    "AT2605": {"param": "Effluent pH", "value": 7.21, "unit": "pH", "limit": 8.0, "area": "ETP outlet 1"},
    "AT207": {"param": "Reformer stack SO2", "value": 1624.0, "unit": "mg/Nm3", "limit": 1500.0, "area": "Stack 1 · X201"},
    "AT208": {"param": "Reformer stack NOx", "value": 148.0, "unit": "mg/Nm3", "limit": 350.0, "area": "Stack 1 · X201"},
    "HC901G": {"param": "Hydrocarbon detector", "value": 12.4, "unit": "%LEL", "limit": 20.0, "area": "H201 floor 1"},
    "HC903G": {"param": "Hydrocarbon detector", "value": 22.8, "unit": "%LEL", "limit": 20.0, "area": "H201 floor 1"},
    "AT1002": {"param": "Ambient ammonia", "value": 16.4, "unit": "ppm", "limit": 25.0, "area": "Front end yard"},
    "AI2105": {"param": "Flue gas oxygen", "value": 4.82, "unit": "%", "limit": 10.0, "area": "CPP boiler 1"},
    "AT2126": {"param": "200T Boiler stack analyzer", "value": 1085.0, "unit": "mg/Nm3", "limit": 1200.0, "area": "200T Boiler Stack"},
}

DEFAULT_CONFIG = {
    "stationName": "FACT-UC Central Monitoring Station",
    "siteCode": "FACT_UC",
    "dashboardPath": "/fact-demo",
    "timezone": "Asia/Kolkata · IST (UTC+05:30)",
    "scanInterval": 5,
    "staleTimeout": 60,
    "brokerAddress": "10.174.236.198",
    "brokerPort": 1883,
    "mqttTopic": "fact/uc/tcp/registers",
    "clientId": "FACT_UC_SCADA_MASTER",
    "keepalive": 60,
    "storageFile": "public.telemetry_readings (Supabase)",
    "retentionDays": 365,
    "writeInterval": 5,
    "maxDiskGb": 20,
    "toggles": {
        "autoConnect": True,
        "autoLog": True,
        "sms": True,
        "email": True,
        "tls": False,
        "stale": True,
    },
    "recipients": [
        {
            "initials": "GM",
            "name": "General Manager",
            "detail": "SMS + official email · Critical and high",
            "tier": "Primary",
        },
        {
            "initials": "SE",
            "name": "Senior Environmental Engineer",
            "detail": "Official email · All alarm severity",
            "tier": "Secondary",
        },
    ],
    "lastSaved": "Today at 09:18",
}

DEFAULT_PROFILE = {
    "firstName": "Arun",
    "lastName": "Kumar",
    "email": "arun.kumar@factltd.com",
    "phone": "+91 98470 24118",
    "employeeId": "FACT-UC-1842",
    "role": "Shift Supervisor",
    "department": "Central Monitoring & Environment",
    "shift": "Shift A · 06:00–14:00",
    "language": "English",
    "timezone": "Asia/Kolkata · IST",
}

SEED_ALARMS = [
    ("Critical", "Active", "2026-12-08 10:42:18", "AT207", "SO₂ above high-high threshold", "Ammonia plant · Stack 1 — X201", "1,724 mg/Nm³", "18 min"),
    ("High", "Active", "2026-12-08 10:39:46", "HC903G", "Hydrocarbon concentration high", "Ammonia plant · H201 floor 1", "22.8 %LEL", "21 min"),
    ("Advisory", "Unacknowledged", "2026-12-08 10:11:02", "AT2608", "Calibration due in 12 days", "Utilities & ETP · Outlet 1", "ETP outlet 1", "8 min"),
    ("High", "Cleared", "2026-12-08 08:04:29", "AT1002", "Ambient ammonia excursion", "Ammonia plant · Front end yard", "28.6 ppm", "12 min"),
    ("Advisory", "Cleared", "2026-12-08 02:31:14", "AI2105", "Flue gas O₂ below normal band", "Captive power · Boiler 1", "1.92 %", "6 min"),
    ("High", "Cleared", "2026-12-07 16:49:08", "AT2605", "Effluent pH above permitted range", "Utilities & ETP · Outlet 1", "8.62 pH", "34 min"),
    ("Critical", "Cleared", "2026-12-07 00:22:51", "HC901G", "Detector loop signal fault", "Ammonia plant · H201 floor 1", "3.41 mA", "17 min"),
    ("Advisory", "Cleared", "2026-12-06 14:18:36", "AT208", "Analyzer calibration drift detected", "Ammonia plant · Stack 1 — X201", "+3.8% drift", "1 hr"),
    ("High", "Cleared", "2026-12-05 08:03:11", "FT2601", "Effluent flow above high threshold", "Utilities & ETP · Outlet 1", "84.1 m³/h", "42 min"),
]


def _get_state_conn() -> sqlite3.Connection:
    db_path = Path(APP_STATE_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_state_db() -> None:
    with _get_state_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag TEXT UNIQUE NOT NULL,
                param TEXT NOT NULL,
                plant TEXT NOT NULL,
                area TEXT NOT NULL,
                unit TEXT NOT NULL,
                baseline_value REAL NOT NULL,
                limit_high REAL NOT NULL,
                limit_high_high REAL NOT NULL,
                register INTEGER NOT NULL,
                online INTEGER NOT NULL DEFAULT 1,
                quality TEXT NOT NULL DEFAULT 'Good',
                calibration TEXT NOT NULL DEFAULT 'Valid',
                is_hardware_live INTEGER NOT NULL DEFAULT 0,
                channel_key TEXT
            );

            CREATE TABLE IF NOT EXISTS alarms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                tag TEXT NOT NULL,
                message TEXT NOT NULL,
                area TEXT NOT NULL,
                value TEXT NOT NULL,
                duration TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS kv_store (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        tag_count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        if tag_count == 0:
            rows = []
            for index, tag in enumerate(ALL_TAG_NAMES):
                override = KNOWN_OVERRIDES.get(tag, {})
                plant = (
                    "Ammonia Plant" if index < 35 else
                    "Captive Power Plant" if index < 50 else
                    "Fertilizer ETP Outlet 2" if index < 54 else
                    "Sulphuric & AS Plants" if index < 57 else
                    "AMOPHOS Plants"
                )
                area = override.get("area") or (
                    "Ammonia Leak Detectors" if index < 4 else
                    "ETP Outlet 1" if index < 8 else
                    "Stack 1 · X201" if index < 12 else
                    "Process Area HC" if index < 15 else
                    f"H201 · Floor {min(3, (index - 13) // 3 + 1)}" if index < 24 else
                    "Synthesis & Storage" if index < 35 else
                    "200T Boiler Stack" if index < 38 else
                    "CPP Stack Analyzers" if index < 47 else
                    "CPP Fuel Yard" if index < 50 else
                    "ETP Outlet 2" if index < 54 else
                    "Process Stacks" if index < 57 else
                    "AMOPHOS Stack" if index < 63 else
                    "ETP1 Outlet"
                )
                channel_key = TAG_TO_CHANNEL.get(tag)
                online = 1 if channel_key else 0
                is_hc = tag.startswith("HC")
                is_flow = tag.startswith("FI") or tag.startswith("FT")
                is_ph = tag in ("AT2605", "AI6823", "AIL1331A")
                param = override.get("param") or (
                    "Hydrocarbon detector" if is_hc else
                    "Effluent flow" if is_flow else
                    "Effluent pH" if is_ph else
                    "Particulate matter" if "PM" in tag else
                    "Process analyzer" if tag.startswith("AI") else
                    "Gas analyzer"
                )
                unit = override.get("unit") or (
                    "%LEL" if is_hc else
                    "m³/h" if is_flow else
                    "pH" if is_ph else
                    "mg/Nm³" if "PM" in tag else
                    "ppm" if index < 8 else
                    "mg/Nm³"
                )
                mod = 9 if is_ph else 18 if is_hc else 42 if is_flow else 480
                default_val = round(((index * 7.31 + 4.2) % mod) + (0 if is_ph else 1), 2 if (is_ph or is_hc) else 1)
                value = float(override.get("value", default_val))
                limit_high = float(override.get("limit", 8 if is_ph else 20 if is_hc else 40 if is_flow else 25 if unit == "ppm" else 450))
                limit_hh = round(limit_high * 1.22, 1)
                quality = "Good" if online else "No signal"
                calibration = "Calibration due" if index < 8 else "Valid"
                rows.append((
                    tag, param, plant, area, unit, value, limit_high, limit_hh,
                    40001 + index * 2, online, quality, calibration,
                    1 if channel_key else 0, channel_key
                ))
            conn.executemany(
                """
                INSERT INTO tags (
                    tag, param, plant, area, unit, baseline_value, limit_high, limit_high_high,
                    register, online, quality, calibration, is_hardware_live, channel_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

        # Ensure only active MQTT hardware channels are marked online; all others stay offline
        conn.execute("UPDATE tags SET online = 1, quality = 'Good' WHERE is_hardware_live = 1")
        conn.execute("UPDATE tags SET online = 0, quality = 'No signal' WHERE is_hardware_live = 0")

        alarm_count = conn.execute("SELECT COUNT(*) FROM alarms").fetchone()[0]
        if alarm_count == 0:
            conn.executemany(
                """
                INSERT INTO alarms (level, state, created_at, tag, message, area, value, duration, acknowledged)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                SEED_ALARMS,
            )

        # Clear any active seeded alarms belonging to offline non-MQTT tags
        conn.execute(
            """
            UPDATE alarms
            SET state = 'Cleared'
            WHERE state IN ('Active', 'Unacknowledged')
              AND tag IN (SELECT tag FROM tags WHERE is_hardware_live = 0)
            """
        )

        if not conn.execute("SELECT 1 FROM kv_store WHERE key='config'").fetchone():
            conn.execute("INSERT INTO kv_store (key, value) VALUES ('config', ?)", (json.dumps(DEFAULT_CONFIG),))
        if not conn.execute("SELECT 1 FROM kv_store WHERE key='profile'").fetchone():
            conn.execute("INSERT INTO kv_store (key, value) VALUES ('profile', ?)", (json.dumps(DEFAULT_PROFILE),))


def _normalize_pg_row(row: dict[str, Any]) -> dict[str, Any]:
    ts = row["received_at_local"]
    ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
    return {
        "id": row["id"],
        "received_at": ts_iso,
        "device_ip": row.get("device_ip") or "192.168.1.50",
        "mqtt_topic": row.get("mqtt_topic") or "fact/uc/tcp/registers",
        "channels": {
            ch.upper(): {
                "raw": row.get(f"{ch}_raw"),
                "ma": row.get(f"{ch}_ma"),
                "value": row.get(f"{ch}_val"),
                "fault": bool(row.get(f"{ch}_fault")),
            }
            for ch in LIVE_CHANNELS
        },
    }


def _normalize_sqlite_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "received_at": row["received_at"],
        "device_ip": row["device_ip"] or "192.168.1.50",
        "mqtt_topic": "fact/uc/tcp/registers",
        "channels": {
            ch.upper(): {
                "raw": row[f"{ch}_raw"],
                "ma": row[f"{ch}_ma"],
                "value": row[f"{ch}_val"],
                "fault": bool(row[f"{ch}_fault"]),
            }
            for ch in LIVE_CHANNELS
        },
    }


def fetch_telemetry_rows(limit: int = 100, offset: int = 0, hours: int | None = None) -> tuple[list[dict[str, Any]], int, str]:
    """Fetch telemetry rows from Supabase PostgreSQL, falling back to local SQLite if unreachable."""
    if SUPABASE_DB_URL:
        try:
            with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, row_factory=dict_row) as pg:
                where_clause = ""
                params: list[Any] = []
                if hours is not None:
                    where_clause = "WHERE received_at_utc >= NOW() - make_interval(hours => %s)"
                    params.append(int(hours))
                total = pg.execute(
                    f"SELECT COUNT(*) AS cnt FROM public.telemetry_readings {where_clause}",
                    params,
                ).fetchone()["cnt"]
                rows = pg.execute(
                    f"""
                    SELECT id, received_at_local, mqtt_topic, device_ip,
                           at2608_raw, at2608_ma, at2608_val, at2608_fault,
                           at2605_raw, at2605_ma, at2605_val, at2605_fault,
                           at2126_raw, at2126_ma, at2126_val, at2126_fault,
                           hc901g_raw, hc901g_ma, hc901g_val, hc901g_fault
                    FROM public.telemetry_readings
                    {where_clause}
                    ORDER BY id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*params, limit, offset),
                ).fetchall()
                return [_normalize_pg_row(r) for r in rows], int(total), "supabase"
        except Exception:
            pass

    sqlite_path = Path(SQLITE_TELEMETRY_PATH)
    if sqlite_path.exists():
        with sqlite3.connect(str(sqlite_path)) as conn:
            conn.row_factory = sqlite3.Row
            total = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            rows = conn.execute(
                "SELECT * FROM readings ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            return [_normalize_sqlite_row(r) for r in rows], int(total), "sqlite"

    return [], 0, "none"


def sync_live_alarms(latest_row: dict[str, Any] | None, tags: list[dict[str, Any]]) -> None:
    if not latest_row:
        return
    channels = latest_row["channels"]
    now_str = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    with _get_state_conn() as conn:
        for t in tags:
            if not t["is_hardware_live"]:
                continue
            ch_key = (t.get("channel_key") or t["tag"]).upper()
            ch = channels.get(ch_key)
            if not ch or ch["value"] is None:
                continue
            val = float(ch["value"])
            fault = bool(ch["fault"])
            limit_h = float(t["limit_high"])
            limit_hh = float(t["limit_high_high"])

            if fault:
                level = "Critical"
                msg = f"{t['param']} loop signal fault"
                val_str = f"{ch['ma']} mA"
            elif val >= limit_hh:
                level = "Critical"
                msg = f"{t['param']} above high-high threshold"
                val_str = f"{val:g} {t['unit']}"
            elif val >= limit_h:
                level = "High"
                msg = f"{t['param']} above high threshold"
                val_str = f"{val:g} {t['unit']}"
            else:
                conn.execute(
                    "UPDATE alarms SET state='Cleared' WHERE tag=? AND state IN ('Active','Unacknowledged')",
                    (t["tag"],),
                )
                continue

            existing = conn.execute(
                "SELECT id, state FROM alarms WHERE tag=? AND level=? AND state IN ('Active','Unacknowledged') ORDER BY id DESC LIMIT 1",
                (t["tag"], level),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE alarms SET value=?, created_at=? WHERE id=?",
                    (val_str, now_str, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO alarms (level, state, created_at, tag, message, area, value, duration, acknowledged)
                    VALUES (?, 'Active', ?, ?, ?, ?, ?, 'Live', 0)
                    """,
                    (level, now_str, t["tag"], msg, f"{t['plant']} · {t['area']}", val_str),
                )


def get_all_tags() -> list[dict[str, Any]]:
    with _get_state_conn() as conn:
        rows = conn.execute("SELECT * FROM tags ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def create_tag(payload: dict[str, Any]) -> dict[str, Any]:
    with _get_state_conn() as conn:
        max_reg = conn.execute("SELECT COALESCE(MAX(register), 40001) FROM tags").fetchone()[0]
        register = int(payload.get("register") or (max_reg + 2))
        limit_h = float(payload["limit_high"])
        limit_hh = float(payload.get("limit_high_high") or round(limit_h * 1.22, 1))
        is_live = 1 if payload.get("is_hardware_live") else 0
        channel_key = (payload.get("channel_key") or "").strip().lower() or None
        if is_live and not channel_key:
            channel_key = payload["tag"].strip().lower()
        online = 1 if is_live else 0
        quality = "Good" if online else "No signal"
        cur = conn.execute(
            """
            INSERT INTO tags (
                tag, param, plant, area, unit, baseline_value, limit_high, limit_high_high,
                register, online, quality, calibration, is_hardware_live, channel_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["tag"].strip().upper(),
                payload["param"].strip(),
                payload["plant"].strip(),
                payload["area"].strip(),
                payload["unit"].strip(),
                float(payload.get("baseline_value", 0.0)),
                limit_h,
                limit_hh,
                register,
                online,
                quality,
                payload.get("calibration", "Valid"),
                is_live,
                channel_key,
            ),
        )
        row = conn.execute("SELECT * FROM tags WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def update_tag(tag_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
    with _get_state_conn() as conn:
        existing = conn.execute("SELECT * FROM tags WHERE id=?", (tag_id,)).fetchone()
        if not existing:
            return None

        new_tag = str(payload.get("tag", existing["tag"])).strip().upper()
        old_tag = existing["tag"]
        limit_h = float(payload.get("limit_high", existing["limit_high"]))
        limit_hh = float(payload.get("limit_high_high", existing["limit_high_high"]))
        is_live = 1 if payload.get("is_hardware_live", existing["is_hardware_live"]) else 0
        raw_ch = payload.get("channel_key", existing["channel_key"])
        channel_key = str(raw_ch).strip().lower() if raw_ch else None
        if is_live and not channel_key:
            channel_key = new_tag.lower()
        if not is_live:
            channel_key = None
        online = 1 if is_live else 0
        quality = "Good" if online else "No signal"

        conn.execute(
            """
            UPDATE tags
            SET tag=?, param=?, plant=?, area=?, unit=?, baseline_value=?,
                limit_high=?, limit_high_high=?, register=?, online=?, quality=?,
                calibration=?, is_hardware_live=?, channel_key=?
            WHERE id=?
            """,
            (
                new_tag,
                str(payload.get("param", existing["param"])).strip(),
                str(payload.get("plant", existing["plant"])).strip(),
                str(payload.get("area", existing["area"])).strip(),
                str(payload.get("unit", existing["unit"])).strip(),
                float(payload.get("baseline_value", existing["baseline_value"])),
                limit_h,
                limit_hh,
                int(payload.get("register", existing["register"])),
                online,
                quality,
                str(payload.get("calibration", existing["calibration"])).strip(),
                is_live,
                channel_key,
                tag_id,
            ),
        )
        if new_tag != old_tag:
            conn.execute("UPDATE alarms SET tag=? WHERE tag=?", (new_tag, old_tag))
        if not is_live:
            conn.execute(
                "UPDATE alarms SET state='Cleared' WHERE tag=? AND state IN ('Active','Unacknowledged')",
                (new_tag,),
            )
        row = conn.execute("SELECT * FROM tags WHERE id=?", (tag_id,)).fetchone()
    return dict(row)


def delete_tag(tag_id: int) -> bool:
    with _get_state_conn() as conn:
        existing = conn.execute("SELECT tag FROM tags WHERE id=?", (tag_id,)).fetchone()
        if not existing:
            return False
        conn.execute("DELETE FROM tags WHERE id=?", (tag_id,))
    return True


def get_alarms(hours: int = 720, severity: str = "All severity") -> list[dict[str, Any]]:
    with _get_state_conn() as conn:
        rows = conn.execute("SELECT * FROM alarms ORDER BY id DESC").fetchall()
    now = datetime.now()
    result = []
    for r in rows:
        item = dict(r)
        if severity != "All severity" and item["level"] != severity:
            continue
        try:
            dt = datetime.strptime(item["created_at"][:19], "%Y-%m-%d %H:%M:%S")
            age_hours = max(0.0, (now - dt).total_seconds() / 3600.0)
        except Exception:
            age_hours = 0.5
        if age_hours > hours and hours < 720:
            # Keep recent or seed items within requested window if within 720h
            continue
        item["ageHours"] = round(age_hours, 2)
        result.append(item)
    return result


def acknowledge_alarm(alarm_id: int) -> bool:
    with _get_state_conn() as conn:
        cur = conn.execute(
            "UPDATE alarms SET acknowledged=1, state=CASE WHEN state='Cleared' THEN 'Cleared' ELSE 'Acknowledged' END WHERE id=?",
            (alarm_id,),
        )
    return cur.rowcount > 0


def acknowledge_all_alarms() -> int:
    with _get_state_conn() as conn:
        cur = conn.execute(
            "UPDATE alarms SET acknowledged=1, state='Acknowledged' WHERE state IN ('Active', 'Unacknowledged')"
        )
    return cur.rowcount


def get_kv(key: str, default: dict[str, Any]) -> dict[str, Any]:
    with _get_state_conn() as conn:
        row = conn.execute("SELECT value FROM kv_store WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_kv(key: str, data: dict[str, Any]) -> dict[str, Any]:
    with _get_state_conn() as conn:
        conn.execute(
            "INSERT INTO kv_store (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(data)),
        )
    return data
