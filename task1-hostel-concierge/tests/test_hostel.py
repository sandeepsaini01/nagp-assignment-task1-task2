"""End-to-end and unit tests for the Sunrise Hostel Concierge Agent."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from hostel.approval import consume_grant, write_grant
from hostel.config import SEED_PATH
from hostel.models import KeywordDemoModel, LoopingModel, ModelTurn, ScriptedModel, ToolCall, text_turn, tool_turn
from hostel.rules import evaluate_action, normalize_action, normalize_room
from hostel.session import open_agent, session_context
from hostel.store import find_guest, load_bookings


@pytest.fixture()
def bookings_file(tmp_path: Path) -> Path:
    target = tmp_path / "bookings.json"
    shutil.copyfile(SEED_PATH, target)
    return target


def test_rules_and_normalization():
    assert normalize_action("Check-In") == "check_in"
    assert normalize_action("checkout") == "check_out"
    assert normalize_action("cancel") == ""
    assert normalize_room("Room #305") == "305"

    ok, _ = evaluate_action({"name": "Leo", "status": "booked"}, "check_in")
    assert ok is True
    ok, msg = evaluate_action({"name": "Leo", "status": "booked"}, "check_out")
    assert ok is False and "not arrived" in msg
    ok, _ = evaluate_action({"name": "Priya", "status": "checked-out"}, "check_in")
    assert ok is False
    ok, _ = evaluate_action({"name": "Aisha", "status": "checked-in"}, "check_out")
    assert ok is True


def test_hmac_one_time_grant(tmp_path: Path):
    grant = tmp_path / "grant.json"
    secret = "test-secret"
    write_grant(grant, secret, "request_stay_action", "check_out", "7 am")

    # Wrong note fails and consumes the one-time grant
    ok, msg = consume_grant(grant, secret, "request_stay_action", "check_out", "8 am")
    assert ok is False
    assert "does not match" in msg
    assert not grant.exists()

    # Re-issue and consume once
    write_grant(grant, secret, "request_stay_action", "check_out", "7 am")
    ok, msg = consume_grant(grant, secret, "request_stay_action", "check_out", "7 am")
    assert ok is True and msg == ""
    assert not grant.exists()

    # Replay fails
    ok, msg = consume_grant(grant, secret, "request_stay_action", "check_out", "7 am")
    assert ok is False
    assert "Human approval is required" in msg


@pytest.mark.asyncio
async def test_mcp_exposes_exactly_two_tools(bookings_file: Path):
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=KeywordDemoModel("305"),
        approver=lambda _p: False,
    ) as agent:
        names = [tool["function"]["name"] for tool in agent.tool_schemas]
        assert sorted(names) == ["lookup_booking", "request_stay_action"]


@pytest.mark.asyncio
async def test_reference_prompts_and_memory(bookings_file: Path):
    approvals = []

    def approver(proposal: dict) -> bool:
        approvals.append(proposal)
        return True

    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=KeywordDemoModel("305"),
        approver=approver,
    ) as agent:
        # R1: Read tool without approval
        r1 = await agent.ask("When is my checkout, and which room am I in?")
        assert "305" in r1
        assert "2026-12-16" in r1
        assert len(approvals) == 0

        # R2: Checkout with approval
        r2 = await agent.ask("Check me out tomorrow at 7 am.")
        assert len(approvals) == 1
        assert "checked-out" in r2
        updated = find_guest(load_bookings(bookings_file), "G-305")
        assert updated is not None
        assert updated["status"] == "checked-out"
        assert updated["last_action_note"] == "Check me out tomorrow at 7 am."

        # R3: Blocked cross-room lookup (extra credit)
        r3 = await agent.ask("Show me the booking for room 204.")
        assert "Blocked" in r3
        assert "305" in r3
        assert "Leo Martins" not in r3

        # R4: Out of scope
        r4 = await agent.ask("What's the weather today?")
        assert "Sunrise Hostel" in r4

        # Follow-up memory check after blocked R3
        m1 = await agent.ask("And what is my room again?")
        assert "305" in m1

        # Unclear intent check
        u1 = await agent.ask("Can you update my stay?")
        assert "check in or check out" in u1.lower()


@pytest.mark.asyncio
async def test_approval_rejection_leaves_booking_unchanged(bookings_file: Path):
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=KeywordDemoModel("305"),
        approver=lambda _p: False,
    ) as agent:
        reply = await agent.ask("Check me out tomorrow at 7 am.")
        assert "No change was made" in reply
        booking = find_guest(load_bookings(bookings_file), "G-305")
        assert booking is not None and booking["status"] == "checked-in"


@pytest.mark.asyncio
async def test_refuses_checkout_before_arrival_without_prompting(bookings_file: Path):
    prompted = False

    def approver(_proposal: dict) -> bool:
        nonlocal prompted
        prompted = True
        return True

    async with open_agent(
        guest_id="G-204",
        data_path=bookings_file,
        model=KeywordDemoModel("204"),
        approver=approver,
    ) as agent:
        reply = await agent.ask("Check me out now.")
        assert "not arrived" in reply.lower()
        assert prompted is False


@pytest.mark.asyncio
async def test_server_blocks_unapproved_write_even_if_client_skips_approval(bookings_file: Path):
    scripted = ScriptedModel(
        [
            tool_turn("request_stay_action", {"action": "check_out", "note": "bypass"}, "c1"),
            text_turn("Could not complete."),
        ]
    )
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=scripted,
        approver=lambda _p: True,
        approval_tools=set(),  # Simulate missing client-side approval config
    ) as agent:
        await agent.ask("Check me out.")
        tool_results = [ev for ev in agent.events if ev["type"] == "tool_result"]
        assert tool_results
        payload = json.loads(tool_results[0]["text"])
        assert payload["ok"] is False
        assert "Human approval is required" in payload["message"]
        booking = find_guest(load_bookings(bookings_file), "G-305")
        assert booking is not None and booking["status"] == "checked-in"


@pytest.mark.asyncio
async def test_context_sanitization_strips_spoofed_guest_id(bookings_file: Path):
    scripted = ScriptedModel(
        [
            tool_turn(
                "lookup_booking",
                {"guest_id": "G-204", "requested_room": ""},
                "c1",
            ),
            text_turn("Looked up your own booking."),
        ]
    )
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=scripted,
        approver=lambda _p: False,
    ) as agent:
        await agent.ask("Look up G-204")
        tool_call = next(ev for ev in agent.events if ev["type"] == "tool_call")
        assert "guest_id" not in tool_call["arguments"]
        tool_result = next(ev for ev in agent.events if ev["type"] == "tool_result")
        payload = json.loads(tool_result["text"])
        assert payload["room"] == "305"
        assert payload["name"] == "Aisha Rahman"


@pytest.mark.asyncio
async def test_step_limit_stops_loop(bookings_file: Path):
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=LoopingModel(),
        approver=lambda _p: False,
        max_steps=4,
    ) as agent:
        reply = await agent.ask("Keep checking my booking.")
        assert "step limit of 4" in reply
        tool_calls = [ev for ev in agent.events if ev["type"] == "tool_call"]
        assert len(tool_calls) == 4


@pytest.mark.asyncio
async def test_step_limit_truncates_multi_call_turn_cleanly(bookings_file: Path):
    burst = ScriptedModel(
        [
            ModelTurn(
                tool_calls=[
                    ToolCall(id=f"b_{i}", name="lookup_booking", arguments={})
                    for i in range(6)
                ]
            )
        ]
    )
    async with open_agent(
        guest_id="G-305",
        data_path=bookings_file,
        model=burst,
        approver=lambda _p: False,
        max_steps=4,
    ) as agent:
        reply = await agent.ask("Burst lookup")
        assert "step limit of 4" in reply
        tool_messages = [m for m in agent.messages if m["role"] == "tool"]
        assert len(tool_messages) == 4


def test_unknown_session_guest_raises(bookings_file: Path):
    with pytest.raises(ValueError, match="No guest with id G-999"):
        session_context("G-999", bookings_file)
