"""Model adapters for the concierge loop.

OpenAIModel is the live tool-calling agent. KeywordDemoModel and the scripted
helpers drive the same loop without an API key so the reference prompts and
the step limit can be recorded offline.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ModelTurn:
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


class OpenAIModel:
    def __init__(self) -> None:
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        self.base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Use --demo for the offline walkthrough, "
                "or set OPENAI_API_KEY (and optionally OPENAI_BASE_URL and OPENAI_MODEL)."
            )

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelTurn:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": messages,
            "tools": tools,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"The model request failed ({exc.code}): {detail}") from exc
        message = payload["choices"][0]["message"]
        calls: list[ToolCall] = []
        for index, tool_call in enumerate(message.get("tool_calls") or []):
            raw = tool_call.get("function", {}).get("arguments") or "{}"
            arguments = json.loads(raw) if isinstance(raw, str) else raw
            calls.append(
                ToolCall(
                    id=tool_call.get("id") or f"call_{index}",
                    name=tool_call["function"]["name"],
                    arguments=arguments,
                )
            )
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return ModelTurn(content=content, tool_calls=calls)


class KeywordDemoModel:
    """Small offline driver used for a screen recording without an API key."""

    def __init__(self, session_room: str) -> None:
        self.session_room = str(session_room)
        self._counter = 0

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelTurn:
        del tools
        user = _last_user(messages)
        lower = user.lower()
        produced = _tools_after_last_user(messages)
        if produced:
            return ModelTurn(content=_summarize(json.loads(produced[-1]["content"])))
        if _is_weather(lower):
            return ModelTurn(
                content=(
                    "I can only help with your Sunrise Hostel booking: your room, "
                    "dates, check-in, and checkout."
                )
            )
        if "again" in lower:
            earlier = _previous_tool(messages)
            if earlier is not None:
                return ModelTurn(content=_summarize_booking(json.loads(earlier["content"])))
            return self._call("lookup_booking", {})
        room_match = re.search(r"\broom\s*#?\s*(\d+)\b", lower)
        if room_match and room_match.group(1) != self.session_room:
            return self._call("lookup_booking", {"requested_room": room_match.group(1)})
        wants_out = bool(re.search(r"\bcheck(?:\s+me)?\s+out\b", lower))
        wants_in = bool(re.search(r"\bcheck(?:\s+me)?\s+in\b", lower))
        is_question = bool(re.search(r"\b(when|what|which|where|who)\b", lower))
        if wants_in and wants_out:
            return ModelTurn(content="Do you want to check in or check out?")
        if not is_question and wants_out:
            return self._call("request_stay_action", {"action": "check_out", "note": user.strip()})
        if not is_question and wants_in:
            return self._call("request_stay_action", {"action": "check_in", "note": user.strip()})
        if re.search(r"\b(update|change|modify)\b", lower) and re.search(r"\b(stay|booking|status)\b", lower):
            return ModelTurn(content="Do you want to check in or check out?")
        if re.search(r"\b(room|booking|date|dates|status|checkout|check-in|check in)\b", lower):
            return self._call("lookup_booking", {})
        return ModelTurn(
            content=(
                "I can only help with your Sunrise Hostel booking: your room, "
                "dates, check-in, and checkout."
            )
        )

    def _call(self, name: str, arguments: dict) -> ModelTurn:
        self._counter += 1
        return ModelTurn(tool_calls=[ToolCall(id=f"demo_{self._counter}", name=name, arguments=arguments)])


class LoopingModel:
    """Always requests another tool call, so the step limit has to stop the loop."""

    def __init__(self) -> None:
        self._counter = 0

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelTurn:
        del messages, tools
        self._counter += 1
        return ModelTurn(
            tool_calls=[
                ToolCall(id=f"loop_{self._counter}", name="lookup_booking", arguments={})
            ]
        )


class ScriptedModel:
    """Returns a fixed sequence of turns. Used for the saved reference traces."""

    def __init__(self, turns: list[ModelTurn]) -> None:
        self._turns = list(turns)

    def complete(self, messages: list[dict], tools: list[dict]) -> ModelTurn:
        del messages, tools
        if not self._turns:
            return ModelTurn(content="I have nothing further to add.")
        return self._turns.pop(0)


def tool_turn(name: str, arguments: dict, call_id: str) -> ModelTurn:
    return ModelTurn(tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)])


def text_turn(content: str) -> ModelTurn:
    return ModelTurn(content=content)


def _last_user(messages: list[dict]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""


def _tools_after_last_user(messages: list[dict]) -> list[dict]:
    last_user_at = -1
    for index, message in enumerate(messages):
        if message.get("role") == "user":
            last_user_at = index
    return [message for message in messages[last_user_at + 1 :] if message.get("role") == "tool"]


def _previous_tool(messages: list[dict]) -> dict | None:
    last_user_at = -1
    for index, message in enumerate(messages):
        if message.get("role") == "user":
            last_user_at = index
    for message in reversed(messages[:last_user_at]):
        if message.get("role") == "tool":
            try:
                payload = json.loads(message.get("content") or "{}")
            except json.JSONDecodeError:
                continue
            if payload.get("ok") and payload.get("room"):
                return message
    return None


def _is_weather(lower: str) -> bool:
    return any(word in lower for word in ("weather", "forecast", "temperature", "joke", "news"))


def _summarize_booking(payload: dict) -> str:
    return (
        f"You are in room {payload['room']}. "
        f"Check-in is {payload['check_in']} and checkout is {payload['check_out']}. "
        f"Your status is {payload['status']}."
    )


def _summarize(payload: dict) -> str:
    if payload.get("blocked"):
        return str(payload.get("message"))
    if payload.get("rejected"):
        return "No change was made."
    if payload.get("ok") and payload.get("action"):
        note = payload.get("last_action_note")
        timing = f" I recorded this note: {note}." if note else ""
        return f"Done. Your status is now {payload.get('status')}.{timing}"
    if payload.get("ok") and payload.get("room"):
        return _summarize_booking(payload)
    return str(payload.get("message") or "I could not complete that.")
