# NAGP Agentic-AI Assignment | Band 2 - 3.1

This repository contains both tasks for the NAGP Agentic-AI Assignment (`Assignment Band 2 & 3.1.pdf`).

## Task 1: Sunrise Hostel Concierge Agent (`task1-hostel-concierge/`)
- Single AI agent connected to an MCP stdio server (`hostel/server.py`) exposing two tools (`lookup_booking` read-only, `request_stay_action` human-approved).
- Enforces `max_tool_steps` (`4`), two-layer human approval (`config.json` + one-time HMAC-SHA256 grants), short-term session memory, and app-injected session context blocking cross-room lookups.
- See [task1-hostel-concierge/README.md](task1-hostel-concierge/README.md), [task1-hostel-concierge/DESIGN_NOTE.md](task1-hostel-concierge/DESIGN_NOTE.md), and [task1-hostel-concierge/traces/reference_prompts.md](task1-hostel-concierge/traces/reference_prompts.md).

## Task 2: Smart Incident Response Agent in n8n (`task2-incident-response/`)
- 6-stage n8n workflow (`workflow.json`): Manual Trigger & Input Collection -> PII Redaction Guardrail -> Context Enrichment (`severity_hint`, `urgency`) -> Incident Routing AI Agent with Google Sheets `team_directory` tool -> Decision Validation -> Front-Desk Brief output.
- Includes [task2-incident-response/team_directory.csv](task2-incident-response/team_directory.csv), [task2-incident-response/sample_incidents.json](task2-incident-response/sample_incidents.json), [task2-incident-response/output.json](task2-incident-response/output.json), and [task2-incident-response/README.md](task2-incident-response/README.md).
