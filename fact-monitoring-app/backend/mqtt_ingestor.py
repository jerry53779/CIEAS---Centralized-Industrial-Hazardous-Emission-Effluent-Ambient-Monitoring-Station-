import json
import threading
import time
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt
import paho.mqtt.publish as mqtt_publish
import psycopg

from backend.config import (
    APPEND_INTERVAL_SECONDS,
    MQTT_BROKER_IP,
    MQTT_BROKER_PORT,
    MQTT_CONFIG_TOPIC,
    MQTT_TELEMETRY_TOPIC,
    SUPABASE_DB_URL,
)
from backend.db import get_all_tags, init_state_db, sync_channels_from_mqtt

STALE_BOARD_TIMEOUT_SECONDS = 15.0


class MqttTelemetryIngestor:
    """Dual-board MQTT sync + 5-second merged Supabase telemetry ingestor."""

    def __init__(self, ingest_telemetry: bool = True, verbose: bool = False) -> None:
        self.ingest_telemetry = ingest_telemetry
        self.verbose = verbose
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._board_buffers: dict[int, dict[str, Any]] = {}
        self._dirty = False
        self._by_tag: dict[str, dict[str, Any]] = {}
        self._by_board_pin: dict[tuple[int, str], dict[str, Any]] = {}
        self._client: mqtt.Client | None = None
        self._db_conn = None
        self._thread: threading.Thread | None = None
        self.connected = False

    def refresh_config_cache(self, tags: list[dict[str, Any]] | None = None) -> None:
        if tags is None:
            tags = get_all_tags()
        by_tag: dict[str, dict[str, Any]] = {}
        by_bp: dict[tuple[int, str], dict[str, Any]] = {}
        for t in tags:
            if not t.get("is_hardware_live"):
                continue
            tag_name = str(t["tag"]).strip().upper()
            by_tag[tag_name] = t
            if t.get("pin"):
                board = int(t.get("board") or 1)
                pin = str(t["pin"]).strip().upper()
                by_bp[(board, pin)] = t
        with self._lock:
            self._by_tag = by_tag
            self._by_board_pin = by_bp

    def _get_db_conn(self):
        if self._db_conn is None or self._db_conn.closed:
            self._db_conn = psycopg.connect(SUPABASE_DB_URL, autocommit=True, connect_timeout=10)
        return self._db_conn

    def _insert_reading(self, row_params: tuple[Any, ...]) -> None:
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
        if not self.connected:
            if self.verbose:
                print(f"MQTT connect failed with reason_code={reason_code}")
            return

        client.subscribe(MQTT_CONFIG_TOPIC, qos=1)
        if self.ingest_telemetry:
            client.subscribe(MQTT_TELEMETRY_TOPIC, qos=1)
        if self.verbose:
            print(f"Connected to MQTT broker {MQTT_BROKER_IP}:{MQTT_BROKER_PORT}")
            print(f"Subscribed to config: {MQTT_CONFIG_TOPIC}")
            if self.ingest_telemetry:
                print(
                    f"Subscribed to telemetry: {MQTT_TELEMETRY_TOPIC} -> "
                    f"appending merged rows to Supabase every {APPEND_INTERVAL_SECONDS:g}s"
                )

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None):
        self.connected = False

    def _handle_config_sync(self, raw_text: str) -> None:
        data = json.loads(raw_text)
        if not isinstance(data, dict):
            return
        if str(data.get("source") or "").strip().lower() == "cieas":
            return
        channels = data.get("channels")
        if not isinstance(channels, list):
            return
        updated_live = sync_channels_from_mqtt(channels)
        self.refresh_config_cache(updated_live)
        if self.verbose:
            now_str = datetime.now().astimezone().isoformat(timespec="seconds")
            print(f"[{now_str}] Config sync from {data.get('source', 'external')} | {len(updated_live)} live channels")

    def _resolve_channel(self, tag_name: str, board_id: int, entry: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        pin = str(entry.get("pin") or "").strip().upper()
        with self._lock:
            if pin and (board_id, pin) in self._by_board_pin:
                cfg = self._by_board_pin[(board_id, pin)]
                return str(cfg["tag"]).upper(), cfg
            cfg = self._by_tag.get(tag_name.upper())
            if cfg:
                return str(cfg["tag"]).upper(), cfg
        return tag_name.upper(), None

    @staticmethod
    def _rescale_value(entry: dict[str, Any], cfg: dict[str, Any] | None) -> float | None:
        ma_val = entry.get("ma")
        if cfg is not None and ma_val is not None:
            try:
                ma = float(ma_val)
                if ma >= 3.80:
                    lrv = float(cfg["lrv"]) if cfg.get("lrv") is not None else 0.0
                    urv = float(cfg["urv"]) if cfg.get("urv") is not None else 100.0
                    scaled = lrv + ((ma - 4.0) / 16.0) * (urv - lrv)
                    low_bound, high_bound = min(lrv, urv), max(lrv, urv)
                    return round(max(low_bound, min(high_bound, scaled)), 2)
            except (TypeError, ValueError):
                pass
        raw_val = entry.get("value")
        return round(float(raw_val), 2) if raw_val is not None else None

    def _handle_telemetry(self, topic: str, raw_text: str) -> None:
        data = json.loads(raw_text)
        if not isinstance(data, dict):
            return
        raw_channels = data.get("channels")
        if not isinstance(raw_channels, dict):
            return

        board_raw = data.get("board")
        board_id = int(board_raw) if board_raw is not None else (2 if "uc2" in topic.lower() else 1)

        resolved_channels: dict[str, dict[str, Any]] = {}
        summary_parts: list[str] = []
        for raw_tag, entry in raw_channels.items():
            if not isinstance(entry, dict):
                continue
            canon_tag, cfg = self._resolve_channel(str(raw_tag), board_id, entry)
            val = self._rescale_value(entry, cfg)
            resolved_channels[canon_tag] = {
                "board": board_id,
                "pin": entry.get("pin") or (cfg.get("pin") if cfg else None),
                "raw": entry.get("raw"),
                "ma": entry.get("ma"),
                "value": val,
                "fault": bool(entry.get("fault", False)),
            }
            summary_parts.append(f"{canon_tag}={val}")

        with self._lock:
            self._board_buffers[board_id] = {
                "board": board_id,
                "ip": data.get("ip") or "192.168.1.50",
                "topic": topic,
                "updated_at": time.monotonic(),
                "channels": resolved_channels,
            }
            self._dirty = True

        if self.verbose:
            now_str = datetime.now().astimezone().isoformat(timespec="seconds")
            print(f"[{now_str}] Read MQTT (Board {board_id}) | {' '.join(summary_parts)}")

    def _on_message(self, client, userdata, msg):
        raw_text = msg.payload.decode("utf-8", errors="replace")
        try:
            if msg.topic == MQTT_CONFIG_TOPIC:
                self._handle_config_sync(raw_text)
            elif self.ingest_telemetry:
                self._handle_telemetry(msg.topic, raw_text)
        except Exception as exc:
            if self.verbose:
                now_str = datetime.now().astimezone().isoformat(timespec="seconds")
                print(f"[{now_str}] MQTT handler error ({msg.topic}): {exc}")

    def _build_merged_row(self) -> tuple[tuple[Any, ...], str] | None:
        now_mono = time.monotonic()
        with self._lock:
            if not self._dirty:
                return None
            # Prune stale boards (>15s without data)
            stale_ids = [
                bid for bid, buf in self._board_buffers.items()
                if (now_mono - buf["updated_at"]) > STALE_BOARD_TIMEOUT_SECONDS
            ]
            for bid in stale_ids:
                del self._board_buffers[bid]

            if not self._board_buffers:
                self._dirty = False
                return None

            merged_channels: dict[str, dict[str, Any]] = {}
            board_ips: dict[str, str] = {}
            primary_ip = None
            primary_topic = None
            for bid in sorted(self._board_buffers):
                buf = self._board_buffers[bid]
                board_ips[str(bid)] = buf["ip"]
                if bid == 1 or primary_ip is None:
                    primary_ip = buf["ip"]
                    primary_topic = buf["topic"]
                merged_channels.update(buf["channels"])

            self._dirty = False

        now_local = datetime.now().astimezone()
        now_utc = datetime.now(timezone.utc)

        c1 = merged_channels.get("AT2608", {})
        c2 = merged_channels.get("AT2605", {})
        c3 = merged_channels.get("AT2126", {})
        c4 = merged_channels.get("HC901G", {})

        raw_payload = json.dumps({
            "ip": primary_ip,
            "boards": board_ips,
            "channels": merged_channels,
        })

        params = (
            now_local,
            now_utc,
            primary_topic or MQTT_TELEMETRY_TOPIC,
            primary_ip,
            c1.get("raw"), c1.get("ma"), c1.get("value"), bool(c1.get("fault", False)),
            c2.get("raw"), c2.get("ma"), c2.get("value"), bool(c2.get("fault", False)),
            c3.get("raw"), c3.get("ma"), c3.get("value"), bool(c3.get("fault", False)),
            c4.get("raw"), c4.get("ma"), c4.get("value"), bool(c4.get("fault", False)),
            raw_payload,
        )
        summary = " ".join(f"{k}={v.get('value')}" for k, v in merged_channels.items())
        return params, summary

    def _flush_loop(self) -> None:
        while not self._stop.wait(APPEND_INTERVAL_SECONDS):
            built = self._build_merged_row()
            if built is None or not SUPABASE_DB_URL:
                continue
            params, summary = built
            now_local = datetime.now().astimezone()
            try:
                self._insert_reading(params)
                if self.verbose:
                    print(f"[{now_local.isoformat(timespec='seconds')}] Saved to Supabase | {summary}")
            except Exception as exc:
                if self.verbose:
                    print(f"[{now_local.isoformat(timespec='seconds')}] DB error: {exc}")

    def publish_config(self, payload: dict[str, Any]) -> bool:
        body = json.dumps(payload)
        if self._client is not None and self.connected:
            info = self._client.publish(MQTT_CONFIG_TOPIC, body, qos=1, retain=True)
            return info.rc == mqtt.MQTT_ERR_SUCCESS
        try:
            mqtt_publish.single(
                MQTT_CONFIG_TOPIC,
                payload=body,
                qos=1,
                retain=True,
                hostname=MQTT_BROKER_IP,
                port=MQTT_BROKER_PORT,
            )
            return True
        except Exception:
            return False

    def _create_client(self) -> mqtt.Client:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        return client

    def start(self) -> None:
        self.refresh_config_cache()
        self._client = self._create_client()
        try:
            self._client.connect_async(MQTT_BROKER_IP, MQTT_BROKER_PORT, keepalive=60)
            self._client.loop_start()
        except Exception:
            pass
        if self.ingest_telemetry:
            self._thread = threading.Thread(target=self._flush_loop, daemon=True)
            self._thread.start()

    def run_forever(self) -> None:
        """Blocking runner used by standalone mqtt_to_supabase.py CLI."""
        init_state_db()
        self.refresh_config_cache()
        self._client = self._create_client()
        try:
            while not self._stop.is_set():
                try:
                    self._client.connect(MQTT_BROKER_IP, MQTT_BROKER_PORT, keepalive=60)
                    break
                except (TimeoutError, OSError) as exc:
                    if self.verbose:
                        print(f"Cannot reach MQTT broker {MQTT_BROKER_IP}:{MQTT_BROKER_PORT} ({exc}); retrying in 5s...")
                    self._stop.wait(5)

            if not self._stop.is_set():
                self._client.loop_start()
                if self.ingest_telemetry:
                    self._flush_loop()
                else:
                    while not self._stop.wait(1):
                        pass
        except KeyboardInterrupt:
            if self.verbose:
                print("\nStopped.")
        finally:
            self.stop()

    def stop(self) -> None:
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
