# FACT–UC Central Monitoring App — Formal Report Engine

Deterministic **Daily / Weekly / Monthly** environmental monitoring and compliance reporting module inside `D:\FACT\fact-monitoring-app` (**CIEAS / FACT–UC Central Monitoring System**).

All figures, breach counts, shift summaries, alarms, and engineering observations are computed deterministically via **SQL (Supabase PostgreSQL)** or **Python (SQLite fallback)**—with **zero LLM or predictive generation**.

---

## Features

- **Shared Deterministic Report Builder** (`backend/reports.py`): Single `build_report_data()` function powers the **In-Browser Preview**, **Microsoft Word (`.docx`)**, and **PDF (`.pdf`)** outputs from the exact same data payload.
- **Three Reporting Periods (Local IST · `UTC+05:30`)**:
  - **Daily** (`YYYY-MM-DD`): 24-hour window broken into 15-minute chart buckets plus **Shift A (`06:00–14:00`)**, **Shift B (`14:00–22:00`)**, and **Shift C (`22:00–06:00`)** summaries (or filtered to a single shift).
  - **Weekly** (`YYYY-MM-DD`): 7-day rolling window ending on `target_date` with a day-by-day matrix (`Mon`–`Sun`).
  - **Monthly** (`YYYY-MM` or `YYYY-MM-DD`): Full calendar month day-by-day matrix plus a **plant-wise compliance rollup**.
- **PostgreSQL-First Aggregation with SQLite Fallback**:
  - Primary: Server-side aggregation in Supabase PostgreSQL (`public.telemetry_readings`) using `received_at_utc` range filters and `raw_payload->'channels'` (guarded by `jsonb_typeof`), with automatic fallback to legacy `at2608_*`–`hc901g_*` columns.
  - Index helper: `ensure_telemetry_indexes()` in `backend/db.py` safely attempts `CREATE INDEX IF NOT EXISTS idx_telemetry_received_utc ON public.telemetry_readings (received_at_utc DESC)` once per process without blocking startup.
  - Fallback: Clean local aggregation from `SQLITE_TELEMETRY_PATH` (`D:\FACT\fact_telemetry.db`) supporting both `raw_payload` and legacy-only schemas.
- **Pure-Python Windows-Friendly Exports** (no GTK/Cairo DLLs):
  - **`.docx`** via `python-docx`
  - **`.pdf`** via `reportlab` (A4 multi-page layout with `Page X of Y` footer)
  - **Trend Charts** via headless `matplotlib` (`Agg` backend) showing bucket average, min–max envelope, and High / High-High / Low reference lines
- **In-Browser Preview & Print**:
  - `src/components/ReportsView.tsx` matches the app's light HMI theme with Period/Date/Shift/Plant controls, live SVG trend charts, `@media print` A4 rules, and one-click `Download DOCX`, `Download PDF`, `Print Preview`, and `Archive PDF/DOCX`.
- **Report Archive**:
  - Saves timestamped `.pdf`/`.docx` copies into `fact-monitoring-app/reports/` (gitignored) with traversal-safe download validation.
  - Unknown `/api/*` paths return HTTP `404` JSON instead of falling through to `index.html`.

---

## Report Structure (7 Sections)

Both the web preview and exported `.docx` / `.pdf` documents follow the same formal layout with `public/fact-logo.jpg` letterhead and Document Reference ID (e.g. `FACT-UC/RPT/DAILY/2026-12-08`):

1. **Executive Summary & KPI Scorecard** — Total samples, active/reporting channels, overall compliance %, alarms in period, and data source.
2. **Deterministic Observations & Compliance Notes** — Station summary, board-level availability, per-channel avg vs limits/peak/breaches, and priority attention items (strictly computed from report JSON).
3. **Channel-Wise Telemetry & Limit Compliance** — `sampleCount`, `dataAvailabilityPct`, `min`/`minAt`, `avg`, `max`/`maxAt`, `stddev`, `limitHigh`/`limitHighHigh`/`limitLow`, breach counts (`H/HH/L`), `faultCount`, `pctWithinLimits`, and color-coded status.
4. **Period Breakdown** — Shift A/B/C summary (Daily), 7-day matrix (Weekly), or full calendar-month matrix + plant-wise rollup (Monthly).
5. **Process Trend Charts** — Headless `matplotlib` PNGs in DOCX/PDF; matching SVG charts in the web preview.
6. **Alarm & Excursion Log** — Alarms from `app_state.db` filtered to the exact window, shift, and plant, with severity breakdown (`Critical` / `High` / `Advisory`) and state (`Active` / `Unacknowledged` / `Acknowledged` / `Cleared`).
7. **Master Instrument & Calibration Snapshot + Sign-Off** — Total/live/offline/calibration-due counts, register snapshot, and signature block (`Prepared By: Shift Supervisor`, `Reviewed By: Senior Environmental Engineer`, `Date / Signature & Seal`).

