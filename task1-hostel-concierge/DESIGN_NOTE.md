# Design Note: Sunrise Hostel Concierge Agent

## Why This Is an Agent and Not a Chatbot

A plain chatbot takes a user prompt, calls a language model once, and returns text from the model's parametric memory. Here, the model is embedded inside an observe–decide–act loop (`HostelAgent.ask` in `hostel/agent.py`) connected to external tools exposed over the Model Context Protocol (MCP) in `hostel/server.py`. On each user turn, the agent discovers live tool schemas from the MCP server, decides whether to answer directly (such as declining out-of-scope weather requests or recalling prior session turns from `self.messages`), asks a clarifying question when intent is ambiguous, or invokes a tool (`lookup_booking` or `request_stay_action`). Tool outputs are appended back into the conversation history (`role: "tool"`) so the model reasons over real, up-to-date booking state before producing its final response. Crucially, the guest identity (`guest_id` and `room`) is injected from the application session (`HOSTEL_SESSION_CONTEXT` in `hostel/session.py`), not trusted from user text or model arguments—any attempt to query another room is blocked at the tool boundary.

## Where the Loop Runs

The tool-calling loop runs in the Python client process inside `HostelAgent.ask` (`hostel/agent.py`). On every iteration of `while True`:
1. It sends the accumulated session history `self.messages` (system prompt, user turns, assistant tool calls, and tool results—providing short-term memory for follow-ups) and MCP tool schemas to `self.model.complete(...)`.
2. If the model returns no `tool_calls`, the assistant text is recorded and returned to the caller.
3. Before executing tool calls, the loop checks `steps >= self.max_steps` (configured via `max_tool_steps: 4` in `config.json`). If the limit is reached—or if a single turn attempts more calls than the remaining budget—execution halts cleanly via `HostelAgent._stop(steps)` with an explicit stop message, preventing runaway tool loops.
4. Otherwise, each tool call is sanitized (`sanitize_arguments`, which strips spoofed identity keys such as `guest_id`, `approval_token`, `signature`, and `session_room`), dispatched over MCP stdio (`Client` -> `hostel.server`), and fed back to the model on the next iteration.

## How Human Approval Is Enforced in Code

Approval is enforced at **two independent code layers**, rather than relying on the system prompt:
1. **Client-side gate (`config.json` + `hostel/agent.py`)**: `config.json` declares `"tools_requiring_approval": ["request_stay_action"]`. When `HostelAgent._execute` sees a tool in `self.approval_tools`, it routes through `_approved_call`, first validates booking eligibility via `lookup_booking` and `evaluate_action` (`hostel/rules.py`) so impossible actions (like checking out before arrival) are refused immediately, and then pauses to invoke `self.approver(proposal)` with the exact proposed action, room, dates, and timing note. If the human rejects, `request_stay_action` is never called.
2. **Server-side cryptographic enforcement (`hostel/approval.py` + `hostel/server.py`)**: Even if the client config were misconfigured or bypassed, `request_stay_action` in `hostel/server.py` refuses to mutate `data/bookings.json` unless `consume_grant` verifies and deletes a one-time HMAC-SHA256 grant file (`grant.json`) signed with the per-session `HOSTEL_APPROVAL_SECRET` and bound strictly to `(tool, action, note)`. Read-only `lookup_booking` requires no grant and executes directly.
