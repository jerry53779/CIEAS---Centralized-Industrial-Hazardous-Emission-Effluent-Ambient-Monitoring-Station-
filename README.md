# CIEAS — Centralized Industrial Hazardous Emission, Effluent & Ambient Monitoring Station

A full-stack industrial SCADA & environmental telemetry platform (**FACT–UC Central Monitoring System**) for real-time hazardous gas, effluent, and stack emission monitoring. It pairs a **5-second throttled MQTT-to-Supabase ingestion pipeline** with a **FastAPI** backend and a **React + TypeScript + Tailwind CSS v4** monitoring dashboard.

---

## Architecture

```text
+---------------------------+        MQTT (QoS 1)         +-----------------------------+
|  Field Hardware (UNO R4)  | --------------------------> |  Mosquitto / MQTT Broker    |
|  4-20 mA / 12-bit ADC     |   topic:                    |  port 1883                  |
|  AT2608, AT2605,          |   fact/uc/tcp/registers     +--------------+--------------+
|  AT2126, HC901G           |                                            |
+---------------------------+                                            v
                                                          +-----------------------------+
                                                          |  mqtt_to_supabase.py        |
                                                          |  • Reads every MQTT packet  |
                                                          |  • Appends to DB every 5s   |
                                                          +--------------+--------------+
                                                                         |
                                                                         v
+---------------------------+        REST API (/api/*)    +-----------------------------+
|  React + Vite Dashboard   | <-------------------------> |  FastAPI + Uvicorn (:8000)  |
|  Overview · Live Trends   |      5s live polling        |  • Supabase PostgreSQL      |
|  Alarms · Historian ·     |                             |  • SQLite fallback & state  |
|  Tag Register · Config    |                             +-----------------------------+
+---------------------------+
```

---

## Key Features

- **Live MQTT Ingestion (`mqtt_to_supabase.py`)**: Continuously reads and logs every incoming MQTT message in real time while throttling inserts to Supabase (`public.telemetry_readings`) to once every 5 seconds (`APPEND_INTERVAL_SECONDS=5`), preserving the newest reading per window.
- **Resilient Full-Stack Backend (`fact-monitoring-app/backend/`)**:
  - Serves telemetry directly from **Supabase PostgreSQL** with automatic fallback to local **SQLite** (`fact_telemetry.db`) if cloud connectivity is unavailable.
  - Evaluates high / high-high thresholds and loop faults on the 4 live hardware channels (`AT2608`, `AT2605`, `AT2126`, `HC901G`) while keeping unconfigured plant tags (`62` of `66`) explicitly marked offline (`No signal`).
  - Persists tag register definitions, alarm acknowledgements, system configuration, and operator profile in `backend/app_state.db`.
- **SCADA Web Interface (`fact-monitoring-app/src/`)**:
  - **Overview**: KPI strip (`ACTIVE TAGS`, `ACTIVE ALARMS`, `SYSTEM HEALTH`, `HISTORIAN`), plant schematic, recent alarm queue, live trend plot, and critical measurements.
  - **Live Trends**: Multi-range (`1H`, `8H`, `24H`, `7D`) SVG charts, pause/resume toggle, 4–20 mA loop current gauge, raw 12-bit ADC count (`0–4095`), and signal quality indicators.
  - **Alarm Center**: Severity & time-window filtering, persistent alarm acknowledgements, and CSV log export.
  - **Historian**: Paginated archive of multi-channel `raw`, `ma`, and engineering `value` snapshots with CSV export.
  - **Tag Register & Instrument Detail**: Searchable 66-tag Modbus register index (`UNO R4` live tags highlighted), custom tag creation, and register CSV export.
  - **Formal Compliance Reports**: Deterministic **Daily / Weekly / Monthly** report engine (`fact-monitoring-app/backend/reports.py`) with exact SQL/Python aggregations, in-browser preview, Shift A/B/C and day-by-day breakdowns, headless `matplotlib` charts, **`.docx`**, **`.pdf`**, print layout, and local archive. See [fact-monitoring-app/README.md](fact-monitoring-app/README.md) for full details.
  - **Configuration & Operator Profile**: Persistent **Sensors & Limits** editor (edit tag code, parameter, plant/area, unit, High/High-High limits, Modbus register, calibration, and live MQTT channel mapping, or add/delete sensors), plus station, MQTT topic, historian, escalation recipients, and operator profile settings.

---

## Live MQTT Channels

| Tag | Parameter | Area | Unit | High Limit | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AT2608` | Ammoniacal nitrogen | ETP outlet 1 | `mg/L` | `25` | UNO R4 Live |
| `AT2605` | Effluent pH | ETP outlet 1 | `pH` | `8` | UNO R4 Live |
| `AT2126` | 200T Boiler stack analyzer | 200T Boiler Stack | `mg/Nm³` | `1200` | UNO R4 Live |
| `HC901G` | Hydrocarbon detector | H201 floor 1 | `%LEL` | `20` | UNO R4 Live |

All remaining 62 tags in the plant register remain in an `Offline` (`No signal`) state until connected to live telemetry.

---

## Repository Structure

```text
.
├── .env.example                         # Root environment template (MQTT + Supabase)
├── .gitignore
├── LICENSE                              # Apache License 2.0
├── README.md
├── requirements.txt                     # Python dependencies
├── mqtt_to_supabase.py                  # Standalone MQTT reader -> 5s Supabase logger
└── fact-monitoring-app/
    ├── .env.example                     # App environment template
    ├── index.html
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    ├── public/
    │   ├── fact-logo.jpg
    │   └── favicon.png
    ├── backend/
    │   ├── __init__.py
    │   ├── config.py                    # .env loader and runtime configuration
    │   ├── db.py                        # Supabase + SQLite telemetry, app state & index helper
    │   ├── main.py                      # FastAPI routes & static SPA serving
    │   ├── mqtt_ingestor.py             # Optional embedded MQTT->Supabase worker
    │   └── reports.py                   # Deterministic Daily/Weekly/Monthly report engine (DOCX/PDF)
    └── src/
        ├── App.tsx
        ├── api.ts
        ├── index.css
        ├── main.tsx
        ├── types.ts
        └── components/
            ├── ActiveTagsView.tsx
            ├── AlarmCenterView.tsx
            ├── ConfigurationView.tsx
            ├── HistorianView.tsx
            ├── Icon.tsx
            ├── LiveTrendView.tsx
            ├── ReportsView.tsx
            ├── TagDetailView.tsx
            ├── TagRegisterView.tsx
            └── UserProfileView.tsx
