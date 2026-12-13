import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
SEED_PATH = ROOT / "data" / "bookings.seed.json"
DATA_PATH = ROOT / "data" / "bookings.json"
TRACE_DIR = ROOT / "traces"


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
