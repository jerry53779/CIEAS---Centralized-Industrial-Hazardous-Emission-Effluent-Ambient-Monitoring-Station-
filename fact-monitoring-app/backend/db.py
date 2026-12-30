import json
import sqlite3
from contextlib import contextmanager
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


HARDWARE_DEFAULTS = {
    "AT2608": {"board": 1, "pin": "A0", "lrv": 0.0, "urv": 50.0, "session_name": "Ammonia — ETP Outlet 1", "description": "ETP OUTLET 1 NH3-N ANALYZER (UNO R4 · A0)"},
    "AT2605": {"board": 1, "pin": "A1", "lrv": 0.0, "urv": 14.0, "session_name": "Ammonia — ETP Outlet 1", "description": "ETP OUTLET 1 EFFLUENT PH (UNO R4 · A1)"},
    "AT2126": {"board": 1, "pin": "A2", "lrv": 0.0, "urv": 1200.0, "session_name": "Captive Power — 200T Boiler Stack", "description": "200T BOILER STACK ANALYZER (UNO R4 · A2)"},
    "HC901G": {"board": 1, "pin": "A3", "lrv": 0.0, "urv": 100.0, "session_name": "Ammonia — H201 Floor 1", "description": "HYDROCARBON DETECTOR (UNO R4 · A3)"},
}

# Approximate FACT Udyogamandal site center (editable per tag in Configuration/Map)
SITE_CENTER_LAT = 10.0769
SITE_CENTER_LON = 76.2994

TAG_MAP_DEFAULTS: dict[str, dict[str, Any]] = {
    "HC901G": {"lat": 10.0774, "lon": 76.2988, "release_height_m": 4.0, "flue_flow_m3_s": None, "chemical": "HC_CH4", "is_plume_source": 1},
    "HC903G": {"lat": 10.0776, "lon": 76.2991, "release_height_m": 4.0, "flue_flow_m3_s": None, "chemical": "HC_CH4", "is_plume_source": 1},
    "AT2126": {"lat": 10.0758, "lon": 76.3005, "release_height_m": 45.0, "flue_flow_m3_s": 55.0, "chemical": "SO2", "is_plume_source": 1},
    "AT207": {"lat": 10.0781, "lon": 76.2982, "release_height_m": 38.0, "flue_flow_m3_s": 32.0, "chemical": "SO2", "is_plume_source": 1},
    "AT208": {"lat": 10.0782, "lon": 76.2985, "release_height_m": 38.0, "flue_flow_m3_s": 32.0, "chemical": "NOx", "is_plume_source": 1},
    "AT1002": {"lat": 10.0766, "lon": 76.2979, "release_height_m": 3.0, "flue_flow_m3_s": None, "chemical": "NH3", "is_plume_source": 1},
    "AT1001": {"lat": 10.0769, "lon": 76.2984, "release_height_m": 3.0, "flue_flow_m3_s": None, "chemical": "NH3", "is_plume_source": 1},
    "AT2608": {"lat": 10.0753, "lon": 76.2972, "release_height_m": 0.0, "flue_flow_m3_s": None, "chemical": "NONE", "is_plume_source": 0},
    "AT2605": {"lat": 10.0754, "lon": 76.2974, "release_height_m": 0.0, "flue_flow_m3_s": None, "chemical": "NONE", "is_plume_source": 0},
}

SEED_RECEPTORS = [
    ("Main Gate (Security)", "gate", 10.0748, 76.3016, "Primary entry/exit checkpoint (placeholder GPS)"),
    ("Central Control Room", "custom", 10.0769, 76.2994, "Operations & monitoring hub (placeholder GPS)"),
    ("Assembly Point A (East)", "muster", 10.0771, 76.3028, "Designated muster point — East side"),
    ("Assembly Point B (North)", "muster", 10.0802, 76.2991, "Designated muster point — North side"),
    ("Udyogamandal Residential Zone", "residential", 10.0792, 76.3055, "Nearby residential receptor (approx.)"),
    ("Eloor Road Corridor", "school", 10.0742, 76.2932, "Public corridor / receptor check (approx.)"),
]


