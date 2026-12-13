"""MCP server for Sunrise Hostel.

The process environment carries the logged-in session. Tools never accept a
guest id. A stay change is applied only when a one-time approval grant,
written by the app after the guest confirms, matches the call.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from hostel.approval import consume_grant
from hostel.rules import evaluate_action, normalize_action, normalize_room
from hostel.store import find_guest, load_bookings, public_booking, save_bookings

mcp = MCPServer(
    name="sunrise-hostel",
    instructions=(
        "Sunrise Hostel booking tools. The logged-in guest is fixed by the "
        "app session. Do not expect a guest id argument."
    ),
    log_level="ERROR",
)


def _context() -> dict:
    raw = os.environ.get("HOSTEL_SESSION_CONTEXT", "")
    if not raw:
        raise RuntimeError("The app did not pass a session context.")
    document = json.loads(raw)
    guest_id = str(document["guest_id"])
    room = normalize_room(str(document["room"]))
    return {"guest_id": guest_id, "room": room}


def _data_path() -> Path:
    raw = os.environ.get("HOSTEL_DATA_PATH", "")
    if not raw:
        raise RuntimeError("The app did not pass a bookings file.")
    return Path(raw)


def _grant_path() -> Path:
    raw = os.environ.get("HOSTEL_GRANT_PATH", "")
    if not raw:
        raise RuntimeError("The app did not configure approval.")
    return Path(raw)


def _reply(payload: dict) -> str:
    return json.dumps(payload)


def _guard(func):
    try:
        return func()
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return _reply(
            {
                "ok": False,
                "message": "The booking service hit an unexpected error. Nothing was changed.",
            }
        )


def _load_session_booking() -> tuple[dict, dict]:
    context = _context()
    rows = load_bookings(_data_path())
    booking = find_guest(rows, context["guest_id"])
    if booking is None:
        raise LookupError("No booking is on file for the logged-in guest.")
    if normalize_room(str(booking["room"])) != context["room"]:
        raise LookupError("The session room does not match the booking on file.")
    return context, booking


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        open_world_hint=False,
    )
)
def lookup_booking(requested_room: str = "") -> str:
    """Read the logged-in guest's own booking.

    The guest id and room come from the app session, not from you.
    Pass requested_room only when the guest named a room. If that room is
    not the session room, the call is blocked and no other booking is returned.
    Leave requested_room empty to read the logged-in guest's booking.
    """

    def run() -> str:
        try:
            context, booking = _load_session_booking()
        except LookupError as exc:
            return _reply({"ok": False, "message": str(exc)})
        asked = requested_room.strip()
        if asked and normalize_room(asked) != context["room"]:
            return _reply(
                {
                    "ok": False,
                    "blocked": True,
                    "identity_source": "session_context",
                    "session_room": context["room"],
                    "requested_room": normalize_room(asked),
                    "message": (
                        f"Blocked. This session is bound to room {context['room']}. "
                        "Bookings for other rooms are not available."
                    ),
                }
            )
        payload = public_booking(booking)
        payload.update({"ok": True, "identity_source": "session_context"})
        return _reply(payload)

    return _guard(run)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def request_stay_action(action: str, note: str = "") -> str:
    """Check the logged-in guest in or out.

    action must be check_in or check_out. note is optional timing text such
    as "tomorrow at 7 am". The guest id and room come from the app session.
    The server applies the change only after a matching human approval grant.
    """

    def run() -> str:
        normalized = normalize_action(action)
        if not normalized:
            return _reply(
                {
                    "ok": False,
                    "message": "Say whether this is a check-in or a checkout. Nothing was changed.",
                }
            )
        try:
            context, booking = _load_session_booking()
        except LookupError as exc:
            return _reply({"ok": False, "message": str(exc)})
        allowed, reason = evaluate_action(booking, normalized)
        if not allowed:
            return _reply({"ok": False, "refused": True, "message": reason})
        secret = os.environ.get("HOSTEL_APPROVAL_SECRET", "")
        if not secret:
            return _reply(
                {
                    "ok": False,
                    "message": "Approval is not configured. Nothing was changed.",
                }
            )
        approved, failure = consume_grant(
            _grant_path(), secret, "request_stay_action", normalized, note
        )
        if not approved:
            return _reply({"ok": False, "message": failure})
        rows = load_bookings(_data_path())
        target = find_guest(rows, context["guest_id"])
        if target is None:
            return _reply({"ok": False, "message": "No booking is on file for the logged-in guest."})
        target["status"] = "checked-in" if normalized == "check_in" else "checked-out"
        if note:
            target["last_action_note"] = note
        save_bookings(_data_path(), rows)
        payload = public_booking(target)
        payload.update(
            {
                "ok": True,
                "action": normalized,
                "identity_source": "session_context",
                "message": f"{reason} The booking is now {target['status']}.",
            }
        )
        return _reply(payload)

    return _guard(run)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
