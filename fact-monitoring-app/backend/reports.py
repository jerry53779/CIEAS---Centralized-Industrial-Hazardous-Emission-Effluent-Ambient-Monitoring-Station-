"""Deterministic Daily / Weekly / Monthly Formal Report Engine for FACT-UC / CIEAS.

Computes exact SQL/Python aggregations (no LLM or predictive hallucination) and renders
matching In-Browser Preview JSON, Microsoft Word (.docx), and PDF (.pdf) documents.
"""

from __future__ import annotations

import calendar
import io
import json
import math
import re
import sqlite3
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates  # noqa: F401
import psycopg
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from psycopg.rows import dict_row
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.config import (
    APP_DIR,
    APPEND_INTERVAL_SECONDS,
    SQLITE_TELEMETRY_PATH,
    SUPABASE_DB_URL,
)
from backend.db import (
    DEFAULT_CONFIG,
    DEFAULT_PROFILE,
    LIVE_CHANNELS,
    ensure_telemetry_indexes,
    get_all_tags,
    get_alarms,
    get_kv,
)

ReportPeriod = Literal["daily", "weekly", "monthly"]

IST = timezone(timedelta(hours=5, minutes=30))
LOGO_PATH = APP_DIR / "public" / "fact-logo.jpg"
REPORTS_ARCHIVE_DIR = APP_DIR / "reports"

SHIFT_META: dict[str, dict[str, str]] = {
    "A": {"code": "A", "label": "Shift A", "window": "06:00–14:00", "hours_desc": "06:00 to 14:00 IST"},
    "B": {"code": "B", "label": "Shift B", "window": "14:00–22:00", "hours_desc": "14:00 to 22:00 IST"},
    "C": {"code": "C", "label": "Shift C", "window": "22:00–06:00", "hours_desc": "00:00–06:00 & 22:00–24:00 IST"},
}

_INDEX_ENSURED = False


def _ensure_index_once() -> None:
    global _INDEX_ENSURED
    if not _INDEX_ENSURED:
        _INDEX_ENSURED = True
        ensure_telemetry_indexes()


def _safe_round(val: float | None, digits: int = 2) -> float | None:
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    return round(float(val), digits)