@contextmanager
def _get_state_conn():
    db_path = Path(APP_STATE_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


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
                channel_key TEXT,
                lrv REAL DEFAULT 0.0,
                urv REAL DEFAULT 100.0,
                limit_low REAL,
                board INTEGER DEFAULT 1,
                pin TEXT,
                session_name TEXT,
                description TEXT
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

            CREATE TABLE IF NOT EXISTS receptors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'custom',
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                notes TEXT DEFAULT ''
            );
            """
        )

        # Idempotent schema migration for existing app_state.db
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(tags)").fetchall()}
        migrations = [
            ("lrv", "REAL DEFAULT 0.0"),
            ("urv", "REAL DEFAULT 100.0"),
            ("limit_low", "REAL"),
            ("board", "INTEGER DEFAULT 1"),
            ("pin", "TEXT"),
            ("session_name", "TEXT"),
            ("description", "TEXT"),
            ("lat", "REAL"),
            ("lon", "REAL"),
            ("release_height_m", "REAL DEFAULT 10.0"),
            ("flue_flow_m3_s", "REAL"),
            ("chemical", "TEXT"),
            ("is_plume_source", "INTEGER DEFAULT 0"),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE tags ADD COLUMN {col_name} {col_def}")

        tag_count = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
        if tag_count == 0:
            rows = []
            for index, tag in enumerate(ALL_TAG_NAMES):
                override = KNOWN_OVERRIDES.get(tag, {})
                hw = HARDWARE_DEFAULTS.get(tag, {})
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
                    1 if channel_key else 0, channel_key,
                    float(hw.get("lrv", 0.0)), float(hw.get("urv", round(limit_hh * 1.5, 1))),
                    None, int(hw.get("board", 1)), hw.get("pin"),
                    hw.get("session_name") or f"{plant} — {area}",
                    hw.get("description") or f"{param} ({area})",
                ))
            conn.executemany(
                """
                INSERT INTO tags (
                    tag, param, plant, area, unit, baseline_value, limit_high, limit_high_high,
                    register, online, quality, calibration, is_hardware_live, channel_key,
                    lrv, urv, limit_low, board, pin, session_name, description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

        # Backfill pin/lrv/urv on pre-existing Board 1 live rows if missing
        for hw_tag, hw in HARDWARE_DEFAULTS.items():
            conn.execute(
                """
                UPDATE tags
                SET board = COALESCE(board, ?),
                    pin = COALESCE(pin, ?),
                    lrv = CASE WHEN lrv IS NULL THEN ? ELSE lrv END,
                    urv = CASE WHEN urv IS NULL OR (urv = 100.0 AND ? != 100.0) THEN ? ELSE urv END,
                    session_name = COALESCE(session_name, ?),
                    description = COALESCE(description, ?)
                WHERE UPPER(tag) = ? AND pin IS NULL
                """,
                (hw["board"], hw["pin"], hw["lrv"], hw["urv"], hw["urv"], hw["session_name"], hw["description"], hw_tag),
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

        # Backfill approximate FACT Udyogamandal map metadata where missing
        for m_tag, m in TAG_MAP_DEFAULTS.items():
            conn.execute(
                """
                UPDATE tags
                SET lat = COALESCE(lat, ?),
                    lon = COALESCE(lon, ?),
                    release_height_m = CASE WHEN release_height_m IS NULL OR release_height_m = 10.0 THEN ? ELSE release_height_m END,
                    flue_flow_m3_s = COALESCE(flue_flow_m3_s, ?),
                    chemical = COALESCE(chemical, ?),
                    is_plume_source = CASE WHEN chemical IS NULL THEN ? ELSE is_plume_source END
                WHERE UPPER(tag) = ?
                """,
                (m["lat"], m["lon"], m["release_height_m"], m["flue_flow_m3_s"], m["chemical"], m["is_plume_source"], m_tag),
            )

        rec_count = conn.execute("SELECT COUNT(*) FROM receptors").fetchone()[0]
        if rec_count == 0:
            conn.executemany(
                "INSERT INTO receptors (name, kind, lat, lon, notes) VALUES (?, ?, ?, ?, ?)",
                SEED_RECEPTORS,
            )

        if not conn.execute("SELECT 1 FROM kv_store WHERE key='config'").fetchone():
            conn.execute("INSERT INTO kv_store (key, value) VALUES ('config', ?)", (json.dumps(DEFAULT_CONFIG),))
        if not conn.execute("SELECT 1 FROM kv_store WHERE key='profile'").fetchone():
            conn.execute("INSERT INTO kv_store (key, value) VALUES ('profile', ?)", (json.dumps(DEFAULT_PROFILE),))


def _extract_channels(raw_payload: Any, legacy_row: Any) -> dict[str, dict[str, Any]]:
    channels: dict[str, dict[str, Any]] = {}
    payload_obj: dict[str, Any] | None = None
    if isinstance(raw_payload, dict):
        payload_obj = raw_payload
    elif isinstance(raw_payload, str) and raw_payload.strip():
        try:
            parsed = json.loads(raw_payload)
            if isinstance(parsed, dict):
                payload_obj = parsed
        except Exception:
            payload_obj = None

    if payload_obj and isinstance(payload_obj.get("channels"), dict):
        for ch_name, entry in payload_obj["channels"].items():
            if not isinstance(entry, dict):
                continue
            channels[str(ch_name).upper()] = {
                "raw": entry.get("raw"),
                "ma": entry.get("ma"),
                "value": entry.get("value"),
                "fault": bool(entry.get("fault", False)),
                "pin": entry.get("pin"),
                "board": entry.get("board"),
            }

    # Fallback to legacy Board 1 columns for historical rows
    if not channels:
        for ch in LIVE_CHANNELS:
            raw_v = legacy_row[f"{ch}_raw"] if isinstance(legacy_row, sqlite3.Row) else legacy_row.get(f"{ch}_raw")
            ma_v = legacy_row[f"{ch}_ma"] if isinstance(legacy_row, sqlite3.Row) else legacy_row.get(f"{ch}_ma")
            val_v = legacy_row[f"{ch}_val"] if isinstance(legacy_row, sqlite3.Row) else legacy_row.get(f"{ch}_val")
            fault_v = legacy_row[f"{ch}_fault"] if isinstance(legacy_row, sqlite3.Row) else legacy_row.get(f"{ch}_fault")
            if raw_v is not None or ma_v is not None or val_v is not None:
                channels[ch.upper()] = {
                    "raw": raw_v,
                    "ma": ma_v,
                    "value": val_v,
                    "fault": bool(fault_v),
                }
    return channels


def _normalize_pg_row(row: dict[str, Any]) -> dict[str, Any]:
    ts = row["received_at_local"]
    ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
    return {
        "id": row["id"],
        "received_at": ts_iso,
        "device_ip": row.get("device_ip") or "192.168.1.50",
        "mqtt_topic": row.get("mqtt_topic") or "fact/uc/tcp/registers",
        "channels": _extract_channels(row.get("raw_payload"), row),
    }


def _normalize_sqlite_row(row: sqlite3.Row) -> dict[str, Any]:
    raw_payload = row["raw_payload"] if "raw_payload" in row.keys() else None
    return {
        "id": row["id"],
        "received_at": row["received_at"],
        "device_ip": row["device_ip"] or "192.168.1.50",
        "mqtt_topic": "fact/uc/tcp/registers",
        "channels": _extract_channels(raw_payload, row),
    }


def ensure_telemetry_indexes() -> bool:
    """Safely attempt to create idempotent time-range index on Supabase telemetry_readings."""
    if not SUPABASE_DB_URL:
        return False
    try:
        with psycopg.connect(SUPABASE_DB_URL, connect_timeout=4, autocommit=True) as pg:
            pg.execute(
                "CREATE INDEX IF NOT EXISTS idx_telemetry_received_utc "
                "ON public.telemetry_readings (received_at_utc DESC)"
            )
        return True
    except Exception:
        return False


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
                           hc901g_raw, hc901g_ma, hc901g_val, hc901g_fault,
                           raw_payload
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
            ch = channels.get(ch_key) or channels.get(t["tag"].upper())
            if not ch or ch.get("value") is None:
                continue
            val = float(ch["value"])
            fault = bool(ch.get("fault"))
            limit_low = t.get("limit_low")
            limit_h = float(t["limit_high"])
            limit_hh = float(t["limit_high_high"])

            if fault:
                level = "Critical"
                msg = f"{t['param']} loop signal fault"
                val_str = f"{ch.get('ma')} mA"
            elif val >= limit_hh:
                level = "Critical"
                msg = f"{t['param']} above high-high threshold"
                val_str = f"{val:g} {t['unit']}"
            elif val >= limit_h:
                level = "High"
                msg = f"{t['param']} above high threshold"
                val_str = f"{val:g} {t['unit']}"
            elif limit_low is not None and val < float(limit_low):
                level = "High"
                msg = f"{t['param']} below low threshold"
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


def sync_channels_from_mqtt(channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Upsert live channels from retained MQTT config sync payload and deactivate removed ones."""
    synced_ids: list[int] = []
    with _get_state_conn() as conn:
        for ch in channels:
            tag = str(ch.get("tag") or "").strip().upper()
            if not tag:
                continue
            board = int(ch.get("board") or 1)
            raw_pin = ch.get("pin")
            pin = str(raw_pin).strip().upper() if raw_pin else None

            existing = conn.execute("SELECT * FROM tags WHERE UPPER(tag) = ?", (tag,)).fetchone()
            if existing is None and pin:
                existing = conn.execute(
                    "SELECT * FROM tags WHERE board = ? AND UPPER(pin) = ? ORDER BY is_hardware_live DESC, id ASC LIMIT 1",
                    (board, pin),
                ).fetchone()

            param = str(ch.get("param") or (existing["param"] if existing else "Gas analyzer")).strip()
            plant = str(ch.get("plant") or (existing["plant"] if existing else "Ammonia Plant")).strip()
            area = str(ch.get("section") or ch.get("area") or (existing["area"] if existing else "Process Area")).strip()
            unit = str(ch.get("unit") or (existing["unit"] if existing else "mg/L")).strip()
            lrv = float(ch["lrv"]) if ch.get("lrv") is not None else float(existing["lrv"] if existing and existing["lrv"] is not None else 0.0)
            urv = float(ch["urv"]) if ch.get("urv") is not None else float(existing["urv"] if existing and existing["urv"] is not None else 100.0)
            low_raw = ch.get("low", ch.get("limit_low"))
            limit_low = float(low_raw) if low_raw is not None and low_raw != "" else None
            limit_h = float(ch["h"]) if ch.get("h") is not None else float(ch.get("limit_high") or (existing["limit_high"] if existing else 100.0))
            limit_hh = float(ch["hh"]) if ch.get("hh") is not None else float(ch.get("limit_high_high") or round(limit_h * 1.22, 1))
            reg_raw = ch.get("reg", ch.get("register"))
            if reg_raw is not None:
                register = int(reg_raw)
            elif existing:
                register = int(existing["register"])
            else:
                max_reg = conn.execute("SELECT COALESCE(MAX(register), 40001) FROM tags").fetchone()[0]
                register = int(max_reg) + 2
            session_name = str(ch.get("sessionName") or ch.get("session_name") or f"{plant} — {area}").strip()
            description = str(ch.get("desc") or ch.get("description") or f"{param} ({area})").strip()

            if existing is not None:
                old_tag = existing["tag"]
                conn.execute(
                    """
                    UPDATE tags
                    SET tag=?, param=?, plant=?, area=?, unit=?,
                        limit_high=?, limit_high_high=?, register=?,
                        online=1, quality='Good', is_hardware_live=1, channel_key=?,
                        lrv=?, urv=?, limit_low=?, board=?, pin=?, session_name=?, description=?
                    WHERE id=?
                    """,
                    (
                        tag, param, plant, area, unit,
                        limit_h, limit_hh, register, tag.lower(),
                        lrv, urv, limit_low, board, pin, session_name, description,
                        existing["id"],
                    ),
                )
                if tag != old_tag:
                    conn.execute("UPDATE alarms SET tag=? WHERE tag=?", (tag, old_tag))
                synced_ids.append(int(existing["id"]))
            else:
                cur = conn.execute(
                    """
                    INSERT INTO tags (
                        tag, param, plant, area, unit, baseline_value, limit_high, limit_high_high,
                        register, online, quality, calibration, is_hardware_live, channel_key,
                        lrv, urv, limit_low, board, pin, session_name, description
                    ) VALUES (?, ?, ?, ?, ?, 0.0, ?, ?, ?, 1, 'Good', 'Valid', 1, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tag, param, plant, area, unit, limit_h, limit_hh,
                        register, tag.lower(), lrv, urv, limit_low, board, pin, session_name, description,
                    ),
                )
                synced_ids.append(int(cur.lastrowid))

        if synced_ids:
            placeholders = ",".join("?" for _ in synced_ids)
            conn.execute(
                f"""
                UPDATE tags
                SET is_hardware_live=0, online=0, quality='No signal', channel_key=NULL
                WHERE is_hardware_live=1 AND id NOT IN ({placeholders})
                """,
                synced_ids,
            )
            conn.execute(
                """
                UPDATE alarms
                SET state='Cleared'
                WHERE state IN ('Active','Unacknowledged')
                  AND tag IN (SELECT tag FROM tags WHERE is_hardware_live=0)
                """
            )
        rows = conn.execute("SELECT * FROM tags WHERE is_hardware_live=1 ORDER BY board ASC, pin ASC, id ASC").fetchall()
    return [dict(r) for r in rows]


def build_config_channels_payload(source: str = "cieas") -> dict[str, Any]:
    """Build retained fact/uc/config/channels payload from active live tags."""
    with _get_state_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tags WHERE is_hardware_live=1 ORDER BY COALESCE(board, 1) ASC, COALESCE(pin, '') ASC, id ASC"
        ).fetchall()

    channels = []
    for r in rows:
        channels.append({
            "tag": r["tag"],
            "param": r["param"],
            "desc": r["description"] or f"{r['param']} ({r['area']})",
            "plant": r["plant"],
            "session": 1,
            "sessionName": r["session_name"] or f"{r['plant']} — {r['area']}",
            "section": r["area"],
            "board": int(r["board"]) if r["board"] is not None else 1,
            "pin": r["pin"] or "A0",
            "reg": int(r["register"]),
            "unit": r["unit"],
            "lrv": float(r["lrv"]) if r["lrv"] is not None else 0.0,
            "urv": float(r["urv"]) if r["urv"] is not None else 100.0,
            "low": float(r["limit_low"]) if r["limit_low"] is not None else None,
            "h": float(r["limit_high"]),
            "hh": float(r["limit_high_high"]),
        })
    return {
        "source": source,
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "channels": channels,
    }


def create_tag(payload: dict[str, Any]) -> dict[str, Any]:
    with _get_state_conn() as conn:
        max_reg = conn.execute("SELECT COALESCE(MAX(register), 40001) FROM tags").fetchone()[0]
        register = int(payload.get("register") or (max_reg + 2))
        limit_h = float(payload["limit_high"])
        limit_hh = float(payload.get("limit_high_high") or round(limit_h * 1.22, 1))
        limit_low = float(payload["limit_low"]) if payload.get("limit_low") is not None else None
        lrv = float(payload.get("lrv") if payload.get("lrv") is not None else 0.0)
        urv = float(payload.get("urv") if payload.get("urv") is not None else round(limit_hh * 1.5, 1))
        board = int(payload.get("board") or 1)
        pin = (str(payload["pin"]).strip().upper() if payload.get("pin") else None)
        is_live = 1 if payload.get("is_hardware_live") else 0
        channel_key = (payload.get("channel_key") or "").strip().lower() or None
        if is_live and not channel_key:
            channel_key = payload["tag"].strip().lower()
        online = 1 if is_live else 0
        quality = "Good" if online else "No signal"
        plant = payload["plant"].strip()
        area = payload["area"].strip()
        param = payload["param"].strip()
        session_name = (payload.get("session_name") or f"{plant} — {area}").strip()
        description = (payload.get("description") or f"{param} ({area})").strip()
        cur = conn.execute(
            """
            INSERT INTO tags (
                tag, param, plant, area, unit, baseline_value, limit_high, limit_high_high,
                register, online, quality, calibration, is_hardware_live, channel_key,
                lrv, urv, limit_low, board, pin, session_name, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["tag"].strip().upper(),
                param,
                plant,
                area,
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
                lrv,
                urv,
                limit_low,
                board,
                pin,
                session_name,
                description,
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
        if "limit_low" in payload:
            limit_low = float(payload["limit_low"]) if payload["limit_low"] is not None else None
        else:
            limit_low = existing["limit_low"]
        lrv = float(payload.get("lrv", existing["lrv"] if existing["lrv"] is not None else 0.0))
        urv = float(payload.get("urv", existing["urv"] if existing["urv"] is not None else 100.0))
        board = int(payload.get("board", existing["board"] if existing["board"] is not None else 1))
        raw_pin = payload.get("pin", existing["pin"])
        pin = str(raw_pin).strip().upper() if raw_pin else None
        is_live = 1 if payload.get("is_hardware_live", existing["is_hardware_live"]) else 0
        raw_ch = payload.get("channel_key", existing["channel_key"])
        channel_key = str(raw_ch).strip().lower() if raw_ch else None
        if is_live and not channel_key:
            channel_key = new_tag.lower()
        if not is_live:
            channel_key = None
        online = 1 if is_live else 0
        quality = "Good" if online else "No signal"

        param = str(payload.get("param", existing["param"])).strip()
        plant = str(payload.get("plant", existing["plant"])).strip()
        area = str(payload.get("area", existing["area"])).strip()
        session_name = str(payload.get("session_name") or existing["session_name"] or f"{plant} — {area}").strip()
        description = str(payload.get("description") or existing["description"] or f"{param} ({area})").strip()

        conn.execute(
            """
            UPDATE tags
            SET tag=?, param=?, plant=?, area=?, unit=?, baseline_value=?,
                limit_high=?, limit_high_high=?, register=?, online=?, quality=?,
                calibration=?, is_hardware_live=?, channel_key=?,
                lrv=?, urv=?, limit_low=?, board=?, pin=?, session_name=?, description=?
            WHERE id=?
            """,
            (
                new_tag,
                param,
                plant,
                area,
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
                lrv,
                urv,
                limit_low,
                board,
                pin,
                session_name,
                description,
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

        # Optional geospatial / dispersion metadata updates
        geo_updates = {}
        for col in ("lat", "lon", "release_height_m", "flue_flow_m3_s"):
            if col in payload:
                geo_updates[col] = float(payload[col]) if payload[col] is not None and payload[col] != "" else None
        if "chemical" in payload:
            geo_updates["chemical"] = str(payload["chemical"]).strip() if payload["chemical"] else None
        if "is_plume_source" in payload:
            geo_updates["is_plume_source"] = 1 if payload["is_plume_source"] else 0
        if geo_updates:
            set_sql = ", ".join(f"{k}=?" for k in geo_updates)
            conn.execute(f"UPDATE tags SET {set_sql} WHERE id=?", (*geo_updates.values(), tag_id))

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


def get_tag_by_id(tag_id: int) -> dict[str, Any] | None:
    with _get_state_conn() as conn:
        row = conn.execute("SELECT * FROM tags WHERE id=?", (tag_id,)).fetchone()
    return dict(row) if row else None


def get_alarm_by_id(alarm_id: int) -> dict[str, Any] | None:
    with _get_state_conn() as conn:
        row = conn.execute("SELECT * FROM alarms WHERE id=?", (alarm_id,)).fetchone()
    return dict(row) if row else None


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


def acknowledge_alarm_ids(alarm_ids: list[int]) -> int:
    if not alarm_ids:
        return 0
    placeholders = ",".join("?" for _ in alarm_ids)
    with _get_state_conn() as conn:
        cur = conn.execute(
            f"UPDATE alarms SET acknowledged=1, state='Acknowledged' WHERE id IN ({placeholders}) AND state IN ('Active', 'Unacknowledged')",
            alarm_ids,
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


def get_receptors() -> list[dict[str, Any]]:
    with _get_state_conn() as conn:
        rows = conn.execute("SELECT * FROM receptors ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def create_receptor(payload: dict[str, Any]) -> dict[str, Any]:
    with _get_state_conn() as conn:
        cur = conn.execute(
            "INSERT INTO receptors (name, kind, lat, lon, notes) VALUES (?, ?, ?, ?, ?)",
            (
                str(payload["name"]).strip(),
                str(payload.get("kind") or "custom").strip().lower(),
                float(payload["lat"]),
                float(payload["lon"]),
                str(payload.get("notes") or "").strip(),
            ),
        )
        row = conn.execute("SELECT * FROM receptors WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def delete_receptor(receptor_id: int) -> bool:
    with _get_state_conn() as conn:
        cur = conn.execute("DELETE FROM receptors WHERE id=?", (receptor_id,))
    return cur.rowcount > 0
