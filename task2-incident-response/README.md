# Task 2: Smart Incident Response Agent (n8n)

An agent-style n8n workflow that helps ShopNow's non-technical front-desk customer support team route production incidents to the right engineering team and take the right immediate first action.

## Deliverables in This Folder

- [`workflow.json`](file:///c:/Users/sandeepsaini01/OneDrive%20-%20Nagarro/Desktop/NAGP%20ASSIGNMENT3/task2-incident-response/workflow.json) — Importable n8n workflow export implementing all 6 stages.
- [`team_directory.csv`](file:///c:/Users/sandeepsaini01/OneDrive%20-%20Nagarro/Desktop/NAGP%20ASSIGNMENT3/task2-incident-response/team_directory.csv) — Ready-to-import data for the `Team Directory` tab of the `ShopNow Support Data` Google Sheet.
- [`sample_incidents.json`](file:///c:/Users/sandeepsaini01/OneDrive%20-%20Nagarro/Desktop/NAGP%20ASSIGNMENT3/task2-incident-response/sample_incidents.json) — Four test scenarios (including PII redaction, high-severity prolonged search outage, medium-severity new auth issue, and low-severity catalog glitch).

## Workflow Architecture (6 Stages)

1. **`Manual Trigger` -> `1. Input Collection` (Set node)**:
   Collects `error_summary`, `specific_error` (optional), `users_affected`, and `minutes_since_start` in plain language as entered by a front-desk agent.
2. **`2. Redact Sensitive Text (Guardrail)` (Code node)**:
   Runs before any LLM call and masks email addresses (`[REDACTED_EMAIL]`), phone numbers (`[REDACTED_PHONE]`), credit card / long numeric IDs (`[REDACTED_CARD_OR_ID]`), and API/session token strings (`[REDACTED_TOKEN]`), dropping the raw unredacted text so PII never reaches the AI Agent.
3. **`3. Context Enrichment` (Code node)**:
   Derives `severity_hint` and `urgency` using deterministic thresholds:
   - **`severity_hint`**:
     - `high`: `users_affected >= 100`, OR `users_affected >= 25` combined with critical outage/payment keywords (`charged twice`, `checkout fails`, `payment`, `500`/`502`/`503`, `outage`).
     - `medium`: `users_affected >= 10`, OR `users_affected >= 5` with `minutes_since_start >= 30`, OR at least 1 user with a critical keyword.
     - `low`: small/isolated issues below those thresholds.
   - **`urgency`**:
     - `new`: `minutes_since_start < 15` (crisp triage focus)
     - `ongoing`: `15 <= minutes_since_start < 60` (active escalation + customer reassurance)
     - `prolonged`: `minutes_since_start >= 60` (urgent escalation + proactive apology/status updates)
4. **`4. Incident Routing Agent` (AI Agent + `OpenAI Chat Model` + `team_directory` Google Sheets Tool)**:
   Consults the `Team Directory` sheet via the `team_directory` tool, selects a single clear primary team (and an additional team only if warranted), copies the exact `on_call_contact` and `escalation_channel` from the sheet, and drafts the first action and customer holding message.
5. **`5. Decision Validation` (Basic LLM Chain + `OpenAI Chat Model (Validator)`)**:
   Independently verifies that (a) the recommended first action matches `severity_hint` and (b) the communication tone matches `urgency`, adjusting them if misaligned.
6. **`6. Final Output (Front-Desk Brief)` (Code node)**:
   Formats a concise, non-JSON `front_desk_brief` readable in under 30 seconds containing Severity, Urgency, Primary/Additional Team, On-Call Contact, Escalation Channel, First Action, Suggested Customer Reply, and Guardrail/Validation status.

## Setup Instructions in n8n

1. **Create the Google Sheet**:
   - Create a new Google Sheet named **`ShopNow Support Data`**.
   - Rename the first tab to **`Team Directory`**.
   - Import or paste the contents of `team_directory.csv` so row 1 has headers:
     `team`, `owns`, `typical_symptoms_reported`, `on_call_contact`, `escalation_channel`.
2. **Import the Workflow**:
   - Open your n8n workspace (Cloud or self-hosted), click **Add workflow -> Import from File**, and select `workflow.json`.
3. **Connect Credentials**:
   - Open **`OpenAI Chat Model (Routing)`** and **`OpenAI Chat Model (Validator)`** (or Azure OpenAI equivalent) and select your OpenAI credential.
   - Open the **`team_directory`** Google Sheets Tool node, select your Google Sheets OAuth2 credential, choose spreadsheet **`ShopNow Support Data`** and sheet **`Team Directory`**.
4. **Run & Verify**:
   - Click **Test workflow** (the default `1. Input Collection` node is preloaded with the payment double-charge scenario containing an email, phone number, card number, and token).
   - Inspect node **`2. Redact Sensitive Text (Guardrail)`** output to verify PII was masked before reaching **`4. Incident Routing Agent`**.
   - Inspect **`4. Incident Routing Agent`** logs to confirm it called **`team_directory`**, and inspect **`6. Final Output (Front-Desk Brief)`** (`front_desk_brief`) for the <30-second plain-English summary.

## Demo Video Checklist (Short Demo)
1. Show the Google Sheet `ShopNow Support Data` -> `Team Directory` tab.
2. Open `1. Input Collection` showing raw PII in `error_summary` / `specific_error`.
3. Click **Test workflow** and open `2. Redact Sensitive Text (Guardrail)` output to show email, phone, card, and token masked.
4. Show `4. Incident Routing Agent` calling the `team_directory` Google Sheets tool and `5. Decision Validation` checking severity/urgency alignment.
5. Show `6. Final Output (Front-Desk Brief)` displaying the clear, readable front-desk brief.
