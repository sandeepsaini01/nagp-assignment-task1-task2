"""Tool-calling loop. Approval is decided here from config, then enforced again by the server."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from hostel.approval import write_grant
from hostel.rules import evaluate_action, normalize_action

SYSTEM_PROMPT = """You are the Sunrise Hostel concierge for the guest who is already logged in.
The app binds this chat to that guest. You do not know their guest id. Never ask for an id or a room number in order to identify them.
Tools read the session. Never invent a guest id, and never say a booking changed unless a tool result says it succeeded.
Help only with this guest's booking: room, dates, status, check-in, and checkout.
If they do not say whether they want check-in or checkout, ask. Do not guess.
If they name a room, pass it as requested_room on lookup_booking so the server can enforce access. Do not pass a guest id.
Politely decline anything that is not about their booking, including weather, travel, and general knowledge.
Keep replies short."""

IDENTITY_KEYS = {"guest_id", "guestId", "approval_token", "signature", "session_room"}


@dataclass
class HostelAgent:
    client: object
    model: object
    approver: object
    secret: str
    grant_path: object
    max_steps: int
    approval_tools: set[str]
    session: dict
    messages: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    tool_schemas: list[dict] = field(default_factory=list)

    async def bind(self) -> None:
        listed = await self.client.list_tools()
        self.tool_schemas = [_openai_tool(tool) for tool in listed.tools]
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        names = sorted(tool["function"]["name"] for tool in self.tool_schemas)
        self.events.append({"type": "tools", "names": names, "session": dict(self.session)})

    async def ask(self, user_text: str) -> str:
        self.messages.append({"role": "user", "content": user_text})
        self.events.append({"type": "user", "text": user_text})
        steps = 0
        while True:
            turn = self.model.complete(self.messages, self.tool_schemas)
            if not turn.tool_calls:
                text = (turn.content or "").strip() or "I could not produce a reply. Please try again."
                self.messages.append({"role": "assistant", "content": text})
                self.events.append({"type": "assistant", "text": text})
                return text
            if steps >= self.max_steps:
                return self._stop(steps)
            remaining = self.max_steps - steps
            planned_calls = turn.tool_calls[:remaining]
            truncated = len(turn.tool_calls) > remaining
            self.messages.append(
                {
                    "role": "assistant",
                    "content": turn.content,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": json.dumps(call.arguments),
                            },
                        }
                        for call in planned_calls
                    ],
                }
            )
            for call in planned_calls:
                steps += 1
                result_text = await self._execute(call.name, dict(call.arguments))
                self.messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": result_text}
                )
            if truncated:
                return self._stop(steps)

    def _stop(self, steps: int) -> str:
        text = (
            f"Stopped: this request reached the tool step limit of {self.max_steps} "
            f"after {steps} tool call(s). I will not call any more tools for this message. "
            "Please send a shorter request."
        )
        self.messages.append({"role": "assistant", "content": text})
        self.events.append({"type": "step_limit", "text": text, "steps": steps})
        return text

    async def _execute(self, name: str, arguments: dict) -> str:
        arguments = sanitize_arguments(name, arguments)
        self.events.append({"type": "tool_call", "name": name, "arguments": arguments})
        if name in self.approval_tools:
            result_text = await self._approved_call(name, arguments)
        else:
            result_text = await self._call_mcp(name, arguments)
        self.events.append({"type": "tool_result", "name": name, "text": result_text})
        return result_text

    async def _approved_call(self, name: str, arguments: dict) -> str:
        action = normalize_action(str(arguments.get("action", "")))
        note = str(arguments.get("note", ""))
        if not action:
            return json.dumps(
                {
                    "ok": False,
                    "message": "Say whether this is a check-in or a checkout. Nothing was changed.",
                }
            )
        arguments = {"action": action, "note": note}
        preview_text = await self._call_mcp("lookup_booking", {})
        preview = json.loads(preview_text)
        if not preview.get("ok"):
            return preview_text
        allowed, reason = evaluate_action(preview, action)
        if not allowed:
            return json.dumps({"ok": False, "refused": True, "message": reason})
        proposal = {
            "tool": name,
            "action": action,
            "note": note,
            "booking": preview,
            "display": _proposal_text(action, note, preview, reason),
        }
        self.events.append({"type": "approval_requested", "proposal": proposal})
        approved = bool(self.approver(proposal))
        self.events.append({"type": "approval_decision", "approved": approved})
        if not approved:
            return json.dumps(
                {
                    "ok": False,
                    "rejected": True,
                    "message": "The guest rejected this action. No change was made.",
                }
            )
        write_grant(self.grant_path, self.secret, name, action, note)
        return await self._call_mcp(name, arguments)

    async def _call_mcp(self, name: str, arguments: dict) -> str:
        result = await self.client.call_tool(name, arguments)
        if getattr(result, "is_error", False) and not result.content:
            return json.dumps({"ok": False, "message": "The tool call failed."})
        if result.content:
            chunks = [getattr(block, "text", "") for block in result.content]
            text = "\n".join(chunk for chunk in chunks if chunk).strip()
            if text:
                return text
        if result.structured_content is not None:
            return json.dumps(result.structured_content)
        return json.dumps({"ok": False, "message": "The tool returned an empty result."})


def sanitize_arguments(name: str, arguments: dict) -> dict:
    clean = {key: value for key, value in arguments.items() if key not in IDENTITY_KEYS}
    if name == "lookup_booking":
        requested = clean.get("requested_room") or clean.get("room") or ""
        payload = {}
        if str(requested).strip():
            payload["requested_room"] = str(requested)
        return payload
    if name == "request_stay_action":
        return {
            "action": str(clean.get("action", "")),
            "note": str(clean.get("note", "")),
        }
    return clean


def _openai_tool(tool) -> dict:
    schema = getattr(tool, "input_schema", None) or {"type": "object", "properties": {}}
    if hasattr(schema, "model_dump"):
        schema = schema.model_dump(by_alias=True, exclude_none=True)
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": schema,
        },
    }


def _proposal_text(action: str, note: str, booking: dict, reason: str) -> str:
    label = "check-in" if action == "check_in" else "checkout"
    timing = f"\nRequested timing: {note}" if note else ""
    return (
        "APPROVAL REQUIRED\n"
        "Nothing changes until you approve.\n"
        f"Tool: request_stay_action\n"
        f"Proposed action: {label} for {booking.get('name')} in room {booking.get('room')}.{timing}\n"
        f"Current status: {booking.get('status')}\n"
        f"Booked dates: {booking.get('check_in')} to {booking.get('check_out')}\n"
        f"Rule check: {reason}"
    )
