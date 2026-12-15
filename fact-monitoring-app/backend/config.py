import os
from pathlib import Path
from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = APP_DIR / ".env"
FALLBACK_ENV_PATH = APP_DIR.parent / ".env"

if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH)
elif FALLBACK_ENV_PATH.exists():
    load_dotenv(dotenv_path=FALLBACK_ENV_PATH)

SUPABASE_DB_URL = os.getenv("SUPABASE_DB_URL", "").strip()
SQLITE_TELEMETRY_PATH = os.getenv("SQLITE_TELEMETRY_PATH", str(APP_DIR.parent / "fact_telemetry.db")).strip()
APP_STATE_DB_PATH = os.getenv("APP_STATE_DB_PATH", str(APP_DIR / "backend" / "app_state.db")).strip()

MQTT_BROKER_IP = os.getenv("MQTT_BROKER_IP", "10.174.236.198").strip()
MQTT_BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
MQTT_TELEMETRY_TOPIC = os.getenv(
    "MQTT_TELEMETRY_TOPIC",
    os.getenv("MQTT_TOPIC", "fact/+/tcp/registers"),
).strip()
MQTT_CONFIG_TOPIC = os.getenv("MQTT_CONFIG_TOPIC", "fact/uc/config/channels").strip()
MQTT_TOPIC = MQTT_TELEMETRY_TOPIC
APPEND_INTERVAL_SECONDS = float(os.getenv("APPEND_INTERVAL_SECONDS", "5"))
ENABLE_MQTT_INGESTOR = os.getenv("ENABLE_MQTT_INGESTOR", "false").strip().lower() in ("1", "true", "yes")

DIST_DIR = APP_DIR / "dist"
