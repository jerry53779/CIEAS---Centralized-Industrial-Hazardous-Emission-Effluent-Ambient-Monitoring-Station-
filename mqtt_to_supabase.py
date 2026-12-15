import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent / "fact-monitoring-app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from backend.mqtt_ingestor import MqttTelemetryIngestor  # noqa: E402


def main() -> None:
    ingestor = MqttTelemetryIngestor(ingest_telemetry=True, verbose=True)
    ingestor.run_forever()


if __name__ == "__main__":
    main()
