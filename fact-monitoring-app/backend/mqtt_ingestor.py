import json
import threading
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import psycopg

from backend.config import (
    APPEND_INTERVAL_SECONDS,
    MQTT_BROKER_IP,
    MQTT_BROKER_PORT,
    MQTT_TOPIC,
    SUPABASE_DB_URL,
)


class MqttTelemetryIngestor:
    """Optional background MQTT listener that reads live and appends to Supabase every 5 seconds."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest_params = None
        self._client = None
        self._db_conn = None
        self._thread = None
        self.connected = False

    def _get_db_conn(self):
        if self._db_conn is None or self._db_conn.closed:
            self._db_conn = psycopg.connect(SUPABASE_DB_URL, autocommit=True, connect_timeout=10)
        return self._db_conn

    def _insert_reading(self, row_params):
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
                self._get_db_conn().execute(sql, row_params)
                return
            except Exception:
                if self._db_conn is not None and not self._db_conn.closed:
                    try:
                        self._db_conn.close()
                    except Exception:
                        pass
                self._db_conn = None
                if attempt == 1:
                    raise
                time.sleep(5)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        self.connected = reason_code == 0
        if self.connected:
            client.subscribe(MQTT_TOPIC, qos=1)

    def _on_message(self, client, userdata, msg):
        raw_text = msg.payload.decode("utf-8", errors="replace")
        now_local = datetime.now().astimezone()
        now_utc = datetime.now(timezone.utc)
        try:
            data = json.loads(raw_text)
            ch = data.get("channels", {})
            c1, c2, c3, c4 = ch.get("AT2608", {}), ch.get("AT2605", {}), ch.get("AT2126", {}), ch.get("HC901G", {})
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
            with self._lock:
                self._latest_params = params
        except Exception:
            pass

    def _flush_loop(self):
        while not self._stop.wait(APPEND_INTERVAL_SECONDS):
            with self._lock:
                params = self._latest_params
                self._latest_params = None
            if params is not None and SUPABASE_DB_URL:
                try:
                    self._insert_reading(params)
                except Exception:
                    pass

    def start(self):
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=10)
        try:
            self._client.connect_async(MQTT_BROKER_IP, MQTT_BROKER_PORT, keepalive=60)
            self._client.loop_start()
        except Exception:
            pass
        self._thread = threading.Thread(target=self._flush_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
        if self._db_conn is not None and not self._db_conn.closed:
            try:
                self._db_conn.close()
            except Exception:
                pass
