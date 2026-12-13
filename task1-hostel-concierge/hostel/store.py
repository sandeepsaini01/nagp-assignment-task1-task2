import json
from pathlib import Path


def load_bookings(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_bookings(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def find_guest(rows: list[dict], guest_id: str) -> dict | None:
    for row in rows:
        if row.get("id") == guest_id:
            return row
    return None


def public_booking(row: dict) -> dict:
    payload = {
        "name": row["name"],
        "room": str(row["room"]),
        "check_in": row["check_in"],
        "check_out": row["check_out"],
        "status": row["status"],
    }
    if row.get("last_action_note"):
        payload["last_action_note"] = row["last_action_note"]
    return payload
