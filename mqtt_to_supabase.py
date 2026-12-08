import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
import paho.mqtt.client as mqtt
import psycopg

load_dotenv(dotenv_path=Path(__file__).with_name(".env"))


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


BROKER_IP = require_env("MQTT_BROKER_IP")
BROKER_PORT = int(os.getenv("MQTT_BROKER_PORT", "1883"))
TOPIC = require_env("MQTT_TOPIC")
DATABASE_URL = require_env("SUPABASE_DB_URL")
APPEND_INTERVAL_SECONDS = float(os.getenv("APPEND_INTERVAL_SECONDS", "5"))

db_conn = None
latest_lock = threading.Lock()
latest_reading = None  # tuple: (params, summary_text)


def get_db_conn():
    global db_conn
    if db_conn is None or db_conn.closed:
        db_conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=10)
    return db_conn


def insert_reading(row_params):
    global db_conn
    sql = """
        INSERT INTO public.telemetry_readings (
            received_at_local, received_at_utc, mqtt_topic, device_ip,
            at2608_raw, at2608_ma, at2608_val, at2608_fault,
            at2605_raw, at2605_ma, at2605_val, at2605_fault,
            at2126_raw, at2126_ma, at2126_val, at2126_fault,
            hc901g_raw, hc901g_ma, hc901g_val, hc901g_fault,
            raw_payload
        )
        VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s::jsonb
        )
    """
    for attempt in range(2):
        try:
            conn = get_db_conn()
            conn.execute(sql, row_params)
            return
        except Exception:
            if db_conn is not None and not db_conn.closed:
                try:
                    db_conn.close()
                except Exception:
                    pass
            db_conn = None
            if attempt == 1:
                raise
            time.sleep(5)


def on_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code == 0:
        print(f"Connected to MQTT broker {BROKER_IP}:{BROKER_PORT}")
        client.subscribe(TOPIC, qos=1)
        print(
            f"Subscribed to {TOPIC} -> reading live, "
            f"appending to Supabase every {APPEND_INTERVAL_SECONDS:g}s"
        )
    else:
        print(f"MQTT connect failed with reason_code={reason_code}")


def on_message(client, userdata, msg):
    global latest_reading
    raw_text = msg.payload.decode("utf-8", errors="replace")
    now_local = datetime.now().astimezone()
    now_utc = datetime.now(timezone.utc)

    try:
        data = json.loads(raw_text)
        ch = data.get("channels", {})
        c1 = ch.get("AT2608", {})
        c2 = ch.get("AT2605", {})
        c3 = ch.get("AT2126", {})
        c4 = ch.get("HC901G", {})

        params = (
            now_local,
            now_utc,
            msg.topic,
            data.get("ip"),
            c1.get("raw"), c1.get("ma"), c1.get("value"), bool(c1.get("fault", False)),
            c2.get("raw"), c2.get("ma"), c2.get("value"), bool(c2.get("fault", False)),
            c3.get("raw"), c3.get("ma"), c3.get("value"), bool(c3.get("fault", False)),
            c4.get("raw"), c4.get("ma"), c4.get("value"), bool(c4.get("fault", False)),
            raw_text,
        )
        summary = (
            f"AT2608={c1.get('value')} AT2605={c2.get('value')} "
            f"AT2126={c3.get('value')} HC901G={c4.get('value')}"
        )

        with latest_lock:
            latest_reading = (params, summary)

        print(f"[{now_local.isoformat(timespec='seconds')}] Read MQTT | {summary}")
    except Exception as exc:
        print(f"[{now_local.isoformat(timespec='seconds')}] Parse error: {exc}")


def flush_latest_loop(stop_event: threading.Event):
    global latest_reading
    while not stop_event.wait(APPEND_INTERVAL_SECONDS):
        with latest_lock:
            item = latest_reading
            latest_reading = None

        if item is None:
            continue

        params, summary = item
        now_local = datetime.now().astimezone()
        try:
            insert_reading(params)
            print(f"[{now_local.isoformat(timespec='seconds')}] Saved to Supabase | {summary}")
        except Exception as exc:
            print(f"[{now_local.isoformat(timespec='seconds')}] DB error: {exc}")


def main():
    stop_event = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=10)

    try:
        while not stop_event.is_set():
            try:
                client.connect(BROKER_IP, BROKER_PORT, keepalive=60)
                break
            except (TimeoutError, OSError) as exc:
                print(
                    f"Cannot reach MQTT broker {BROKER_IP}:{BROKER_PORT} ({exc}); "
                    "retrying in 5s..."
                )
                stop_event.wait(5)

        if not stop_event.is_set():
            client.loop_start()
            flush_latest_loop(stop_event)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        stop_event.set()
        client.loop_stop()
        client.disconnect()
        if db_conn is not None and not db_conn.closed:
            db_conn.close()


if __name__ == "__main__":
    main()