---

## Compliance Status Rules

| Status | Deterministic Condition |
| :--- | :--- |
| `No Data` | `sampleCount == 0` |
| `Compliant` | `highBreachCount == 0`, `highHighBreachCount == 0`, `lowBreachCount == 0`, and `faultCount == 0` |
| `Transient Excursion` | `pctWithinLimits >= 95.0%`, `highHighBreachCount == 0`, and `faultCount == 0` |
| `Non-Compliant` | Any `High-High` breach, any loop fault, or `pctWithinLimits < 95.0%` |

Expected samples per channel are computed from the station's configured `scanInterval` (default `5s`: `5,760` per 8h shift, `17,280` per 24h day, `120,960` per 7-day week).

> **Shift C note:** Within a single calendar day (`YYYY-MM-DD`), Shift C aggregates the 8 night hours belonging to that date (`00:00–06:00` and `22:00–24:00 IST`) so Shifts A + B + C sum cleanly to the 24-hour day with no gaps or double counting.

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/reports/preview?period=daily&date=YYYY-MM-DD&plant=All+facilities&shift=All` | Returns the full deterministic Report JSON. |
| `GET` | `/api/reports/export?period=daily&date=YYYY-MM-DD&plant=All+facilities&shift=All&format=docx\|pdf` | Streams downloadable `.docx` or `.pdf` with `Content-Disposition` filename. |
| `GET` | `/api/reports/archive` | Lists archived `.pdf` / `.docx` files in `reports/`. |
| `POST` | `/api/reports/archive` | Generates and stores a timestamped report copy. JSON body: `{ "period", "date", "plant", "shift", "format" }`. |
| `GET` | `/api/reports/archive/{filename}` | Downloads an archived report (blocks path traversal). |

Query parameters:
- `period`: `daily` | `weekly` | `monthly`
- `date`: `YYYY-MM-DD` (or `YYYY-MM` for `monthly`); defaults to today in IST if omitted
- `plant`: `"All facilities"` (default) or plant name (case-insensitive substring match)
- `shift`: `All` (default) | `A` | `B` | `C` (applies to `daily`)
- `format`: `pdf` | `docx` (for `/export` and `/archive`)

---

## File Layout

```text
fact-monitoring-app/
├── backend/
│   ├── config.py                # .env loader, DB paths, scan interval
│   ├── db.py                    # Supabase + SQLite helpers, app_state.db, ensure_telemetry_indexes()
│   ├── main.py                  # FastAPI routes (including /api/reports/*) + SPA serving (404 on unknown /api/*)
│   ├── mqtt_ingestor.py         # Dual-board MQTT sync & optional telemetry ingestor
│   └── reports.py               # build_report_data(), render_docx(), render_pdf(), archive helpers
├── public/
│   └── fact-logo.jpg            # Letterhead logo embedded in preview, DOCX, and PDF
├── reports/                     # Generated report archive (gitignored)
└── src/
    ├── App.tsx                  # Reports nav item + Overview "Generate shift report" link
    ├── api.ts                   # Report API client methods
    ├── index.css                # .reports-view HMI styles + @media print A4 layout
    ├── types.ts                 # ReportPeriod, ReportData, ReportSensor, ArchivedReport types
    └── components/
        ├── Icon.tsx             # Added "file" icon
        └── ReportsView.tsx      # Controls, live preview sheet, SVG charts, archive panel
```

---

## Setup & Running

1. **Install Python dependencies** (from `D:\FACT`):
   ```powershell
   pip install -r requirements.txt
   ```
   Required report packages: `python-docx>=1.1.0`, `reportlab>=4.2.0`, `matplotlib>=3.8.0`.

2. **Build the frontend** (from `D:\FACT\fact-monitoring-app`):
   ```powershell
   npx tsc -b; npx vite build
   ```
   *(If `C:` drive is low on space, set `TMP`, `TEMP`, `PIP_CACHE_DIR`, and `npm_config_cache` to a temp folder on `D:` before installing or building.)*

3. **Start the server**:
   ```powershell
   cd D:\FACT\fact-monitoring-app
   python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
   ```
   Open `http://localhost:8000`, click **Reports** in the sidebar (or **Generate shift report** on Overview), choose Period / Date / Shift / Plant, and preview, print, download, or archive.

4. **Frontend dev mode (hot reload)**:
   ```powershell
   cd D:\FACT\fact-monitoring-app
   npm run dev
   ```