def _format_ts_ist(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        dt = val.astimezone(IST) if val.tzinfo else val.replace(tzinfo=IST)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    text = str(val).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        dt = dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return text[:19].replace("T", " ")


def _parse_local_dt(text: str | None) -> datetime | None:
    if not text:
        return None
    s = str(text).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(IST).replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        try:
            return datetime.strptime(s[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
        except Exception:
            return None


def _shift_for_hour(hour: int) -> str:
    if 6 <= hour < 14:
        return "A"
    if 14 <= hour < 22:
        return "B"
    return "C"


def _in_shift(hour: int, shift: str) -> bool:
    if shift == "All":
        return True
    return _shift_for_hour(hour) == shift


def _normalize_shift(shift: str | None) -> str:
    s = (shift or "All").strip().upper()
    if s in ("A", "SHIFT A"):
        return "A"
    if s in ("B", "SHIFT B"):
        return "B"
    if s in ("C", "SHIFT C"):
        return "C"
    return "All"


def _parse_target_date(period: str, target_date: str | None) -> date:
    raw = (target_date or "").strip()
    if not raw:
        return datetime.now(IST).date()
    if period == "monthly" and re.fullmatch(r"\d{4}-\d{2}", raw):
        y, m = raw.split("-")
        return date(int(y), int(m), 1)
    try:
        return date.fromisoformat(raw[:10])
    except Exception as exc:
        raise ValueError(f"Invalid target_date '{target_date}'. Expected YYYY-MM-DD or YYYY-MM.") from exc


def _compute_window(
    period: ReportPeriod,
    target_date: str,
    shift: str,
    scan_interval: float,
) -> dict[str, Any]:
    d = _parse_target_date(period, target_date)
    norm_shift = _normalize_shift(shift) if period == "daily" else "All"
    cadence = max(float(scan_interval or APPEND_INTERVAL_SECONDS or 5.0), 1.0)

    if period == "daily":
        start_local = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=IST)
        end_local = start_local + timedelta(days=1)
        active_hours = 8.0 if norm_shift in ("A", "B", "C") else 24.0
        period_label = d.strftime("%d %b %Y")
        shift_suffix = f" ({SHIFT_META[norm_shift]['label']} · {SHIFT_META[norm_shift]['window']})" if norm_shift != "All" else " (Full Day · Shifts A/B/C)"
        period_display = f"{period_label}{shift_suffix}"
        doc_ref = f"FACT-UC/RPT/DAILY/{d.isoformat()}" + (f"/S{norm_shift}" if norm_shift != "All" else "")
        date_key = d.isoformat()
        file_stem = f"FACT_UC_Daily_Report_{d.isoformat()}" + (f"_Shift_{norm_shift}" if norm_shift != "All" else "")
    elif period == "weekly":
        end_day = d
        start_day = d - timedelta(days=6)
        start_local = datetime(start_day.year, start_day.month, start_day.day, 0, 0, 0, tzinfo=IST)
        end_local = datetime(end_day.year, end_day.month, end_day.day, 0, 0, 0, tzinfo=IST) + timedelta(days=1)
        active_hours = 7.0 * 24.0
        period_display = f"{start_day.strftime('%d %b %Y')} – {end_day.strftime('%d %b %Y')} (7-Day Window)"
        doc_ref = f"FACT-UC/RPT/WEEKLY/{end_day.isoformat()}"
        date_key = end_day.isoformat()
        file_stem = f"FACT_UC_Weekly_Report_{end_day.isoformat()}"
    else:
        last_dom = calendar.monthrange(d.year, d.month)[1]
        start_local = datetime(d.year, d.month, 1, 0, 0, 0, tzinfo=IST)
        end_local = start_local + timedelta(days=last_dom)
        active_hours = float(last_dom) * 24.0
        period_display = f"{d.strftime('%B %Y')} ({last_dom} Days)"
        doc_ref = f"FACT-UC/RPT/MONTHLY/{d.strftime('%Y-%m')}"
        date_key = d.strftime("%Y-%m")
        file_stem = f"FACT_UC_Monthly_Report_{d.strftime('%Y-%m')}"

    expected_samples = int(round((active_hours * 3600.0) / cadence))
    return {
        "period": period,
        "dateKey": date_key,
        "shift": norm_shift,
        "startLocal": start_local,
        "endLocal": end_local,
        "startUtc": start_local.astimezone(timezone.utc),
        "endUtc": end_local.astimezone(timezone.utc),
        "activeHours": active_hours,
        "expectedSamples": max(expected_samples, 1),
        "cadenceSeconds": cadence,
        "periodDisplay": period_display,
        "docRef": doc_ref,
        "fileStem": file_stem,
        "allDays": [
            (start_local + timedelta(days=i)).date()
            for i in range((end_local - start_local).days)
        ],
    }


def _compliance_status(
    sample_count: int,
    pct_within: float | None,
    high_breaches: int,
    hh_breaches: int,
    low_breaches: int,
    fault_count: int,
) -> str:
    if sample_count == 0:
        return "No Data"
    total_breaches = high_breaches + hh_breaches + low_breaches
    if total_breaches == 0 and fault_count == 0:
        return "Compliant"
    if (pct_within is not None and pct_within >= 95.0) and hh_breaches == 0 and fault_count == 0:
        return "Transient Excursion"
    return "Non-Compliant"


def _sensor_meta_dict(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": t["id"],
        "tag": t["tag"],
        "param": t["param"],
        "plant": t["plant"],
        "area": t["area"],
        "unit": t["unit"],
        "board": int(t["board"]) if t.get("board") is not None else 1,
        "pin": t.get("pin") or "",
        "register": int(t["register"]),
        "lrv": _safe_round(float(t["lrv"]) if t.get("lrv") is not None else 0.0, 2),
        "urv": _safe_round(float(t["urv"]) if t.get("urv") is not None else 100.0, 2),
        "limitLow": _safe_round(float(t["limit_low"]), 2) if t.get("limit_low") is not None else None,
        "limitHigh": _safe_round(float(t["limit_high"]), 2),
        "limitHighHigh": _safe_round(float(t["limit_high_high"]), 2),
        "calibration": t.get("calibration") or "Valid",
        "isHardwareLive": bool(t.get("is_hardware_live")),
        "channelKey": (t.get("channel_key") or t["tag"]).upper(),
    }


def _empty_sensor_report(t: dict[str, Any], expected_samples: int) -> dict[str, Any]:
    meta = _sensor_meta_dict(t)
    return {
        **meta,
        "sampleCount": 0,
        "expectedSamples": expected_samples,
        "min": None,
        "minAt": None,
        "max": None,
        "maxAt": None,
        "avg": None,
        "stddev": None,
        "latestValue": None,
        "latestMa": None,
        "latestAt": None,
        "faultCount": 0,
        "dataAvailabilityPct": 0.0,
        "highBreachCount": 0,
        "highHighBreachCount": 0,
        "lowBreachCount": 0,
        "totalBreachCount": 0,
        "pctWithinLimits": None,
        "status": "No Data",
        "buckets": [],
        "shifts": [],
    }


def _pg_channel_exprs(tag: dict[str, Any]) -> tuple[str, str, str, list[Any]]:
    """Build safe PostgreSQL expressions extracting (value, ma, fault) from raw_payload->'channels' or legacy columns."""
    tag_upper = str(tag["tag"]).upper()
    ch_key_upper = str(tag.get("channel_key") or tag_upper).upper()
    ch_key_lower = ch_key_upper.lower()

    legacy_val = f"{ch_key_lower}_val" if ch_key_lower in LIVE_CHANNELS else "NULL::double precision"
    legacy_ma = f"{ch_key_lower}_ma" if ch_key_lower in LIVE_CHANNELS else "NULL::double precision"
    legacy_fault = f"COALESCE({ch_key_lower}_fault, FALSE)" if ch_key_lower in LIVE_CHANNELS else "FALSE"

    val_sql = f"""
        COALESCE(
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'value') = 'number'
                 THEN (raw_payload->'channels'->%s->>'value')::double precision END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'value') = 'number'
                 THEN (raw_payload->'channels'->%s->>'value')::double precision END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'value') = 'number'
                 THEN (raw_payload->'channels'->%s->>'value')::double precision END,
            {legacy_val}
        )
    """
    ma_sql = f"""
        COALESCE(
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'ma') = 'number'
                 THEN (raw_payload->'channels'->%s->>'ma')::double precision END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'ma') = 'number'
                 THEN (raw_payload->'channels'->%s->>'ma')::double precision END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'ma') = 'number'
                 THEN (raw_payload->'channels'->%s->>'ma')::double precision END,
            {legacy_ma}
        )
    """
    fault_sql = f"""
        COALESCE(
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'fault') = 'boolean'
                 THEN (raw_payload->'channels'->%s->>'fault')::boolean END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'fault') = 'boolean'
                 THEN (raw_payload->'channels'->%s->>'fault')::boolean END,
            CASE WHEN jsonb_typeof(raw_payload->'channels'->%s->'fault') = 'boolean'
                 THEN (raw_payload->'channels'->%s->>'fault')::boolean END,
            {legacy_fault}
        )
    """
    keys = [tag_upper, tag_upper, ch_key_upper, ch_key_upper, ch_key_lower, ch_key_lower]
    return val_sql, ma_sql, fault_sql, keys


def _aggregate_postgres(
    live_tags: list[dict[str, Any]],
    window: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Perform exact server-side aggregation inside Supabase PostgreSQL."""
    if not SUPABASE_DB_URL:
        raise RuntimeError("SUPABASE_DB_URL not configured")

    _ensure_index_once()
    start_utc = window["startUtc"]
    end_utc = window["endUtc"]
    period = window["period"]
    shift = window["shift"]
    expected = window["expectedSamples"]
    shift_expected = max(int(round((8.0 * 3600.0) / window["cadenceSeconds"])), 1)

    shift_filter_sql = ""
    if period == "daily" and shift == "A":
        shift_filter_sql = " AND EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) >= 6 AND EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) < 14"
    elif period == "daily" and shift == "B":
        shift_filter_sql = " AND EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) >= 14 AND EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) < 22"
    elif period == "daily" and shift == "C":
        shift_filter_sql = " AND (EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) < 6 OR EXTRACT(HOUR FROM (received_at_local AT TIME ZONE 'Asia/Kolkata')) >= 22)"

    where_base = f"received_at_utc >= %s AND received_at_utc < %s{shift_filter_sql}"

    with psycopg.connect(SUPABASE_DB_URL, connect_timeout=5, row_factory=dict_row) as pg:
        meta_row = pg.execute(
            f"""
            SELECT COUNT(*) AS total_rows,
                   MIN(received_at_local) AS first_ts,
                   MAX(received_at_local) AS last_ts
            FROM public.telemetry_readings
            WHERE {where_base}
            """,
            (start_utc, end_utc),
        ).fetchone()

        total_window_rows = int(meta_row["total_rows"] or 0) if meta_row else 0
        window_meta = {
            "totalWindowRows": total_window_rows,
            "firstTimestamp": _format_ts_ist(meta_row["first_ts"]) if meta_row else None,
            "lastTimestamp": _format_ts_ist(meta_row["last_ts"]) if meta_row else None,
        }

        sensor_reports: list[dict[str, Any]] = []
        for t in live_tags:
            rep = _empty_sensor_report(t, expected)
            limit_h = float(t["limit_high"])
            limit_hh = float(t["limit_high_high"])
            limit_low = float(t["limit_low"]) if t.get("limit_low") is not None else None
            val_sql, ma_sql, fault_sql, keys = _pg_channel_exprs(t)

            low_cond = "val < %s" if limit_low is not None else "FALSE"
            in_limit_low = "AND val >= %s" if limit_low is not None else ""
            low_params: list[Any] = [limit_low] if limit_low is not None else []

            cte = f"""
                WITH ch AS (
                    SELECT
                        received_at_local AT TIME ZONE 'Asia/Kolkata' AS ts_local,
                        received_at_utc,
                        ({val_sql}) AS val,
                        ({ma_sql}) AS ma,
                        ({fault_sql}) AS fault
                    FROM public.telemetry_readings
                    WHERE {where_base}
                )
            """
            cte_params: tuple[Any, ...] = (*keys, *keys, *keys, start_utc, end_utc)

            stats_row = pg.execute(
                f"""
                {cte}
                SELECT
                    COUNT(*) FILTER (WHERE val IS NOT NULL) AS sample_count,
                    MIN(val) AS min_val,
                    MAX(val) AS max_val,
                    AVG(val) AS avg_val,
                    STDDEV_SAMP(val) AS std_val,
                    COUNT(*) FILTER (WHERE val IS NOT NULL AND fault) AS fault_count,
                    COUNT(*) FILTER (WHERE val IS NOT NULL AND val >= %s AND val < %s) AS high_breaches,
                    COUNT(*) FILTER (WHERE val IS NOT NULL AND val >= %s) AS hh_breaches,
                    COUNT(*) FILTER (WHERE val IS NOT NULL AND {low_cond}) AS low_breaches,
                    COUNT(*) FILTER (WHERE val IS NOT NULL AND NOT fault AND val < %s {in_limit_low}) AS in_limit_count
                FROM ch
                """,
                (*cte_params, limit_h, limit_hh, limit_hh, *low_params, limit_h, *low_params),
            ).fetchone()

            sc = int(stats_row["sample_count"] or 0) if stats_row else 0
            if sc > 0 and stats_row:
                min_row = pg.execute(
                    f"{cte} SELECT ts_local FROM ch WHERE val IS NOT NULL ORDER BY val ASC, received_at_utc ASC LIMIT 1",
                    cte_params,
                ).fetchone()
                max_row = pg.execute(
                    f"{cte} SELECT ts_local FROM ch WHERE val IS NOT NULL ORDER BY val DESC, received_at_utc ASC LIMIT 1",
                    cte_params,
                ).fetchone()
                latest_row = pg.execute(
                    f"{cte} SELECT ts_local, val, ma FROM ch WHERE val IS NOT NULL ORDER BY received_at_utc DESC LIMIT 1",
                    cte_params,
                ).fetchone()

                high_b = int(stats_row["high_breaches"] or 0)
                hh_b = int(stats_row["hh_breaches"] or 0)
                low_b = int(stats_row["low_breaches"] or 0)
                faults = int(stats_row["fault_count"] or 0)
                in_lim = int(stats_row["in_limit_count"] or 0)
                pct_within = round((in_lim / sc) * 100.0, 2)
                avail_pct = round(min(100.0, (sc / max(expected, 1)) * 100.0), 1)

                rep.update({
                    "sampleCount": sc,
                    "min": _safe_round(stats_row["min_val"], 2),
                    "minAt": _format_ts_ist(min_row["ts_local"]) if min_row else None,
                    "max": _safe_round(stats_row["max_val"], 2),
                    "maxAt": _format_ts_ist(max_row["ts_local"]) if max_row else None,
                    "avg": _safe_round(stats_row["avg_val"], 2),
                    "stddev": _safe_round(stats_row["std_val"] if stats_row["std_val"] is not None else 0.0, 2),
                    "latestValue": _safe_round(latest_row["val"], 2) if latest_row else None,
                    "latestMa": _safe_round(latest_row["ma"], 2) if latest_row else None,
                    "latestAt": _format_ts_ist(latest_row["ts_local"]) if latest_row else None,
                    "faultCount": faults,
                    "dataAvailabilityPct": avail_pct,
                    "highBreachCount": high_b,
                    "highHighBreachCount": hh_b,
                    "lowBreachCount": low_b,
                    "totalBreachCount": high_b + hh_b + low_b,
                    "pctWithinLimits": pct_within,
                    "status": _compliance_status(sc, pct_within, high_b, hh_b, low_b, faults),
                })

                # Time-bucketed series
                if period == "daily":
                    bucket_rows = pg.execute(
                        f"""
                        {cte}
                        SELECT
                            to_char(
                                date_trunc('hour', ts_local) + (FLOOR(EXTRACT(MINUTE FROM ts_local) / 15) * INTERVAL '15 minutes'),
                                'HH24:MI'
                            ) AS bucket_label,
                            date_trunc('hour', ts_local) + (FLOOR(EXTRACT(MINUTE FROM ts_local) / 15) * INTERVAL '15 minutes') AS bucket_ts,
                            COUNT(*) AS cnt,
                            MIN(val) AS min_val,
                            AVG(val) AS avg_val,
                            MAX(val) AS max_val,
                            COUNT(*) FILTER (WHERE fault OR val >= %s OR {low_cond}) AS breaches
                        FROM ch
                        WHERE val IS NOT NULL
                        GROUP BY bucket_label, bucket_ts
                        ORDER BY bucket_ts ASC
                        """,
                        (*cte_params, limit_h, *low_params),
                    ).fetchall()
                    rep["buckets"] = [
                        {
                            "label": br["bucket_label"],
                            "key": _format_ts_ist(br["bucket_ts"]),
                            "sampleCount": int(br["cnt"]),
                            "min": _safe_round(br["min_val"], 2),
                            "avg": _safe_round(br["avg_val"], 2),
                            "max": _safe_round(br["max_val"], 2),
                            "breaches": int(br["breaches"] or 0),
                        }
                        for br in bucket_rows
                    ]

                    shift_rows = pg.execute(
                        f"""
                        {cte}
                        SELECT
                            CASE
                                WHEN EXTRACT(HOUR FROM ts_local) >= 6 AND EXTRACT(HOUR FROM ts_local) < 14 THEN 'A'
                                WHEN EXTRACT(HOUR FROM ts_local) >= 14 AND EXTRACT(HOUR FROM ts_local) < 22 THEN 'B'
                                ELSE 'C'
                            END AS shift_code,
                            COUNT(*) AS cnt,
                            MIN(val) AS min_val,
                            AVG(val) AS avg_val,
                            MAX(val) AS max_val,
                            COUNT(*) FILTER (WHERE val >= %s OR {low_cond}) AS breaches,
                            COUNT(*) FILTER (WHERE fault) AS faults,
                            COUNT(*) FILTER (WHERE NOT fault AND val < %s {in_limit_low}) AS in_limit
                        FROM ch
                        WHERE val IS NOT NULL
                        GROUP BY shift_code
                        """,
                        (*cte_params, limit_h, *low_params, limit_h, *low_params),
                    ).fetchall()
                    by_shift = {sr["shift_code"]: sr for sr in shift_rows}
                    shifts_out = []
                    target_shifts = [shift] if shift in ("A", "B", "C") else ["A", "B", "C"]
                    for sc_code in target_shifts:
                        sr = by_shift.get(sc_code)
                        cnt = int(sr["cnt"]) if sr else 0
                        br_cnt = int(sr["breaches"]) if sr else 0
                        flt_cnt = int(sr["faults"]) if sr else 0
                        in_cnt = int(sr["in_limit"]) if sr else 0
                        shifts_out.append({
                            "shift": sc_code,
                            "label": SHIFT_META[sc_code]["label"],
                            "window": SHIFT_META[sc_code]["window"],
                            "sampleCount": cnt,
                            "expectedSamples": shift_expected,
                            "availabilityPct": round(min(100.0, (cnt / shift_expected) * 100.0), 1),
                            "min": _safe_round(sr["min_val"], 2) if sr else None,
                            "avg": _safe_round(sr["avg_val"], 2) if sr else None,
                            "max": _safe_round(sr["max_val"], 2) if sr else None,
                            "breaches": br_cnt,
                            "faults": flt_cnt,
                            "pctWithinLimits": round((in_cnt / cnt) * 100.0, 2) if cnt > 0 else None,
                        })
                    rep["shifts"] = shifts_out
                else:
                    bucket_rows = pg.execute(
                        f"""
                        {cte}
                        SELECT
                            to_char(ts_local, 'YYYY-MM-DD') AS day_key,
                            COUNT(*) AS cnt,
                            MIN(val) AS min_val,
                            AVG(val) AS avg_val,
                            MAX(val) AS max_val,
                            COUNT(*) FILTER (WHERE fault OR val >= %s OR {low_cond}) AS breaches,
                            COUNT(*) FILTER (WHERE fault) AS faults,
                            COUNT(*) FILTER (WHERE NOT fault AND val < %s {in_limit_low}) AS in_limit
                        FROM ch
                        WHERE val IS NOT NULL
                        GROUP BY day_key
                        ORDER BY day_key ASC
                        """,
                        (*cte_params, limit_h, *low_params, limit_h, *low_params),
                    ).fetchall()
                    by_day = {br["day_key"]: br for br in bucket_rows}
                    rep["buckets"] = _fill_day_buckets(window["allDays"], by_day, period)

            sensor_reports.append(rep)

    return sensor_reports, window_meta, "supabase"


def _fill_day_buckets(
    all_days: list[date],
    by_day: dict[str, dict[str, Any]],
    period: ReportPeriod,
) -> list[dict[str, Any]]:
    out = []
    for dy in all_days:
        dk = dy.isoformat()
        br = by_day.get(dk)
        label = dy.strftime("%a %d") if period == "weekly" else dy.strftime("%d %b")
        if br:
            cnt = int(br["cnt"])
            in_lim = int(br.get("in_limit") or 0)
            out.append({
                "label": label,
                "key": dk,
                "weekday": dy.strftime("%a"),
                "sampleCount": cnt,
                "min": _safe_round(br["min_val"], 2),
                "avg": _safe_round(br["avg_val"], 2),
                "max": _safe_round(br["max_val"], 2),
                "breaches": int(br.get("breaches") or 0),
                "faults": int(br.get("faults") or 0),
                "pctWithinLimits": round((in_lim / cnt) * 100.0, 2) if cnt > 0 else None,
            })
        else:
            out.append({
                "label": label,
                "key": dk,
                "weekday": dy.strftime("%a"),
                "sampleCount": 0,
                "min": None,
                "avg": None,
                "max": None,
                "breaches": 0,
                "faults": 0,
                "pctWithinLimits": None,
            })
    return out


def _aggregate_sqlite(
    live_tags: list[dict[str, Any]],
    window: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Fallback deterministic aggregation from local SQLite fact_telemetry.db."""
    sqlite_path = Path(SQLITE_TELEMETRY_PATH)
    expected = window["expectedSamples"]
    period = window["period"]
    shift = window["shift"]
    shift_expected = max(int(round((8.0 * 3600.0) / window["cadenceSeconds"])), 1)
    start_naive = window["startLocal"].replace(tzinfo=None)
    end_naive = window["endLocal"].replace(tzinfo=None)

    if not sqlite_path.exists():
        return [_empty_sensor_report(t, expected) for t in live_tags], {
            "totalWindowRows": 0,
            "firstTimestamp": None,
            "lastTimestamp": None,
        }, "none"

    with sqlite3.connect(str(sqlite_path)) as conn:
        conn.row_factory = sqlite3.Row
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(readings)").fetchall()}
        has_raw_payload = "raw_payload" in cols

        # Filter generously by date string prefix to handle both ' ' and 'T' separators cleanly
        s_str = start_naive.strftime("%Y-%m-%d")
        e_str = (end_naive + timedelta(days=1)).strftime("%Y-%m-%d")
        rows = conn.execute(
            "SELECT * FROM readings WHERE substr(received_at, 1, 10) >= ? AND substr(received_at, 1, 10) <= ? ORDER BY id ASC",
            (s_str, e_str),
        ).fetchall()

    # Exact timestamp & shift filtering
    filtered_rows: list[tuple[datetime, sqlite3.Row, dict[str, Any] | None]] = []
    for r in rows:
        dt = _parse_local_dt(r["received_at"])
        if dt is None or dt < start_naive or dt >= end_naive:
            continue
        if period == "daily" and not _in_shift(dt.hour, shift):
            continue
        payload_ch = None
        if has_raw_payload and r["raw_payload"]:
            try:
                parsed = json.loads(r["raw_payload"])
                if isinstance(parsed, dict) and isinstance(parsed.get("channels"), dict):
                    payload_ch = {str(k).upper(): v for k, v in parsed["channels"].items() if isinstance(v, dict)}
            except Exception:
                payload_ch = None
        filtered_rows.append((dt, r, payload_ch))

    window_meta = {
        "totalWindowRows": len(filtered_rows),
        "firstTimestamp": filtered_rows[0][0].strftime("%Y-%m-%d %H:%M:%S") if filtered_rows else None,
        "lastTimestamp": filtered_rows[-1][0].strftime("%Y-%m-%d %H:%M:%S") if filtered_rows else None,
    }

    sensor_reports: list[dict[str, Any]] = []
    for t in live_tags:
        rep = _empty_sensor_report(t, expected)
        tag_upper = str(t["tag"]).upper()
        ch_upper = str(t.get("channel_key") or tag_upper).upper()
        ch_lower = ch_upper.lower()
        has_legacy = ch_lower in LIVE_CHANNELS and f"{ch_lower}_val" in cols

        limit_h = float(t["limit_high"])
        limit_hh = float(t["limit_high_high"])
        limit_low = float(t["limit_low"]) if t.get("limit_low") is not None else None

        values: list[float] = []
        min_val: float | None = None
        min_at: str | None = None
        max_val: float | None = None
        max_at: str | None = None
        latest_val: float | None = None
        latest_ma: float | None = None
        latest_at: str | None = None
        fault_count = 0
        high_b = 0
        hh_b = 0
        low_b = 0
        in_limit = 0

        bucket_map: dict[str, dict[str, Any]] = {}
        shift_map: dict[str, dict[str, Any]] = {}

        for dt, r, payload_ch in filtered_rows:
            val: float | None = None
            ma: float | None = None
            fault = False
            if payload_ch is not None:
                entry = payload_ch.get(tag_upper) or payload_ch.get(ch_upper)
                if entry is not None:
                    raw_v = entry.get("value")
                    if raw_v is not None:
                        val = float(raw_v)
                    if entry.get("ma") is not None:
                        ma = float(entry.get("ma"))
                    fault = bool(entry.get("fault", False))
            if val is None and has_legacy:
                rv = r[f"{ch_lower}_val"]
                if rv is not None:
                    val = float(rv)
                rm = r[f"{ch_lower}_ma"] if f"{ch_lower}_ma" in cols else None
                if rm is not None:
                    ma = float(rm)
                rf = r[f"{ch_lower}_fault"] if f"{ch_lower}_fault" in cols else 0
                fault = bool(rf)

            if val is None:
                continue

            ts_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            values.append(val)
            if min_val is None or val < min_val:
                min_val, min_at = val, ts_str
            if max_val is None or val > max_val:
                max_val, max_at = val, ts_str
            latest_val, latest_ma, latest_at = val, ma, ts_str

            is_low = limit_low is not None and val < limit_low
            is_hh = val >= limit_hh
            is_h = val >= limit_h and not is_hh
            is_breach = is_low or is_h or is_hh
            if fault:
                fault_count += 1
            if is_hh:
                hh_b += 1
            elif is_h:
                high_b += 1
            if is_low:
                low_b += 1
            if (not fault) and (not is_breach):
                in_limit += 1

            # Buckets
            if period == "daily":
                minute_slot = (dt.minute // 15) * 15
                bdt = dt.replace(minute=minute_slot, second=0, microsecond=0)
                bkey = bdt.strftime("%Y-%m-%d %H:%M:%S")
                blabel = bdt.strftime("%H:%M")
                b = bucket_map.setdefault(bkey, {"label": blabel, "key": bkey, "vals": [], "breaches": 0})
                b["vals"].append(val)
                if fault or is_breach:
                    b["breaches"] += 1

                scode = _shift_for_hour(dt.hour)
                s_acc = shift_map.setdefault(scode, {"vals": [], "breaches": 0, "faults": 0, "in_limit": 0})
                s_acc["vals"].append(val)
                if is_breach:
                    s_acc["breaches"] += 1
                if fault:
                    s_acc["faults"] += 1
                if (not fault) and (not is_breach):
                    s_acc["in_limit"] += 1
            else:
                dkey = dt.strftime("%Y-%m-%d")
                b = bucket_map.setdefault(dkey, {"vals": [], "breaches": 0, "faults": 0, "in_limit": 0})
                b["vals"].append(val)
                if fault or is_breach:
                    b["breaches"] += 1
                if fault:
                    b["faults"] += 1
                if (not fault) and (not is_breach):
                    b["in_limit"] += 1

        sc = len(values)
        if sc > 0:
            avg_v = sum(values) / sc
            std_v = statistics.stdev(values) if sc >= 2 else 0.0
            pct_within = round((in_limit / sc) * 100.0, 2)
            avail_pct = round(min(100.0, (sc / max(expected, 1)) * 100.0), 1)
            rep.update({
                "sampleCount": sc,
                "min": _safe_round(min_val, 2),
                "minAt": min_at,
                "max": _safe_round(max_val, 2),
                "maxAt": max_at,
                "avg": _safe_round(avg_v, 2),
                "stddev": _safe_round(std_v, 2),
                "latestValue": _safe_round(latest_val, 2),
                "latestMa": _safe_round(latest_ma, 2),
                "latestAt": latest_at,
                "faultCount": fault_count,
                "dataAvailabilityPct": avail_pct,
                "highBreachCount": high_b,
                "highHighBreachCount": hh_b,
                "lowBreachCount": low_b,
                "totalBreachCount": high_b + hh_b + low_b,
                "pctWithinLimits": pct_within,
                "status": _compliance_status(sc, pct_within, high_b, hh_b, low_b, fault_count),
            })

            if period == "daily":
                rep["buckets"] = [
                    {
                        "label": b["label"],
                        "key": b["key"],
                        "sampleCount": len(b["vals"]),
                        "min": _safe_round(min(b["vals"]), 2),
                        "avg": _safe_round(sum(b["vals"]) / len(b["vals"]), 2),
                        "max": _safe_round(max(b["vals"]), 2),
                        "breaches": b["breaches"],
                    }
                    for _, b in sorted(bucket_map.items())
                ]
                target_shifts = [shift] if shift in ("A", "B", "C") else ["A", "B", "C"]
                shifts_out = []
                for sc_code in target_shifts:
                    sa = shift_map.get(sc_code)
                    cnt = len(sa["vals"]) if sa else 0
                    shifts_out.append({
                        "shift": sc_code,
                        "label": SHIFT_META[sc_code]["label"],
                        "window": SHIFT_META[sc_code]["window"],
                        "sampleCount": cnt,
                        "expectedSamples": shift_expected,
                        "availabilityPct": round(min(100.0, (cnt / shift_expected) * 100.0), 1),
                        "min": _safe_round(min(sa["vals"]), 2) if cnt else None,
                        "avg": _safe_round(sum(sa["vals"]) / cnt, 2) if cnt else None,
                        "max": _safe_round(max(sa["vals"]), 2) if cnt else None,
                        "breaches": sa["breaches"] if sa else 0,
                        "faults": sa["faults"] if sa else 0,
                        "pctWithinLimits": round((sa["in_limit"] / cnt) * 100.0, 2) if cnt else None,
                    })
                rep["shifts"] = shifts_out
            else:
                by_day = {
                    dk: {
                        "cnt": len(b["vals"]),
                        "min_val": min(b["vals"]),
                        "avg_val": sum(b["vals"]) / len(b["vals"]),
                        "max_val": max(b["vals"]),
                        "breaches": b["breaches"],
                        "faults": b["faults"],
                        "in_limit": b["in_limit"],
                    }
                    for dk, b in bucket_map.items()
                }
                rep["buckets"] = _fill_day_buckets(window["allDays"], by_day, period)

        sensor_reports.append(rep)

    return sensor_reports, window_meta, "sqlite"


def _filter_alarms_for_window(
    all_alarms: list[dict[str, Any]],
    all_tags: list[dict[str, Any]],
    window: dict[str, Any],
    plant: str,
) -> dict[str, Any]:
    start_naive = window["startLocal"].replace(tzinfo=None)
    end_naive = window["endLocal"].replace(tzinfo=None)
    period = window["period"]
    shift = window["shift"]
    plant_norm = plant.strip().lower()
    filter_by_plant = plant_norm not in ("", "all", "all facilities")

    tag_plant = {str(t["tag"]).upper(): str(t["plant"]).lower() for t in all_tags}

    matched: list[dict[str, Any]] = []
    for a in all_alarms:
        dt = _parse_local_dt(a.get("created_at"))
        if dt is None or dt < start_naive or dt >= end_naive:
            continue
        if period == "daily" and not _in_shift(dt.hour, shift):
            continue
        if filter_by_plant:
            tp = tag_plant.get(str(a.get("tag", "")).upper(), "")
            area_l = str(a.get("area", "")).lower()
            if plant_norm not in tp and plant_norm not in area_l:
                continue
        matched.append({
            "id": a["id"],
            "level": a["level"],
            "state": a["state"],
            "createdAt": a["created_at"],
            "tag": a["tag"],
            "message": a["message"],
            "area": a["area"],
            "value": a["value"],
            "duration": a["duration"],
            "acknowledged": bool(a.get("acknowledged")),
        })

    matched.sort(key=lambda x: x["createdAt"], reverse=True)
    return {
        "total": len(matched),
        "critical": sum(1 for a in matched if a["level"] == "Critical"),
        "high": sum(1 for a in matched if a["level"] == "High"),
        "advisory": sum(1 for a in matched if a["level"] == "Advisory"),
        "active": sum(1 for a in matched if a["state"] == "Active"),
        "unacknowledged": sum(1 for a in matched if a["state"] in ("Active", "Unacknowledged") and not a["acknowledged"]),
        "acknowledged": sum(1 for a in matched if a["acknowledged"] or a["state"] == "Acknowledged"),
        "cleared": sum(1 for a in matched if a["state"] == "Cleared"),
        "items": matched,
    }


def _build_period_breakdown(
    sensors: list[dict[str, Any]],
    window: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build combined Shift A/B/C rows (daily) or Day-by-Day matrix (weekly/monthly)."""
    period = window["period"]
    if period == "daily":
        target_shifts = [window["shift"]] if window["shift"] in ("A", "B", "C") else ["A", "B", "C"]
        rows = []
        for sc in target_shifts:
            total_samples = 0
            total_breaches = 0
            total_faults = 0
            pcts: list[float] = []
            avails: list[float] = []
            per_sensor = []
            for s in sensors:
                sh = next((x for x in s.get("shifts", []) if x["shift"] == sc), None)
                if sh:
                    total_samples += sh["sampleCount"]
                    total_breaches += sh["breaches"]
                    total_faults += sh["faults"]
                    avails.append(sh["availabilityPct"])
                    if sh["pctWithinLimits"] is not None:
                        pcts.append(sh["pctWithinLimits"])
                    per_sensor.append({
                        "tag": s["tag"],
                        "unit": s["unit"],
                        "sampleCount": sh["sampleCount"],
                        "min": sh["min"],
                        "avg": sh["avg"],
                        "max": sh["max"],
                        "breaches": sh["breaches"],
                    })
            rows.append({
                "key": sc,
                "label": SHIFT_META[sc]["label"],
                "window": SHIFT_META[sc]["window"],
                "sampleCount": total_samples,
                "avgAvailabilityPct": round(sum(avails) / len(avails), 1) if avails else 0.0,
                "breaches": total_breaches,
                "faults": total_faults,
                "compliancePct": round(sum(pcts) / len(pcts), 2) if pcts else None,
                "sensors": per_sensor,
            })
        return rows

    # Weekly / Monthly day-by-day matrix
    rows = []
    for dy in window["allDays"]:
        dk = dy.isoformat()
        label = dy.strftime("%a %d %b") if period == "weekly" else dy.strftime("%d %b (%a)")
        total_samples = 0
        total_breaches = 0
        total_faults = 0
        pcts = []
        per_sensor = []
        for s in sensors:
            bk = next((x for x in s.get("buckets", []) if x["key"] == dk), None)
            if bk:
                total_samples += bk["sampleCount"]
                total_breaches += bk["breaches"]
                total_faults += bk.get("faults", 0)
                if bk.get("pctWithinLimits") is not None:
                    pcts.append(bk["pctWithinLimits"])
                per_sensor.append({
                    "tag": s["tag"],
                    "unit": s["unit"],
                    "sampleCount": bk["sampleCount"],
                    "min": bk["min"],
                    "avg": bk["avg"],
                    "max": bk["max"],
                    "breaches": bk["breaches"],
                })
        rows.append({
            "key": dk,
            "label": label,
            "weekday": dy.strftime("%a"),
            "sampleCount": total_samples,
            "breaches": total_breaches,
            "faults": total_faults,
            "compliancePct": round(sum(pcts) / len(pcts), 2) if pcts else None,
            "sensors": per_sensor,
        })
    return rows


def _build_plant_rollup(sensors: list[dict[str, Any]], all_tags: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_plant: dict[str, dict[str, Any]] = {}
    for t in all_tags:
        p = t["plant"]
        entry = by_plant.setdefault(p, {
            "plant": p,
            "totalTags": 0,
            "liveTags": 0,
            "offlineTags": 0,
            "sampleCount": 0,
            "breaches": 0,
            "faults": 0,
            "_pcts": [],
            "_avails": [],
        })
        entry["totalTags"] += 1
        if t.get("is_hardware_live"):
            entry["liveTags"] += 1
        else:
            entry["offlineTags"] += 1

    for s in sensors:
        p = s["plant"]
        entry = by_plant.setdefault(p, {
            "plant": p,
            "totalTags": 0,
            "liveTags": 0,
            "offlineTags": 0,
            "sampleCount": 0,
            "breaches": 0,
            "faults": 0,
            "_pcts": [],
            "_avails": [],
        })
        entry["sampleCount"] += s["sampleCount"]
        entry["breaches"] += s["totalBreachCount"]
        entry["faults"] += s["faultCount"]
        if s["pctWithinLimits"] is not None:
            entry["_pcts"].append(s["pctWithinLimits"])
        entry["_avails"].append(s["dataAvailabilityPct"])

    out = []
    for entry in by_plant.values():
        pcts = entry.pop("_pcts")
        avails = entry.pop("_avails")
        comp = round(sum(pcts) / len(pcts), 2) if pcts else None
        avail = round(sum(avails) / len(avails), 1) if avails else 0.0
        status = (
            "No Live Data" if entry["sampleCount"] == 0
            else "Compliant" if (entry["breaches"] == 0 and entry["faults"] == 0)
            else "Transient Excursion" if (comp is not None and comp >= 95.0 and entry["faults"] == 0)
            else "Non-Compliant"
        )
        out.append({
            **entry,
            "compliancePct": comp,
            "avgAvailabilityPct": avail,
            "status": status,
        })
    return sorted(out, key=lambda x: (-x["liveTags"], x["plant"]))


def _build_observations(
    period_display: str,
    source: str,
    sensors: list[dict[str, Any]],
    alarms: dict[str, Any],
    register_summary: dict[str, Any],
) -> dict[str, Any]:
    """Generate strictly deterministic engineering observations from computed report figures."""
    with_data = [s for s in sensors if s["sampleCount"] > 0]
    compliant = [s for s in with_data if s["status"] == "Compliant"]
    transient = [s for s in with_data if s["status"] == "Transient Excursion"]
    non_comp = [s for s in with_data if s["status"] == "Non-Compliant"]
    no_data = [s for s in sensors if s["sampleCount"] == 0]

    # Board-level data availability
    boards: dict[int, list[float]] = {}
    for s in sensors:
        boards.setdefault(int(s.get("board") or 1), []).append(float(s["dataAvailabilityPct"]))
    board_parts = [
        f"Board {b}: {round(sum(vals) / len(vals), 1)}% avg availability ({len(vals)} ch)"
        for b, vals in sorted(boards.items())
    ]

    overall_pct_vals = [s["pctWithinLimits"] for s in with_data if s["pctWithinLimits"] is not None]
    overall_comp = round(sum(overall_pct_vals) / len(overall_pct_vals), 2) if overall_pct_vals else None
    total_samples = sum(s["sampleCount"] for s in sensors)

    if with_data:
        summary = (
            f"For {period_display}, {len(with_data)} of {len(sensors)} active hardware channel(s) reported "
            f"{total_samples:,} total sample measurements via {source.upper()}. "
            f"Overall station compliance across active channels was {overall_comp:.2f}% "
            f"({len(compliant)} Compliant, {len(transient)} Transient Excursion, {len(non_comp)} Non-Compliant). "
            + (" | ".join(board_parts) + "." if board_parts else "")
        )
    else:
        summary = (
            f"No live telemetry records were recorded during {period_display} from {source.upper()} "
            f"for the selected facility/shift filter ({len(sensors)} live channel(s) configured). "
            "Verify MQTT broker ingestion, field hardware power, and selected date range."
        )

    channel_notes: list[str] = []
    for s in sensors:
        if s["sampleCount"] == 0:
            channel_notes.append(
                f"{s['tag']} ({s['param']}, {s['area']}): No signal received during this period "
                f"(0 / {s['expectedSamples']:,} expected samples)."
            )
            continue

        peak_str = f"{s['max']:g} {s['unit']} at {s['maxAt']}" if s["maxAt"] else f"{s['max']:g} {s['unit']}"
        low_note = f", Low limit {s['limitLow']:g} {s['unit']}" if s["limitLow"] is not None else ""
        cal_note = " [Calibration due]" if str(s["calibration"]).lower().startswith("calibration") else ""
        excursion_str = (
            f"{s['highBreachCount']} High, {s['highHighBreachCount']} High-High, "
            f"{s['lowBreachCount']} Low breach(es), {s['faultCount']} loop fault(s)"
            if (s["totalBreachCount"] or s["faultCount"])
            else "zero threshold breaches or loop faults"
        )
        channel_notes.append(
            f"{s['tag']} ({s['param']} · {s['area']}): {s['status']} — avg {s['avg']:g} {s['unit']} "
            f"(High limit {s['limitHigh']:g}, High-High {s['limitHighHigh']:g}{low_note}), "
            f"peak {peak_str}, {s['pctWithinLimits']:.2f}% within limits across {s['sampleCount']:,} samples "
            f"({s['dataAvailabilityPct']:.1f}% availability); {excursion_str}.{cal_note}"
        )

    attention_items: list[str] = []
    for s in non_comp:
        attention_items.append(
            f"NON-COMPLIANT — {s['tag']} ({s['area']}): {s['totalBreachCount']} threshold breach(es) and "
            f"{s['faultCount']} loop fault(s); inspect process condition and sensor loop."
        )
    for s in transient:
        attention_items.append(
            f"EXCURSION — {s['tag']} ({s['area']}): {s['totalBreachCount']} transient high/low excursion(s) "
            f"({s['pctWithinLimits']:.2f}% within limits)."
        )
    for s in no_data:
        attention_items.append(
            f"NO DATA — {s['tag']} (Board {s['board']} · {s['pin'] or 'unassigned'}): check transmitter power and MQTT uplink."
        )
    if alarms["unacknowledged"] > 0:
        attention_items.append(
            f"ALARMS — {alarms['unacknowledged']} unacknowledged alarm(s) in period "
            f"({alarms['critical']} Critical, {alarms['high']} High, {alarms['advisory']} Advisory)."
        )
    if register_summary["calibrationDueCount"] > 0:
        due_list = ", ".join(register_summary["calibrationDueTags"][:8])
        more = "…" if register_summary["calibrationDueCount"] > 8 else ""
        attention_items.append(
            f"CALIBRATION — {register_summary['calibrationDueCount']} tag(s) flagged 'Calibration due': {due_list}{more}."
        )
    if not attention_items:
        attention_items.append("All reporting channels operated within configured limits with no pending alarms.")

    return {
        "executiveSummary": summary,
        "boardAvailability": board_parts,
        "channelNotes": channel_notes,
        "attentionItems": attention_items,
    }


def build_report_data(
    period: ReportPeriod = "daily",
    target_date: str = "",
    plant: str = "All facilities",
    shift: str = "All",
) -> dict[str, Any]:
    """Build exact, deterministic report JSON shared by Web Preview, DOCX, and PDF renderers."""
    if period not in ("daily", "weekly", "monthly"):
        raise ValueError(f"Unsupported period '{period}'. Must be daily, weekly, or monthly.")

    cfg_stored = get_kv("config", DEFAULT_CONFIG)
    config = {**DEFAULT_CONFIG, **cfg_stored}
    profile_stored = get_kv("profile", DEFAULT_PROFILE)
    profile = {**DEFAULT_PROFILE, **profile_stored}

    scan_interval = float(config.get("scanInterval") or APPEND_INTERVAL_SECONDS or 5.0)
    window = _compute_window(period, target_date, shift, scan_interval)

    all_tags = get_all_tags()
    plant_clean = (plant or "All facilities").strip() or "All facilities"
    plant_norm = plant_clean.lower()
    filter_by_plant = plant_norm not in ("all", "all facilities")

    live_tags = [
        t for t in all_tags
        if t.get("is_hardware_live") and (not filter_by_plant or plant_norm in str(t.get("plant", "")).lower())
    ]

    # Try Supabase PostgreSQL first, then fall back cleanly to local SQLite
    source = "none"
    window_meta: dict[str, Any] = {"totalWindowRows": 0, "firstTimestamp": None, "lastTimestamp": None}
    sensors: list[dict[str, Any]] = []
    fallback_reason: str | None = None

    if SUPABASE_DB_URL:
        try:
            sensors, window_meta, source = _aggregate_postgres(live_tags, window)
        except Exception as exc:
            fallback_reason = str(exc)[:180]
            sensors, window_meta, source = _aggregate_sqlite(live_tags, window)
    else:
        sensors, window_meta, source = _aggregate_sqlite(live_tags, window)

    # Alarms
    all_alarms = get_alarms(hours=720, severity="All severity")
    alarm_summary = _filter_alarms_for_window(all_alarms, all_tags, window, plant_clean)

    # Instrument & calibration register summary (full plant register or filtered plant)
    reg_tags = [t for t in all_tags if not filter_by_plant or plant_norm in str(t.get("plant", "")).lower()]
    cal_due = [t for t in reg_tags if "due" in str(t.get("calibration", "")).lower()]
    register_summary = {
        "totalTags": len(reg_tags),
        "liveCount": sum(1 for t in reg_tags if t.get("is_hardware_live")),
        "offlineCount": sum(1 for t in reg_tags if not t.get("is_hardware_live")),
        "calibrationValidCount": len(reg_tags) - len(cal_due),
        "calibrationDueCount": len(cal_due),
        "calibrationDueTags": [t["tag"] for t in cal_due],
        "instruments": [
            {
                "tag": t["tag"],
                "param": t["param"],
                "plant": t["plant"],
                "area": t["area"],
                "unit": t["unit"],
                "board": int(t["board"]) if t.get("board") is not None else 1,
                "pin": t.get("pin") or "—",
                "register": int(t["register"]),
                "limitHigh": _safe_round(float(t["limit_high"]), 2),
                "limitHighHigh": _safe_round(float(t["limit_high_high"]), 2),
                "calibration": t.get("calibration") or "Valid",
                "status": "Live (MQTT)" if t.get("is_hardware_live") else "Offline",
            }
            for t in sorted(reg_tags, key=lambda x: (0 if x.get("is_hardware_live") else 1, int(x["register"])))
        ],
    }

    # KPI Rollup
    reporting_sensors = [s for s in sensors if s["sampleCount"] > 0]
    pcts = [s["pctWithinLimits"] for s in reporting_sensors if s["pctWithinLimits"] is not None]
    avails = [s["dataAvailabilityPct"] for s in sensors]
    total_samples = sum(s["sampleCount"] for s in sensors)
    total_breaches = sum(s["totalBreachCount"] for s in sensors)
    total_faults = sum(s["faultCount"] for s in sensors)

    kpis = {
        "totalSamples": total_samples,
        "windowRows": window_meta["totalWindowRows"],
        "activeChannels": len(sensors),
        "reportingChannels": len(reporting_sensors),
        "overallCompliancePct": round(sum(pcts) / len(pcts), 2) if pcts else None,
        "avgAvailabilityPct": round(sum(avails) / len(avails), 1) if avails else 0.0,
        "totalBreaches": total_breaches,
        "totalFaults": total_faults,
        "totalAlarms": alarm_summary["total"],
        "activeAlarms": alarm_summary["active"],
        "unacknowledgedAlarms": alarm_summary["unacknowledged"],
        "compliantCount": sum(1 for s in reporting_sensors if s["status"] == "Compliant"),
        "excursionCount": sum(1 for s in reporting_sensors if s["status"] == "Transient Excursion"),
        "nonCompliantCount": sum(1 for s in reporting_sensors if s["status"] == "Non-Compliant"),
        "noDataCount": sum(1 for s in sensors if s["sampleCount"] == 0),
        "dataSource": source,
    }

    period_breakdown = _build_period_breakdown(sensors, window)
    plant_rollup = _build_plant_rollup(sensors, all_tags)
    observations = _build_observations(window["periodDisplay"], source, sensors, alarm_summary, register_summary)

    # Distinct plant list for dropdown
    available_plants = ["All facilities"] + sorted({str(t["plant"]) for t in all_tags if t.get("plant")})

    operator_name = f"{profile.get('firstName', 'Shift')} {profile.get('lastName', 'Supervisor')}".strip()
    now_ist = datetime.now(IST)

    return {
        "meta": {
            "docRef": window["docRef"],
            "fileStem": window["fileStem"],
            "title": f"{period.capitalize()} Environmental Monitoring & Compliance Report",
            "period": period,
            "targetDate": window["dateKey"],
            "shift": window["shift"],
            "shiftLabel": SHIFT_META[window["shift"]]["label"] if window["shift"] in SHIFT_META else "All Shifts (A/B/C)",
            "periodDisplay": window["periodDisplay"],
            "startLocal": window["startLocal"].strftime("%Y-%m-%d %H:%M:%S IST"),
            "endLocal": window["endLocal"].strftime("%Y-%m-%d %H:%M:%S IST"),
            "firstDataAt": window_meta["firstTimestamp"],
            "lastDataAt": window_meta["lastTimestamp"],
            "plant": plant_clean,
            "availablePlants": available_plants,
            "stationName": config.get("stationName", "FACT-UC Central Monitoring Station"),
            "siteCode": config.get("siteCode", "FACT_UC"),
            "timezone": config.get("timezone", "Asia/Kolkata · IST (UTC+05:30)"),
            "scanIntervalSeconds": window["cadenceSeconds"],
            "expectedSamplesPerChannel": window["expectedSamples"],
            "operatorName": operator_name,
            "operatorRole": profile.get("role", "Shift Supervisor"),
            "operatorShift": profile.get("shift", "Shift A · 06:00–14:00"),
            "operatorEmployeeId": profile.get("employeeId", "FACT-UC"),
            "generatedAt": now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
            "dataSource": source,
            "fallbackNote": f"Local SQLite fallback ({fallback_reason})" if fallback_reason else None,
        },
        "kpis": kpis,
        "observations": observations,
        "sensors": sensors,
        "periodBreakdown": period_breakdown,
        "plantRollup": plant_rollup,
        "alarms": alarm_summary,
        "registerSummary": register_summary,
    }


# ---------------------------------------------------------------------------
# Matplotlib Chart Rendering (Headless Agg, light engineering style)
# ---------------------------------------------------------------------------

def _render_sensor_chart_png(sensor: dict[str, Any], period: str) -> bytes | None:
    buckets = sensor.get("buckets") or []
    pts = [b for b in buckets if b.get("sampleCount", 0) > 0 and b.get("avg") is not None]
    if not pts:
        return None

    labels = [b["label"] for b in pts]
    xs = list(range(len(pts)))
    avgs = [float(b["avg"]) for b in pts]
    mins = [float(b["min"]) if b.get("min") is not None else float(b["avg"]) for b in pts]
    maxs = [float(b["max"]) if b.get("max") is not None else float(b["avg"]) for b in pts]
    limit_h = float(sensor["limitHigh"])
    limit_hh = float(sensor["limitHighHigh"])
    limit_low = float(sensor["limitLow"]) if sensor.get("limitLow") is not None else None

    fig, ax = plt.subplots(figsize=(7.6, 2.35), dpi=160)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#fafcfd")

    if len(xs) > 1:
        ax.fill_between(xs, mins, maxs, color="#0a8fd1", alpha=0.14, label="Min–Max Envelope")
        ax.plot(xs, avgs, color="#0a8fd1", linewidth=1.8, marker="o", markersize=2.6, label="Bucket Avg")
    else:
        ax.vlines(xs, mins, maxs, color="#0a8fd1", linewidth=3.0, alpha=0.45, label="Min–Max Range")
        ax.plot(xs, avgs, color="#0a8fd1", marker="o", markersize=6.0, linestyle="None", label="Bucket Avg")

    ax.axhline(limit_h, color="#c9822a", linestyle="--", linewidth=1.3, label=f"High Limit ({limit_h:g})")
    if limit_hh <= max(max(maxs, default=limit_h) * 1.4, limit_h * 1.35):
        ax.axhline(limit_hh, color="#c23a30", linestyle=":", linewidth=1.1, label=f"High-High ({limit_hh:g})")
    if limit_low is not None:
        ax.axhline(limit_low, color="#7b61b8", linestyle="--", linewidth=1.1, label=f"Low Limit ({limit_low:g})")

    # Nice axis bounds
    top_val = max(max(maxs), limit_h) * 1.15
    bot_val = min(min(mins), 0.0 if limit_low is None else limit_low)
    if bot_val < 0:
        bot_val *= 1.1
    ax.set_ylim(bot_val, max(top_val, bot_val + 1.0))

    step = max(1, len(labels) // 10)
    tick_idx = xs[::step]
    if xs[-1] not in tick_idx:
        tick_idx.append(xs[-1])
    ax.set_xticks(tick_idx)
    ax.set_xticklabels([labels[i] for i in tick_idx], fontsize=7.5, color="#4a5d68", rotation=18 if len(tick_idx) > 7 else 0)
    ax.tick_params(axis="y", labelsize=7.5, colors="#4a5d68")

    ax.grid(True, linestyle="-", linewidth=0.5, color="#dce5ea")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#c4d2da")
    ax.spines["bottom"].set_color("#c4d2da")

    bucket_note = "15-min buckets" if period == "daily" else "Daily buckets"
    ax.set_title(
        f"{sensor['tag']} — {sensor['param']} ({sensor['area']})  [{bucket_note} · {sensor['unit']}]",
        loc="left",
        fontsize=9,
        fontweight="bold",
        color="#1a2831",
        pad=8,
    )
    ax.set_ylabel(sensor["unit"], fontsize=7.5, color="#4a5d68")
    ax.legend(loc="upper right", frameon=True, facecolor="#ffffff", edgecolor="#dce5ea", fontsize=6.8, ncol=3)

    fig.tight_layout(pad=0.9)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160)
    plt.close(fig)
    return buf.getvalue()


def _status_colors(status: str) -> tuple[str, str]:
    """Return (bg_hex, fg_hex) for status badge/cell."""
    if status == "Compliant":
        return ("E5F5EC", "1F7A4F")
    if status == "Transient Excursion":
        return ("FFF2DF", "9A580A")
    if status == "Non-Compliant":
        return ("FDECEB", "B33128")
    return ("EEF2F5", "5F6E78")


# ---------------------------------------------------------------------------
# Microsoft Word (.docx) Renderer
# ---------------------------------------------------------------------------

def _docx_set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _docx_set_table_borders(table, color: str = "D0DCE3") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def _docx_set_cell_margins(cell, top=55, bottom=55, left=80, right=80) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _docx_repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    trPr.append(OxmlElement("w:tblHeader"))


def _docx_add_section_title(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(11)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="2" w:color="0A8FD1"/></w:pBdr>')
    pPr.append(pBdr)
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor(0x16, 0x32, 0x42)


def _docx_style_cell_text(cell, text: str, size: float = 7.8, bold: bool = False, color_hex: str = "1F2D36", align=WD_ALIGN_PARAGRAPH.LEFT) -> None:
    cell.text = ""
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run(str(text))
    r.font.size = Pt(size)
    r.bold = bold
    r.font.name = "Calibri"
    r.font.color.rgb = RGBColor(int(color_hex[0:2], 16), int(color_hex[2:4], 16), int(color_hex[4:6], 16))


def render_docx(report_data: dict[str, Any]) -> bytes:
    """Render report_data into a formal Microsoft Word (.docx) document."""
    meta = report_data["meta"]
    kpis = report_data["kpis"]
    obs = report_data["observations"]
    sensors = report_data["sensors"]
    breakdown = report_data["periodBreakdown"]
    plant_rollup = report_data["plantRollup"]
    alarms = report_data["alarms"]
    reg = report_data["registerSummary"]

    doc = Document()
    for section in doc.sections:
        section.page_width = Inches(8.27)
        section.page_height = Inches(11.69)
        section.top_margin = Inches(0.45)
        section.bottom_margin = Inches(0.45)
        section.left_margin = Inches(0.5)
        section.right_margin = Inches(0.5)

        footer_p = section.footer.paragraphs[0]
        footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = footer_p.add_run(
            f"{meta['stationName']}  |  Ref: {meta['docRef']}  |  "
            f"Generated {meta['generatedAt']}  |  Deterministic Report (Exact Telemetry Aggregations)"
        )
        fr.font.size = Pt(7)
        fr.font.color.rgb = RGBColor(0x6B, 0x7A, 0x84)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(8.5)

    # Letterhead Header Table
    hdr = doc.add_table(rows=1, cols=2)
    hdr.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr.autofit = False
    _docx_set_table_borders(hdr, "0A8FD1")
    hdr.columns[0].width = Inches(1.45)
    hdr.columns[1].width = Inches(5.82)
    c_logo, c_info = hdr.rows[0].cells
    _docx_set_cell_margins(c_logo, 60, 60, 60, 60)
    _docx_set_cell_margins(c_info, 60, 60, 120, 100)
    _docx_set_cell_shading(c_logo, "FFFFFF")
    _docx_set_cell_shading(c_info, "0E2A3A")
    c_logo.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    p_logo = c_logo.paragraphs[0]
    p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if LOGO_PATH.exists():
        p_logo.add_run().add_picture(str(LOGO_PATH), width=Inches(1.25))
    else:
        r = p_logo.add_run("FACT–UC")
        r.bold = True
        r.font.size = Pt(14)

    p_title = c_info.paragraphs[0]
    p_title.paragraph_format.space_after = Pt(2)
    rt = p_title.add_run(meta["title"].upper())
    rt.bold = True
    rt.font.size = Pt(12)
    rt.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    p_sub = c_info.add_paragraph()
    p_sub.paragraph_format.space_after = Pt(0)
    rs = p_sub.add_run(f"{meta['stationName']}  ·  Site Code: {meta['siteCode']}  ·  Doc Ref: {meta['docRef']}")
    rs.font.size = Pt(8)
    rs.font.color.rgb = RGBColor(0xC5, 0xE6, 0xF5)

    # Metadata bar
    meta_tbl = doc.add_table(rows=2, cols=4)
    meta_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(meta_tbl, "D0DCE3")
    pairs = [
        ("Reporting Period", meta["periodDisplay"]),
        ("Facility Filter", meta["plant"]),
        ("Shift Scope", meta["shiftLabel"]),
        ("Operator on Duty", f"{meta['operatorName']} ({meta['operatorEmployeeId']})"),
        ("Window (IST)", f"{meta['startLocal'][:16]} to {meta['endLocal'][:16]}"),
        ("Data Source", f"{meta['dataSource'].upper()} ({meta['scanIntervalSeconds']:g}s cadence)"),
        ("First / Last Sample", f"{meta['firstDataAt'] or '—'} → {meta['lastDataAt'] or '—'}"),
        ("Generated At", meta["generatedAt"]),
    ]
    for i, (k, v) in enumerate(pairs):
        cell = meta_tbl.rows[i // 4].cells[i % 4]
        _docx_set_cell_shading(cell, "F4F8FA")
        _docx_set_cell_margins(cell, 45, 45, 65, 65)
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        rk = p.add_run(f"{k}\n")
        rk.font.size = Pt(6.5)
        rk.bold = True
        rk.font.color.rgb = RGBColor(0x5F, 0x6E, 0x78)
        rv = p.add_run(str(v))
        rv.font.size = Pt(7.6)
        rv.font.color.rgb = RGBColor(0x1A, 0x28, 0x31)

    # Section 1: Executive Summary & KPI Scorecard
    _docx_add_section_title(doc, "1. Executive Summary & KPI Scorecard")
    kpi_tbl = doc.add_table(rows=1, cols=5)
    kpi_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(kpi_tbl, "C8D6DF")
    kpi_cards = [
        ("TOTAL SAMPLES", f"{kpis['totalSamples']:,}", f"{kpis['avgAvailabilityPct']:.1f}% avg availability"),
        ("ACTIVE CHANNELS", f"{kpis['reportingChannels']} / {kpis['activeChannels']}", f"{kpis['noDataCount']} no-data"),
        ("OVERALL COMPLIANCE", f"{kpis['overallCompliancePct']:.2f}%" if kpis["overallCompliancePct"] is not None else "—", f"{kpis['totalBreaches']} breach(es)"),
        ("ALARMS IN PERIOD", f"{kpis['activeAlarms']} / {kpis['totalAlarms']}", f"{kpis['unacknowledgedAlarms']} unack."),
        ("DATA SOURCE", kpis["dataSource"].upper(), f"{kpis['windowRows']:,} DB rows"),
    ]
    for i, (label, big, sub) in enumerate(kpi_cards):
        cell = kpi_tbl.rows[0].cells[i]
        _docx_set_cell_shading(cell, "FFFFFF")
        _docx_set_cell_margins(cell, 70, 70, 70, 70)
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        rl = p.add_run(f"{label}\n")
        rl.font.size = Pt(6.4)
        rl.bold = True
        rl.font.color.rgb = RGBColor(0x5F, 0x6E, 0x78)
        rb = p.add_run(f"{big}\n")
        rb.font.size = Pt(12.5)
        rb.bold = True
        rb.font.color.rgb = RGBColor(0x0A, 0x6F, 0xA3)
        rsb = p.add_run(sub)
        rsb.font.size = Pt(6.8)
        rsb.font.color.rgb = RGBColor(0x6B, 0x7A, 0x84)

    # Section 2: Deterministic Observations & Compliance Notes
    _docx_add_section_title(doc, "2. Deterministic Observations & Compliance Notes")
    p_sum = doc.add_paragraph(obs["executiveSummary"])
    p_sum.paragraph_format.space_after = Pt(4)
    p_sum.runs[0].font.size = Pt(8.2)
    for note in obs["channelNotes"]:
        pn = doc.add_paragraph(style="List Bullet")
        pn.paragraph_format.space_before = Pt(0)
        pn.paragraph_format.space_after = Pt(1.5)
        rn = pn.add_run(note)
        rn.font.size = Pt(7.6)

    p_att = doc.add_paragraph()
    p_att.paragraph_format.space_before = Pt(4)
    p_att.paragraph_format.space_after = Pt(2)
    ra = p_att.add_run("Priority Attention & Maintenance Items:")
    ra.bold = True
    ra.font.size = Pt(8)
    for item in obs["attentionItems"]:
        pi = doc.add_paragraph(style="List Bullet")
        pi.paragraph_format.space_before = Pt(0)
        pi.paragraph_format.space_after = Pt(1)
        ri = pi.add_run(item)
        ri.font.size = Pt(7.5)

    # Section 3: Channel-Wise Telemetry & Limit Compliance
    _docx_add_section_title(doc, "3. Channel-Wise Telemetry & Limit Compliance")
    ch_headers = ["Tag", "Parameter / Area", "Unit", "Samples", "Avail.", "Min", "Avg", "Max (Peak)", "Limit H/HH", "Breach (H/HH/L)", "Faults", "In-Limit %", "Status"]
    ch_tbl = doc.add_table(rows=1, cols=len(ch_headers))
    ch_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(ch_tbl, "C8D6DF")
    _docx_repeat_header(ch_tbl.rows[0])
    for i, h in enumerate(ch_headers):
        cell = ch_tbl.rows[0].cells[i]
        _docx_set_cell_shading(cell, "163242")
        _docx_set_cell_margins(cell, 45, 45, 40, 40)
        _docx_style_cell_text(cell, h, size=6.7, bold=True, color_hex="FFFFFF", align=WD_ALIGN_PARAGRAPH.CENTER if i >= 2 else WD_ALIGN_PARAGRAPH.LEFT)

    for idx, s in enumerate(sensors):
        row = ch_tbl.add_row()
        bg = "F8FBFC" if idx % 2 == 1 else "FFFFFF"
        vals = [
            f"{s['tag']}\nB{s['board']}·{s['pin'] or '-'}",
            f"{s['param']}\n{s['area']}",
            s["unit"],
            f"{s['sampleCount']:,}",
            f"{s['dataAvailabilityPct']:.1f}%",
            f"{s['min']:g}" if s["min"] is not None else "—",
            f"{s['avg']:g}" if s["avg"] is not None else "—",
            f"{s['max']:g}" if s["max"] is not None else "—",
            f"{s['limitHigh']:g} / {s['limitHighHigh']:g}",
            f"{s['highBreachCount']}/{s['highHighBreachCount']}/{s['lowBreachCount']}",
            str(s["faultCount"]),
            f"{s['pctWithinLimits']:.2f}%" if s["pctWithinLimits"] is not None else "—",
            s["status"],
        ]
        for i, v in enumerate(vals):
            cell = row.cells[i]
            _docx_set_cell_margins(cell, 38, 38, 36, 36)
            if i == len(vals) - 1:
                s_bg, s_fg = _status_colors(s["status"])
                _docx_set_cell_shading(cell, s_bg)
                _docx_style_cell_text(cell, v, size=6.6, bold=True, color_hex=s_fg, align=WD_ALIGN_PARAGRAPH.CENTER)
            else:
                _docx_set_cell_shading(cell, bg)
                _docx_style_cell_text(
                    cell, v, size=6.6, bold=(i == 0),
                    color_hex="1F2D36",
                    align=WD_ALIGN_PARAGRAPH.CENTER if i >= 2 else WD_ALIGN_PARAGRAPH.LEFT,
                )

    # Section 4: Period Breakdown Table
    sec4_title = "4. Shift-Wise Breakdown (Shifts A / B / C)" if meta["period"] == "daily" else (
        "4. Day-by-Day Weekly Matrix" if meta["period"] == "weekly" else "4. Day-by-Day Monthly Matrix & Plant Rollup"
    )
    _docx_add_section_title(doc, sec4_title)
    bd_headers = ["Period", "Window" if meta["period"] == "daily" else "Day", "Samples", "Breaches", "Faults", "Compliance %"] + [
        f"{s['tag']} Avg" for s in sensors[:6]
    ]
    bd_tbl = doc.add_table(rows=1, cols=len(bd_headers))
    bd_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(bd_tbl, "C8D6DF")
    _docx_repeat_header(bd_tbl.rows[0])
    for i, h in enumerate(bd_headers):
        cell = bd_tbl.rows[0].cells[i]
        _docx_set_cell_shading(cell, "163242")
        _docx_set_cell_margins(cell, 40, 40, 35, 35)
        _docx_style_cell_text(cell, h, size=6.6, bold=True, color_hex="FFFFFF", align=WD_ALIGN_PARAGRAPH.CENTER if i >= 2 else WD_ALIGN_PARAGRAPH.LEFT)

    for idx, br in enumerate(breakdown):
        row = bd_tbl.add_row()
        bg = "F8FBFC" if idx % 2 == 1 else "FFFFFF"
        s_avgs = [
            f"{(next((x['avg'] for x in br['sensors'] if x['tag'] == s['tag']), None)):g}"
            if next((x["avg"] for x in br["sensors"] if x["tag"] == s["tag"]), None) is not None else "—"
            for s in sensors[:6]
        ]
        vals = [
            br["label"],
            br.get("window") or br.get("weekday", "—"),
            f"{br['sampleCount']:,}",
            str(br["breaches"]),
            str(br["faults"]),
            f"{br['compliancePct']:.2f}%" if br["compliancePct"] is not None else "—",
            *s_avgs,
        ]
        for i, v in enumerate(vals):
            cell = row.cells[i]
            _docx_set_cell_shading(cell, bg)
            _docx_set_cell_margins(cell, 32, 32, 35, 35)
            _docx_style_cell_text(cell, v, size=6.5, bold=(i == 0), align=WD_ALIGN_PARAGRAPH.CENTER if i >= 2 else WD_ALIGN_PARAGRAPH.LEFT)

    if meta["period"] == "monthly" and plant_rollup:
        pm = doc.add_paragraph()
        pm.paragraph_format.space_before = Pt(6)
        pm.paragraph_format.space_after = Pt(2)
        rm = pm.add_run("Plant-Wise Compliance Rollup:")
        rm.bold = True
        rm.font.size = Pt(8)
        ptbl = doc.add_table(rows=1, cols=6)
        ptbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _docx_set_table_borders(ptbl, "C8D6DF")
        for i, h in enumerate(["Plant / Facility", "Live / Total Tags", "Samples", "Breaches", "Compliance %", "Status"]):
            c = ptbl.rows[0].cells[i]
            _docx_set_cell_shading(c, "214A5E")
            _docx_style_cell_text(c, h, size=6.7, bold=True, color_hex="FFFFFF", align=WD_ALIGN_PARAGRAPH.CENTER if i >= 1 else WD_ALIGN_PARAGRAPH.LEFT)
        for pr in plant_rollup:
            r = ptbl.add_row()
            vals = [
                pr["plant"],
                f"{pr['liveTags']} / {pr['totalTags']}",
                f"{pr['sampleCount']:,}",
                str(pr["breaches"]),
                f"{pr['compliancePct']:.2f}%" if pr["compliancePct"] is not None else "—",
                pr["status"],
            ]
            for i, v in enumerate(vals):
                c = r.cells[i]
                _docx_set_cell_margins(c, 32, 32, 40, 40)
                if i == 5:
                    s_bg, s_fg = _status_colors(pr["status"])
                    _docx_set_cell_shading(c, s_bg)
                    _docx_style_cell_text(c, v, size=6.6, bold=True, color_hex=s_fg, align=WD_ALIGN_PARAGRAPH.CENTER)
                else:
                    _docx_style_cell_text(c, v, size=6.6, align=WD_ALIGN_PARAGRAPH.CENTER if i >= 1 else WD_ALIGN_PARAGRAPH.LEFT)

    # Section 5: Engineering Trend Charts
    _docx_add_section_title(doc, "5. Process Trend Charts (with High Limit Reference)")
    chart_added = False
    for s in sensors:
        png = _render_sensor_chart_png(s, meta["period"])
        if not png:
            continue
        chart_added = True
        pc = doc.add_paragraph()
        pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pc.paragraph_format.space_before = Pt(2)
        pc.paragraph_format.space_after = Pt(3)
        pc.add_run().add_picture(io.BytesIO(png), width=Inches(7.0))
    if not chart_added:
        p = doc.add_paragraph("No bucketed telemetry available to render trend charts for this period.")
        p.runs[0].font.size = Pt(8)

    # Section 6: Alarm & Excursion Log
    _docx_add_section_title(
        doc,
        f"6. Alarm & Excursion Log (Total: {alarms['total']} · Critical: {alarms['critical']} · High: {alarms['high']} · Advisory: {alarms['advisory']})",
    )
    if alarms["items"]:
        al_tbl = doc.add_table(rows=1, cols=7)
        al_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _docx_set_table_borders(al_tbl, "C8D6DF")
        _docx_repeat_header(al_tbl.rows[0])
        for i, h in enumerate(["Severity", "Timestamp", "Tag", "Event Message", "Area", "Value", "State"]):
            c = al_tbl.rows[0].cells[i]
            _docx_set_cell_shading(c, "163242")
            _docx_set_cell_margins(c, 38, 38, 38, 38)
            _docx_style_cell_text(c, h, size=6.7, bold=True, color_hex="FFFFFF")
        for idx, a in enumerate(alarms["items"][:50]):
            r = al_tbl.add_row()
            bg = "F8FBFC" if idx % 2 == 1 else "FFFFFF"
            vals = [a["level"], a["createdAt"], a["tag"], a["message"], a["area"], a["value"], a["state"]]
            for i, v in enumerate(vals):
                c = r.cells[i]
                _docx_set_cell_shading(c, bg)
                _docx_set_cell_margins(c, 30, 30, 36, 36)
                col_hex = "B33128" if (i == 0 and a["level"] == "Critical") else "9A580A" if (i == 0 and a["level"] == "High") else "1F2D36"
                _docx_style_cell_text(c, v, size=6.5, bold=(i in (0, 2)), color_hex=col_hex)
    else:
        p = doc.add_paragraph("No alarm events were logged within the selected report period.")
        p.runs[0].font.size = Pt(8)

    # Section 7: Master Instrument & Calibration Snapshot + Sign-Off
    _docx_add_section_title(doc, "7. Master Instrument & Calibration Snapshot & Sign-Off")
    p_reg = doc.add_paragraph(
        f"Total Registered Tags: {reg['totalTags']}  |  Live Hardware (MQTT): {reg['liveCount']}  |  "
        f"Offline / Unconfigured: {reg['offlineCount']}  |  Calibration Valid: {reg['calibrationValidCount']}  |  "
        f"Calibration Due: {reg['calibrationDueCount']}"
    )
    p_reg.paragraph_format.space_after = Pt(4)
    p_reg.runs[0].font.size = Pt(7.8)
    p_reg.runs[0].bold = True

    inst_tbl = doc.add_table(rows=1, cols=7)
    inst_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(inst_tbl, "C8D6DF")
    _docx_repeat_header(inst_tbl.rows[0])
    for i, h in enumerate(["Tag", "Parameter", "Plant / Area", "Reg.", "H / HH Limit", "Source", "Calibration"]):
        c = inst_tbl.rows[0].cells[i]
        _docx_set_cell_shading(c, "163242")
        _docx_style_cell_text(c, h, size=6.6, bold=True, color_hex="FFFFFF")
    # Show all live tags + calibration-due tags (compact formal snapshot)
    snapshot = [x for x in reg["instruments"] if x["status"].startswith("Live") or "due" in x["calibration"].lower()][:24]
    for idx, ins in enumerate(snapshot):
        r = inst_tbl.add_row()
        bg = "F8FBFC" if idx % 2 == 1 else "FFFFFF"
        vals = [
            ins["tag"], ins["param"], f"{ins['plant']} · {ins['area']}",
            str(ins["register"]), f"{ins['limitHigh']:g} / {ins['limitHighHigh']:g}",
            ins["status"], ins["calibration"],
        ]
        for i, v in enumerate(vals):
            c = r.cells[i]
            _docx_set_cell_shading(c, "FFF2DF" if (i == 6 and "due" in v.lower()) else bg)
            _docx_set_cell_margins(c, 28, 28, 35, 35)
            _docx_style_cell_text(c, v, size=6.5, bold=(i == 0), color_hex="9A580A" if (i == 6 and "due" in v.lower()) else "1F2D36")

    doc.add_paragraph()
    sig_tbl = doc.add_table(rows=2, cols=3)
    sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _docx_set_table_borders(sig_tbl, "B9CBD6")
    sig_heads = ["Prepared By: Shift Supervisor", "Reviewed By: Senior Environmental Engineer", "Date / Signature & Seal"]
    sig_vals = [
        f"\n\n_____________________________\n{meta['operatorName']}\nEmployee ID: {meta['operatorEmployeeId']}",
        "\n\n_____________________________\nSenior Environmental Engineer\nCentral Monitoring & Environment",
        f"\n\n_____________________________\nDate: {meta['generatedAt'][:10]}\nRef: {meta['docRef']}",
    ]
    for i in range(3):
        ch = sig_tbl.rows[0].cells[i]
        _docx_set_cell_shading(ch, "EEF3F6")
        _docx_set_cell_margins(ch, 45, 45, 65, 65)
        _docx_style_cell_text(ch, sig_heads[i], size=7.2, bold=True, color_hex="163242")
        cv = sig_tbl.rows[1].cells[i]
        _docx_set_cell_margins(cv, 60, 60, 65, 65)
        _docx_style_cell_text(cv, sig_vals[i], size=7.1, color_hex="33434D")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF Renderer (ReportLab Platypus, A4 with Page X of Y footer)
# ---------------------------------------------------------------------------

class _NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        self._report_meta = kwargs.pop("report_meta", {})
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int):
        w, h = A4
        self.saveState()
        self.setStrokeColor(colors.HexColor("#d0dce3"))
        self.setLineWidth(0.6)
        self.line(12 * mm, 12 * mm, w - 12 * mm, 12 * mm)
        self.setFont("Helvetica", 6.8)
        self.setFillColor(colors.HexColor("#6b7a84"))
        ref = self._report_meta.get("docRef", "FACT-UC")
        station = self._report_meta.get("stationName", "FACT-UC Central Monitoring Station")
        gen = self._report_meta.get("generatedAt", "")
        self.drawString(12 * mm, 8.2 * mm, f"{station}  |  Ref: {ref}  |  Generated: {gen}")
        self.drawRightString(w - 12 * mm, 8.2 * mm, f"Page {self._pageNumber} of {total_pages}")
        if self._pageNumber > 1:
            self.setStrokeColor(colors.HexColor("#0a8fd1"))
            self.setLineWidth(0.8)
            self.line(12 * mm, h - 10 * mm, w - 12 * mm, h - 10 * mm)
            self.setFont("Helvetica-Bold", 6.8)
            self.setFillColor(colors.HexColor("#163242"))
            self.drawString(12 * mm, h - 8.5 * mm, f"{self._report_meta.get('title', '')} — {self._report_meta.get('periodDisplay', '')}")
            self.drawRightString(w - 12 * mm, h - 8.5 * mm, ref)
        self.restoreState()


def render_pdf(report_data: dict[str, Any]) -> bytes:
    """Render report_data into a formal multi-page A4 PDF using ReportLab."""
    meta = report_data["meta"]
    kpis = report_data["kpis"]
    obs = report_data["observations"]
    sensors = report_data["sensors"]
    breakdown = report_data["periodBreakdown"]
    plant_rollup = report_data["plantRollup"]
    alarms = report_data["alarms"]
    reg = report_data["registerSummary"]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=13 * mm,
        bottomMargin=16 * mm,
        title=f"{meta['title']} ({meta['docRef']})",
        author=meta["operatorName"],
    )
    page_w = A4[0] - 24 * mm

    styles = getSampleStyleSheet()
    s_section = ParagraphStyle(
        "SectionTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#163242"),
        spaceBefore=9,
        spaceAfter=4,
    )
    s_body = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.6,
        leading=10.5,
        textColor=colors.HexColor("#22333d"),
        spaceAfter=3,
    )
    s_bullet = ParagraphStyle(
        "Bullet",
        parent=s_body,
        leftIndent=10,
        bulletIndent=2,
        fontSize=7.2,
        leading=9.8,
        spaceAfter=1.8,
    )
    s_cell = ParagraphStyle("Cell", parent=styles["Normal"], fontName="Helvetica", fontSize=6.4, leading=8, textColor=colors.HexColor("#1f2d36"))
    s_cell_b = ParagraphStyle("CellB", parent=s_cell, fontName="Helvetica-Bold")
    s_cell_c = ParagraphStyle("CellC", parent=s_cell, alignment=TA_CENTER)
    s_head = ParagraphStyle("Head", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=6.4, leading=7.8, textColor=colors.white, alignment=TA_CENTER)
    s_head_l = ParagraphStyle("HeadL", parent=s_head, alignment=TA_LEFT)

    def section_heading(title: str) -> Table:
        t = Table([[Paragraph(title, s_section)]], colWidths=[page_w])
        t.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, -1), 1.3, colors.HexColor("#0a8fd1")),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return t

    story: list[Any] = []

    # Letterhead banner
    if LOGO_PATH.exists():
        logo_cell = RLImage(str(LOGO_PATH), width=31 * mm, height=14 * mm)
    else:
        logo_cell = Paragraph("<b>FACT–UC</b>", s_body)

    banner_text = [
        Paragraph(f"<b>{meta['title'].upper()}</b>", ParagraphStyle("BT", fontName="Helvetica-Bold", fontSize=11, leading=13.5, textColor=colors.white)),
        Paragraph(
            f"{meta['stationName']}  ·  Site Code: {meta['siteCode']}  ·  Doc Ref: {meta['docRef']}",
            ParagraphStyle("BS", fontName="Helvetica", fontSize=7.2, leading=9.5, textColor=colors.HexColor("#c5e6f5")),
        ),
    ]
    banner = Table([[logo_cell, banner_text]], colWidths=[37 * mm, page_w - 37 * mm])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.white),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#0e2a3a")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#0a8fd1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (0, 0), 4),
        ("RIGHTPADDING", (0, 0), (0, 0), 4),
        ("LEFTPADDING", (1, 0), (1, 0), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(banner)

    # Metadata bar
    def mcell(label: str, val: str) -> Paragraph:
        return Paragraph(f"<font size='5.6' color='#5f6e78'><b>{label.upper()}</b></font><br/><font size='7' color='#1a2831'>{val}</font>", s_cell)

    meta_tbl = Table([
        [
            mcell("Reporting Period", meta["periodDisplay"]),
            mcell("Facility Filter", meta["plant"]),
            mcell("Shift Scope", meta["shiftLabel"]),
            mcell("Operator on Duty", f"{meta['operatorName']} ({meta['operatorEmployeeId']})"),
        ],
        [
            mcell("Window (IST)", f"{meta['startLocal'][:16]} – {meta['endLocal'][:16]}"),
            mcell("Data Source", f"{meta['dataSource'].upper()} ({meta['scanIntervalSeconds']:g}s cadence)"),
            mcell("First / Last Sample", f"{meta['firstDataAt'] or '—'} → {meta['lastDataAt'] or '—'}"),
            mcell("Generated At", meta["generatedAt"]),
        ],
    ], colWidths=[page_w * 0.28, page_w * 0.22, page_w * 0.26, page_w * 0.24])
    meta_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f8fa")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0dce3")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(meta_tbl)

    # Section 1: KPI Scorecard
    story.append(section_heading("1. Executive Summary & KPI Scorecard"))
    def kcard(lbl: str, val: str, sub: str) -> Paragraph:
        return Paragraph(
            f"<font size='5.8' color='#5f6e78'><b>{lbl}</b></font><br/>"
            f"<font size='11.5' color='#0a6fa3'><b>{val}</b></font><br/>"
            f"<font size='6.2' color='#6b7a84'>{sub}</font>",
            ParagraphStyle("KC", alignment=TA_CENTER, leading=11.5),
        )

    kpi_tbl = Table([[
        kcard("TOTAL SAMPLES", f"{kpis['totalSamples']:,}", f"{kpis['avgAvailabilityPct']:.1f}% availability"),
        kcard("ACTIVE CHANNELS", f"{kpis['reportingChannels']} / {kpis['activeChannels']}", f"{kpis['noDataCount']} no-data"),
        kcard("COMPLIANCE %", f"{kpis['overallCompliancePct']:.2f}%" if kpis["overallCompliancePct"] is not None else "—", f"{kpis['totalBreaches']} breach(es)"),
        kcard("ALARMS", f"{kpis['activeAlarms']} / {kpis['totalAlarms']}", f"{kpis['unacknowledgedAlarms']} unack."),
        kcard("DATA SOURCE", kpis["dataSource"].upper(), f"{kpis['windowRows']:,} DB rows"),
    ]], colWidths=[page_w / 5.0] * 5)
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#c8d6df")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(kpi_tbl)

    # Section 2: Deterministic Observations
    story.append(section_heading("2. Deterministic Observations & Compliance Notes"))
    story.append(Paragraph(obs["executiveSummary"], s_body))
    for note in obs["channelNotes"]:
        story.append(Paragraph(note, s_bullet, bulletText="•"))
    story.append(Spacer(1, 3))
    story.append(Paragraph("<b>Priority Attention & Maintenance Items:</b>", s_body))
    for item in obs["attentionItems"]:
        story.append(Paragraph(item, s_bullet, bulletText="▪"))

    # Section 3: Channel-Wise Table
    story.append(section_heading("3. Channel-Wise Telemetry & Limit Compliance"))
    ch_data: list[list[Any]] = [[
        Paragraph("Tag", s_head_l),
        Paragraph("Parameter / Area", s_head_l),
        Paragraph("Unit", s_head),
        Paragraph("Samples", s_head),
        Paragraph("Avail.", s_head),
        Paragraph("Min", s_head),
        Paragraph("Avg", s_head),
        Paragraph("Max", s_head),
        Paragraph("H / HH", s_head),
        Paragraph("Br. H/HH/L", s_head),
        Paragraph("Faults", s_head),
        Paragraph("In-Lim %", s_head),
        Paragraph("Status", s_head),
    ]]
    ch_styles: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#163242")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d6df")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for idx, s in enumerate(sensors, start=1):
        s_bg, s_fg = _status_colors(s["status"])
        if idx % 2 == 0:
            ch_styles.append(("BACKGROUND", (0, idx), (-2, idx), colors.HexColor("#f8fbfc")))
        ch_styles.append(("BACKGROUND", (-1, idx), (-1, idx), colors.HexColor(f"#{s_bg}")))
        ch_data.append([
            Paragraph(f"<b>{s['tag']}</b><br/><font size='5.5' color='#6b7a84'>B{s['board']}·{s['pin'] or '-'}</font>", s_cell),
            Paragraph(f"{s['param']}<br/><font size='5.5' color='#6b7a84'>{s['area']}</font>", s_cell),
            Paragraph(s["unit"], s_cell_c),
            Paragraph(f"{s['sampleCount']:,}", s_cell_c),
            Paragraph(f"{s['dataAvailabilityPct']:.1f}%", s_cell_c),
            Paragraph(f"{s['min']:g}" if s["min"] is not None else "—", s_cell_c),
            Paragraph(f"{s['avg']:g}" if s["avg"] is not None else "—", s_cell_c),
            Paragraph(f"{s['max']:g}" if s["max"] is not None else "—", s_cell_c),
            Paragraph(f"{s['limitHigh']:g}/{s['limitHighHigh']:g}", s_cell_c),
            Paragraph(f"{s['highBreachCount']}/{s['highHighBreachCount']}/{s['lowBreachCount']}", s_cell_c),
            Paragraph(str(s["faultCount"]), s_cell_c),
            Paragraph(f"{s['pctWithinLimits']:.1f}%" if s["pctWithinLimits"] is not None else "—", s_cell_c),
            Paragraph(f"<font color='#{s_fg}'><b>{s['status']}</b></font>", s_cell_c),
        ])
    ch_widths = [16, 36, 12, 13, 11, 10, 10, 10, 14, 14, 9, 13, 22]
    scale = page_w / sum(ch_widths)
    ch_tbl = Table(ch_data, colWidths=[w * scale for w in ch_widths], repeatRows=1)
    ch_tbl.setStyle(TableStyle(ch_styles))
    story.append(ch_tbl)

    # Section 4: Period Breakdown
    sec4_title = "4. Shift-Wise Breakdown (Shifts A / B / C)" if meta["period"] == "daily" else (
        "4. Day-by-Day Weekly Matrix" if meta["period"] == "weekly" else "4. Day-by-Day Monthly Matrix & Plant Rollup"
    )
    story.append(section_heading(sec4_title))
    disp_sensors = sensors[:5]
    bd_head = [
        Paragraph("Period", s_head_l),
        Paragraph("Window" if meta["period"] == "daily" else "Day", s_head_l),
        Paragraph("Samples", s_head),
        Paragraph("Breaches", s_head),
        Paragraph("Faults", s_head),
        Paragraph("Compl. %", s_head),
    ] + [Paragraph(f"{s['tag']} Avg", s_head) for s in disp_sensors]
    bd_rows: list[list[Any]] = [bd_head]
    for br in breakdown:
        s_avgs = []
        for s in disp_sensors:
            match = next((x["avg"] for x in br["sensors"] if x["tag"] == s["tag"]), None)
            s_avgs.append(Paragraph(f"{match:g}" if match is not None else "—", s_cell_c))
        bd_rows.append([
            Paragraph(f"<b>{br['label']}</b>", s_cell),
            Paragraph(br.get("window") or br.get("weekday", "—"), s_cell),
            Paragraph(f"{br['sampleCount']:,}", s_cell_c),
            Paragraph(str(br["breaches"]), s_cell_c),
            Paragraph(str(br["faults"]), s_cell_c),
            Paragraph(f"{br['compliancePct']:.1f}%" if br["compliancePct"] is not None else "—", s_cell_c),
            *s_avgs,
        ])
    n_s = len(disp_sensors)
    bd_col_w = [page_w * 0.16, page_w * 0.11, page_w * 0.09, page_w * 0.08, page_w * 0.07, page_w * 0.09] + (
        [(page_w * 0.40) / n_s] * n_s if n_s else []
    )
    bd_tbl = Table(bd_rows, colWidths=bd_col_w, repeatRows=1)
    bd_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#163242")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fbfc")]),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d6df")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(bd_tbl)

    if meta["period"] == "monthly" and plant_rollup:
        story.append(Spacer(1, 5))
        story.append(Paragraph("<b>Plant-Wise Compliance Rollup</b>", s_body))
        pr_rows = [[
            Paragraph("Plant / Facility", s_head_l),
            Paragraph("Live / Total", s_head),
            Paragraph("Samples", s_head),
            Paragraph("Breaches", s_head),
            Paragraph("Compliance %", s_head),
            Paragraph("Status", s_head),
        ]]
        pr_styles: list[tuple[Any, ...]] = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#214a5e")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d6df")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
        for idx, pr in enumerate(plant_rollup, start=1):
            s_bg, s_fg = _status_colors(pr["status"])
            pr_styles.append(("BACKGROUND", (-1, idx), (-1, idx), colors.HexColor(f"#{s_bg}")))
            pr_rows.append([
                Paragraph(pr["plant"], s_cell),
                Paragraph(f"{pr['liveTags']} / {pr['totalTags']}", s_cell_c),
                Paragraph(f"{pr['sampleCount']:,}", s_cell_c),
                Paragraph(str(pr["breaches"]), s_cell_c),
                Paragraph(f"{pr['compliancePct']:.1f}%" if pr["compliancePct"] is not None else "—", s_cell_c),
                Paragraph(f"<font color='#{s_fg}'><b>{pr['status']}</b></font>", s_cell_c),
            ])
        pr_tbl = Table(pr_rows, colWidths=[page_w * 0.34, page_w * 0.13, page_w * 0.13, page_w * 0.11, page_w * 0.13, page_w * 0.16])
        pr_tbl.setStyle(TableStyle(pr_styles))
        story.append(pr_tbl)

    # Section 5: Trend Charts
    story.append(section_heading("5. Process Trend Charts (with High Limit Reference)"))
    chart_added = False
    for s in sensors:
        png = _render_sensor_chart_png(s, meta["period"])
        if not png:
            continue
        chart_added = True
        img = RLImage(io.BytesIO(png), width=page_w, height=page_w * (2.35 / 7.6))
        story.append(KeepTogether([img, Spacer(1, 3)]))
    if not chart_added:
        story.append(Paragraph("No bucketed telemetry available to render trend charts for this period.", s_body))

    # Section 6: Alarms
    story.append(section_heading(
        f"6. Alarm & Excursion Log (Total: {alarms['total']} · Critical: {alarms['critical']} · High: {alarms['high']} · Advisory: {alarms['advisory']})"
    ))
    if alarms["items"]:
        al_rows = [[
            Paragraph("Severity", s_head),
            Paragraph("Timestamp", s_head_l),
            Paragraph("Tag", s_head),
            Paragraph("Event Message", s_head_l),
            Paragraph("Area", s_head_l),
            Paragraph("Value", s_head),
            Paragraph("State", s_head),
        ]]
        for a in alarms["items"][:50]:
            sc_col = "#b33128" if a["level"] == "Critical" else "#9a580a" if a["level"] == "High" else "#2c74a8"
            al_rows.append([
                Paragraph(f"<font color='{sc_col}'><b>{a['level']}</b></font>", s_cell_c),
                Paragraph(a["createdAt"], s_cell),
                Paragraph(f"<b>{a['tag']}</b>", s_cell_c),
                Paragraph(a["message"], s_cell),
                Paragraph(a["area"], s_cell),
                Paragraph(a["value"], s_cell_c),
                Paragraph(a["state"], s_cell_c),
            ])
        al_tbl = Table(al_rows, colWidths=[page_w * 0.10, page_w * 0.16, page_w * 0.09, page_w * 0.25, page_w * 0.19, page_w * 0.11, page_w * 0.10], repeatRows=1)
        al_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#163242")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fbfc")]),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d6df")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(al_tbl)
    else:
        story.append(Paragraph("No alarm events were logged within the selected report period.", s_body))

    # Section 7: Master Instrument & Calibration Snapshot + Sign-Off
    story.append(section_heading("7. Master Instrument & Calibration Snapshot & Sign-Off"))
    story.append(Paragraph(
        f"<b>Total Registered Tags:</b> {reg['totalTags']}  |  <b>Live (MQTT):</b> {reg['liveCount']}  |  "
        f"<b>Offline:</b> {reg['offlineCount']}  |  <b>Calibration Valid:</b> {reg['calibrationValidCount']}  |  "
        f"<b>Calibration Due:</b> {reg['calibrationDueCount']}",
        s_body,
    ))
    snapshot = [x for x in reg["instruments"] if x["status"].startswith("Live") or "due" in x["calibration"].lower()][:24]
    ins_rows = [[
        Paragraph("Tag", s_head_l),
        Paragraph("Parameter", s_head_l),
        Paragraph("Plant / Area", s_head_l),
        Paragraph("Reg.", s_head),
        Paragraph("H / HH", s_head),
        Paragraph("Source", s_head),
        Paragraph("Calibration", s_head),
    ]]
    ins_styles: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#163242")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c8d6df")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for idx, ins in enumerate(snapshot, start=1):
        due = "due" in ins["calibration"].lower()
        if due:
            ins_styles.append(("BACKGROUND", (-1, idx), (-1, idx), colors.HexColor("#fff2df")))
        elif idx % 2 == 0:
            ins_styles.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#f8fbfc")))
        ins_rows.append([
            Paragraph(f"<b>{ins['tag']}</b>", s_cell),
            Paragraph(ins["param"], s_cell),
            Paragraph(f"{ins['plant']} · {ins['area']}", s_cell),
            Paragraph(str(ins["register"]), s_cell_c),
            Paragraph(f"{ins['limitHigh']:g}/{ins['limitHighHigh']:g}", s_cell_c),
            Paragraph(ins["status"], s_cell_c),
            Paragraph(f"<font color='#9a580a'><b>{ins['calibration']}</b></font>" if due else ins["calibration"], s_cell_c),
        ])
    ins_tbl = Table(ins_rows, colWidths=[page_w * 0.11, page_w * 0.21, page_w * 0.28, page_w * 0.08, page_w * 0.10, page_w * 0.10, page_w * 0.12], repeatRows=1)
    ins_tbl.setStyle(TableStyle(ins_styles))
    story.append(ins_tbl)

    story.append(Spacer(1, 10))
    sig_tbl = Table([
        [
            Paragraph("<b>Prepared By: Shift Supervisor</b>", s_cell_b),
            Paragraph("<b>Reviewed By: Senior Environmental Engineer</b>", s_cell_b),
            Paragraph("<b>Date / Signature & Seal</b>", s_cell_b),
        ],
        [
            Paragraph(f"<br/><br/>_____________________________<br/>{meta['operatorName']}<br/>Employee ID: {meta['operatorEmployeeId']}", s_cell),
            Paragraph("<br/><br/>_____________________________<br/>Senior Environmental Engineer<br/>Central Monitoring & Environment", s_cell),
            Paragraph(f"<br/><br/>_____________________________<br/>Date: {meta['generatedAt'][:10]}<br/>Ref: {meta['docRef']}", s_cell),
        ],
    ], colWidths=[page_w / 3.0] * 3)
    sig_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef3f6")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#b9cbd6")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(KeepTogether([sig_tbl]))

    def make_canvas(*args, **kwargs):
        return _NumberedCanvas(*args, report_meta=meta, **kwargs)

    doc.build(story, canvasmaker=make_canvas)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Report Archive Helpers (D:/FACT/fact-monitoring-app/reports/)
# ---------------------------------------------------------------------------

def save_report_to_archive(
    period: ReportPeriod,
    target_date: str,
    plant: str = "All facilities",
    shift: str = "All",
    fmt: Literal["docx", "pdf"] = "pdf",
) -> dict[str, Any]:
    report_data = build_report_data(period=period, target_date=target_date, plant=plant, shift=shift)
    payload = render_docx(report_data) if fmt == "docx" else render_pdf(report_data)
    REPORTS_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
    filename = f"{report_data['meta']['fileStem']}_{ts_tag}.{fmt}"
    out_path = REPORTS_ARCHIVE_DIR / filename
    out_path.write_bytes(payload)
    stat = out_path.stat()
    return {
        "filename": filename,
        "format": fmt,
        "sizeBytes": stat.st_size,
        "docRef": report_data["meta"]["docRef"],
        "period": period,
        "targetDate": report_data["meta"]["targetDate"],
        "plant": report_data["meta"]["plant"],
        "shift": report_data["meta"]["shift"],
        "createdAt": datetime.fromtimestamp(stat.st_mtime, tz=IST).strftime("%Y-%m-%d %H:%M:%S IST"),
    }


def list_archived_reports() -> list[dict[str, Any]]:
    if not REPORTS_ARCHIVE_DIR.exists():
        return []
    items = []
    for p in REPORTS_ARCHIVE_DIR.iterdir():
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".docx"):
            continue
        stat = p.stat()
        items.append({
            "filename": p.name,
            "format": p.suffix.lower().lstrip("."),
            "sizeBytes": stat.st_size,
            "createdAt": datetime.fromtimestamp(stat.st_mtime, tz=IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        })
    items.sort(key=lambda x: x["filename"], reverse=True)
    return items


def resolve_archive_file(filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    candidate = (REPORTS_ARCHIVE_DIR / filename).resolve()
    try:
        candidate.relative_to(REPORTS_ARCHIVE_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.exists() and candidate.is_file() else None