```

---

## Prerequisites

- **Python** `3.11+`
- **Node.js** `20+` and **npm**
- **Supabase / PostgreSQL** database with `public.telemetry_readings`
- **MQTT Broker** (e.g. Eclipse Mosquitto on port `1883`)

---

## Database Setup (Supabase / PostgreSQL)

Create the telemetry table in Supabase if it does not already exist:

```sql
CREATE TABLE IF NOT EXISTS public.telemetry_readings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    received_at_local TIMESTAMPTZ NOT NULL,
    received_at_utc TIMESTAMPTZ NOT NULL,
    mqtt_topic TEXT,
    device_ip TEXT,
    at2608_raw INTEGER,
    at2608_ma DOUBLE PRECISION,
    at2608_val DOUBLE PRECISION,
    at2608_fault BOOLEAN DEFAULT FALSE,
    at2605_raw INTEGER,
    at2605_ma DOUBLE PRECISION,
    at2605_val DOUBLE PRECISION,
    at2605_fault BOOLEAN DEFAULT FALSE,
    at2126_raw INTEGER,
    at2126_ma DOUBLE PRECISION,
    at2126_val DOUBLE PRECISION,
    at2126_fault BOOLEAN DEFAULT FALSE,
    hc901g_raw INTEGER,
    hc901g_ma DOUBLE PRECISION,
    hc901g_val DOUBLE PRECISION,
    hc901g_fault BOOLEAN DEFAULT FALSE,
    raw_payload JSONB
);
```

---

## Installation & Configuration

1. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Install & build the frontend**:
   ```bash
   cd fact-monitoring-app
   npm install
   npm run build
   ```

3. **Configure environment variables**:
   - Copy `.env.example` to `.env` in the repository root:
     ```env
     MQTT_BROKER_IP=10.174.236.198
     MQTT_BROKER_PORT=1883
     MQTT_TOPIC=fact/uc/tcp/registers
     APPEND_INTERVAL_SECONDS=5
     SUPABASE_DB_URL='postgresql://postgres:YOUR_PASSWORD@YOUR_HOST:5432/postgres'
     ```
   - Copy `fact-monitoring-app/.env.example` to `fact-monitoring-app/.env` and fill in `SUPABASE_DB_URL` and `MQTT_BROKER_IP`.
   - Keep `ENABLE_MQTT_INGESTOR=false` if running `mqtt_to_supabase.py` separately, or set `ENABLE_MQTT_INGESTOR=true` to run ingestion inside the FastAPI server.

---

## Running the Application

### Option A: Two Terminals (Recommended)

**Terminal 1 — Live MQTT → Supabase 5s Logger**
```bash
python mqtt_to_supabase.py
```

**Terminal 2 — Full-Stack Web App (Backend + Built Frontend)**
```bash
cd fact-monitoring-app
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open **`http://localhost:8000`** in your browser.

### Option B: Development Mode (Hot-Reload Frontend)
Run FastAPI on `:8000` (as above) and Vite dev server on `:5173` (proxying `/api` to `:8000`):
```bash
cd fact-monitoring-app
npm run dev
```
Open **`http://localhost:5173`**.

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Database source (`supabase`/`sqlite`), record count, scan interval |
| `GET` | `/api/dashboard` | KPI summary, 66 tags, critical sensors, alarms, area health |
| `GET` | `/api/trends/{tag}?range=8H` | Time-series data & stats (`1H`, `8H`, `24H`, `7D`) |
| `GET` | `/api/historian?limit=50&offset=0` | Paginated multi-channel historian records |
| `GET` | `/api/historian/export` | Download historian telemetry as CSV |
| `GET` | `/api/alarms?hours=24` | Filtered alarm history and severity counts |
| `POST` | `/api/alarms/{id}/acknowledge` | Acknowledge an alarm |
| `POST` | `/api/alarms/acknowledge-all` | Acknowledge all active alarms |
| `GET` | `/api/alarms/export` | Download alarms as CSV |
| `GET` / `POST` | `/api/tags` | List all tags or register a new instrument tag |
| `PUT` / `DELETE` | `/api/tags/{id}` | Edit sensor limits/metadata/MQTT mapping or delete a sensor |
| `GET` | `/api/tags/export` | Download tag register as CSV |
| `GET` / `PUT` | `/api/config` | Read or save system configuration |
| `GET` / `PUT` | `/api/profile` | Read or save operator profile |
| `GET` | `/api/reports/preview` | Deterministic Daily/Weekly/Monthly report JSON preview |
| `GET` | `/api/reports/export` | Download formal report as `.docx` or `.pdf` |
| `GET` / `POST` | `/api/reports/archive` | List or save archived reports in `fact-monitoring-app/reports/` |
| `GET` | `/api/reports/archive/{filename}` | Download a saved archived report |

---

## License

Licensed under the [Apache License 2.0](LICENSE).
