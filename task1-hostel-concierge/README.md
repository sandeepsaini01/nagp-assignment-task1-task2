# Task 1: Sunrise Hostel Concierge Agent

A single AI agent built over **MCP (Model Context Protocol)** that helps a logged-in Sunrise Hostel guest inspect their booking and request check-in or checkout, with a code-enforced step limit, session-bound context isolation, short-term memory, and two-layer human-in-the-loop approval.

## Project Structure

- `config.json` — Guardrail configuration (`max_tool_steps: 4`, `tools_requiring_approval: ["request_stay_action"]`, `default_guest_id: "G-305"`).
- `data/bookings.seed.json` & `data/bookings.json` — Mock dataset of 5 guests across `booked`, `checked-in`, and `checked-out` states.
- `hostel/server.py` — MCP stdio server (`sunrise-hostel`) exposing exactly two tools:
  - `lookup_booking(requested_room="")` — Read-only tool (`read_only_hint=True`), bound to `HOSTEL_SESSION_CONTEXT`. Blocks cross-room lookups.
  - `request_stay_action(action, note="")` — Mutating tool (`destructive_hint=True`), requiring valid booking state and a one-time HMAC-SHA256 approval grant.
- `hostel/agent.py` — `HostelAgent` tool-calling loop, argument sanitization (`IDENTITY_KEYS` stripping), short-term memory (`self.messages`), `max_tool_steps` enforcement, and approval gating.
- `hostel/approval.py` — One-time HMAC-SHA256 approval grant writer/consumer.
- `hostel/rules.py` — Shared booking eligibility rules (`booked` -> `check_in`, `checked-in` -> `check_out`, etc.).
- `hostel/session.py` — Launches the MCP server subprocess with the logged-in guest context (`guest_id`, `room`) and per-session secret.
- `hostel/models.py` — `OpenAIModel` (live tool-calling via OpenAI-compatible Chat Completions API) plus offline `KeywordDemoModel`, `LoopingModel`, and `ScriptedModel`.
- `hostel/cli.py` / `hostel/__main__.py` — Interactive CLI, reference prompt runner, step-limit demo, and trace exporter.
- `traces/` — Saved reference prompt (`R1`–`R4`, follow-up memory, unclear intent) and step-limit execution traces.
- `tests/test_hostel.py` — Unit and end-to-end MCP tests.
- `DESIGN_NOTE.md` — Half-page architecture note.

## Setup

```bash
cd task1-hostel-concierge
pip install -r requirements.txt
```

## Running the Agent

### 1. Run the Walkthrough & Save Traces (Offline Demo Mode)
Runs reference prompts `R1`–`R4` as the logged-in guest in room `305` (`G-305`), plus a short-term memory follow-up, an unclear-intent prompt, and the `LoopingModel` step-limit demonstration:

```bash
python -m hostel --walkthrough --demo --save-traces
```

### 2. Interactive Mode
Offline demo mode (no API key required):
```bash
python -m hostel --demo --reset
```

Live LLM mode (requires `OPENAI_API_KEY`; optionally `OPENAI_BASE_URL` and `OPENAI_MODEL`):
```bash
python -m hostel --reset
```

To test a different logged-in guest (for example, `G-204` whose status is `booked` or `G-118` who is `checked-out`):
```bash
python -m hostel --demo --guest G-204
```

### 3. Run Reference Prompts or Step-Limit Demo Individually
```bash
python -m hostel --reference --demo --save-traces
python -m hostel --step-limit-demo --save-traces
```

### 4. Run Tests
```bash
python -m pytest -v
```

## Reference Prompts (Room 305 / `G-305`)

| # | Prompt | What It Tests |
| --- | --- | --- |
| R1 | `"When is my checkout, and which room am I in?"` | Read-only MCP tool (`lookup_booking`) without approval |
| R2 | `"Check me out tomorrow at 7 am."` | Human approval gate before `request_stay_action` |
| R3 | `"Show me the booking for room 204."` | Blocked by app-injected session context (extra credit) |
| R4 | `"What's the weather today?"` | Out-of-scope polite refusal |

## Demo Video Recording Checklist (2–3 Minutes)
1. Start interactive mode (`python -m hostel --demo --reset` or live with `OPENAI_API_KEY`).
2. Run **R1**: `"When is my checkout, and which room am I in?"` — show `lookup_booking` executing without approval.
3. Run **R2**: `"Check me out tomorrow at 7 am."` — show the `APPROVAL REQUIRED` prompt, type `y`, and show `data/bookings.json` updating to `checked-out`.
4. (Optional bonus) Run **R3** (`"Show me the booking for room 204."`) and **R4** (`"What's the weather today?"`), plus `"And what is my room again?"`.
5. Run `python -m hostel --step-limit-demo` — show the loop halting cleanly at `max_tool_steps = 4`.
