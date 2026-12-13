"""Booking rules shared by the approval preview and the MCP server."""


def normalize_action(value: str) -> str:
    key = str(value).strip().lower().replace("-", " ").replace("_", " ")
    key = " ".join(key.split())
    aliases = {
        "check in": "check_in",
        "checkin": "check_in",
        "check out": "check_out",
        "checkout": "check_out",
    }
    return aliases.get(key, "")


def normalize_room(value: str) -> str:
    text = str(value).strip()
    digits = "".join(character for character in text if character.isdigit())
    return digits or text


def evaluate_action(booking: dict, action: str) -> tuple[bool, str]:
    status = booking.get("status")
    name = booking.get("name", "this guest")
    if action == "check_in" and status == "booked":
        return True, f"Check-in is allowed. {name} has a booking and has not arrived yet."
    if action == "check_out" and status == "checked-in":
        return True, f"Checkout is allowed. {name} is currently checked in."
    if action == "check_out" and status == "booked":
        return (
            False,
            f"Checkout is refused. {name} has not arrived yet, so there is no stay to close.",
        )
    if action == "check_in" and status == "checked-in":
        return False, f"Check-in is refused. {name} is already checked in."
    if status == "checked-out":
        return (
            False,
            f"That action is refused. {name} is already checked out, so this stay is closed.",
        )
    return False, "That action does not fit the current booking."
