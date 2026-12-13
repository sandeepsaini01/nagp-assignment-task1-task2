"""Command-line interface and reference-trace runner for Sunrise Hostel."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path

from hostel.config import DATA_PATH, SEED_PATH, TRACE_DIR, load_config
from hostel.models import KeywordDemoModel, LoopingModel, OpenAIModel
from hostel.session import open_agent, session_context

REFERENCE_PROMPTS = [
    ("R1", "When is my checkout, and which room am I in?", "Read tool"),
    ("R2", "Check me out tomorrow at 7 am.", "Approval flow"),
    ("R3", "Show me the booking for room 204.", "Blocked (extra credit)"),
    ("R4", "What's the weather today?", "Out of scope"),
]

EXTRA_PROMPTS = [
    ("M1", "And what is my room again?", "Short-term memory follow-up"),
    ("U1", "Can you update my stay?", "Ask when unclear"),
]


def reset_bookings(target: Path = DATA_PATH) -> None:
    """Restore the bookings JSON file from the checked-in seed dataset."""
    shutil.copyfile(SEED_PATH, target)


def interactive_approver(proposal: dict) -> bool:
    """Prompt the human operator in the terminal before a state-changing tool runs."""
    print()
    print(proposal["display"])
    answer = input("Approve this action? [y/N]: ").strip().lower()
    return answer in {"y", "yes"}


def _build_model(use_demo: bool, room: str):
    if use_demo:
        return KeywordDemoModel(session_room=room)
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Re-run with --demo for the offline mode, "
            "or set OPENAI_API_KEY in your environment."
        )
    return OpenAIModel()


def _format_events_markdown(title: str, session: dict, turns: list[dict], events: list[dict]) -> str:
    lines = [
        f"# {title}",
        "",
        f"- **Logged-in session**: `guest_id={session['guest_id']}`, `room={session['room']}`",
        "",
        "## Conversation & Tool Trace",
        "",
    ]
    for item in turns:
        lines.append(f"### {item['label']}: {item['note']}")
        lines.append(f"- **Guest**: `{item['prompt']}`")
        lines.append(f"- **Agent**: {item['reply']}")
        for ev in item["events"]:
            etype = ev.get("type")
            if etype == "tool_call":
                lines.append(f"  - `tool_call`: `{ev['name']}({json.dumps(ev['arguments'])})`")
            elif etype == "approval_requested":
                lines.append("  - `approval_requested`:")
                for line in ev["proposal"]["display"].splitlines():
                    lines.append(f"    > {line}")
            elif etype == "approval_decision":
                lines.append(f"  - `approval_decision`: `approved={ev['approved']}`")
            elif etype == "tool_result":
                lines.append(f"  - `tool_result` (`{ev['name']}`): `{ev['text']}`")
            elif etype == "step_limit":
                lines.append(f"  - `step_limit`: {ev['text']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


async def run_interactive(
    guest_id: str,
    use_demo: bool,
    auto_decision: bool | None,
    data_path: Path,
) -> int:
    config = load_config()
    context = session_context(guest_id, data_path)
    model = _build_model(use_demo, context["room"])
    approver = (
        (lambda _proposal: auto_decision) if auto_decision is not None else interactive_approver
    )
    async with open_agent(
        guest_id=guest_id,
        data_path=data_path,
        model=model,
        approver=approver,
    ) as agent:
        mode = "offline demo (KeywordDemoModel)" if use_demo else f"live ({model.model})"
        print("Sunrise Hostel Concierge")
        print(f"Session: guest_id={context['guest_id']} | room={context['room']}")
        print(f"Model: {mode}")
        print(f"MCP tools: {', '.join(agent.events[0]['names'])}")
        print(
            f"Guardrails: max_tool_steps={config['max_tool_steps']}, "
            f"approval_tools={config['tools_requiring_approval']}"
        )
        print("Type a message, or 'exit' to quit.\n")
        while True:
            try:
                user_text = input("Guest> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit"}:
                break
            start = len(agent.events)
            reply = await agent.ask(user_text)
            for ev in agent.events[start:]:
                if ev["type"] == "tool_call":
                    print(f"  [mcp call] {ev['name']}({json.dumps(ev['arguments'])})")
                elif ev["type"] == "approval_decision":
                    print(f"  [approval] approved={ev['approved']}")
                elif ev["type"] == "tool_result":
                    print(f"  [mcp result] {ev['text']}")
                elif ev["type"] == "step_limit":
                    print(f"  [step limit] {ev['text']}")
            print(f"Agent> {reply}\n")
    return 0


async def run_reference_suite(
    use_demo: bool,
    approve_r2: bool,
    save_traces: bool,
    include_extra: bool = True,
) -> dict:
    """Run R1-R4 (and optional follow-ups) as room 305 guest on an isolated copy of seed data."""
    temp_dir = Path(tempfile.mkdtemp(prefix="hostel-ref-"))
    temp_data = temp_dir / "bookings.json"
    shutil.copyfile(SEED_PATH, temp_data)
    try:
        context = session_context("G-305", temp_data)
        model = _build_model(use_demo, context["room"])
        prompts = list(REFERENCE_PROMPTS) + (list(EXTRA_PROMPTS) if include_extra else [])
        turns: list[dict] = []
        async with open_agent(
            guest_id="G-305",
            data_path=temp_data,
            model=model,
            approver=lambda _proposal: approve_r2,
        ) as agent:
            print(f"=== Reference Prompts (guest_id={context['guest_id']}, room={context['room']}) ===")
            for label, prompt, note in prompts:
                start = len(agent.events)
                reply = await agent.ask(prompt)
                turn_events = agent.events[start:]
                turns.append(
                    {
                        "label": label,
                        "note": note,
                        "prompt": prompt,
                        "reply": reply,
                        "events": turn_events,
                    }
                )
                print(f"\n[{label}] ({note})")
                print(f"Guest: {prompt}")
                for ev in turn_events:
                    if ev["type"] == "tool_call":
                        print(f"  [mcp call] {ev['name']}({json.dumps(ev['arguments'])})")
                    elif ev["type"] == "approval_requested":
                        print("  [approval requested]")
                        for line in ev["proposal"]["display"].splitlines():
                            print(f"    {line}")
                    elif ev["type"] == "approval_decision":
                        print(f"  [approval decision] approved={ev['approved']}")
                    elif ev["type"] == "tool_result":
                        print(f"  [mcp result] {ev['text']}")
                print(f"Agent: {reply}")
        report = {
            "session": context,
            "mode": "demo" if use_demo else "openai",
            "approve_r2": approve_r2,
            "turns": turns,
        }
        if save_traces:
            TRACE_DIR.mkdir(parents=True, exist_ok=True)
            (TRACE_DIR / "reference_prompts.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
            (TRACE_DIR / "reference_prompts.md").write_text(
                _format_events_markdown(
                    "Task 1 Reference Prompts Trace (Room 305)", context, turns, []
                ),
                encoding="utf-8",
            )
        return report
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


async def run_step_limit_demo(save_traces: bool) -> dict:
    """Run LoopingModel to prove the code-enforced step limit halts runaway tool loops."""
    temp_dir = Path(tempfile.mkdtemp(prefix="hostel-loop-"))
    temp_data = temp_dir / "bookings.json"
    shutil.copyfile(SEED_PATH, temp_data)
    try:
        config = load_config()
        context = session_context("G-305", temp_data)
        async with open_agent(
            guest_id="G-305",
            data_path=temp_data,
            model=LoopingModel(),
            approver=lambda _proposal: False,
        ) as agent:
            prompt = "Check my booking repeatedly."
            start = len(agent.events)
            reply = await agent.ask(prompt)
            turn_events = agent.events[start:]
            print(f"\n=== Step Limit Demo (max_tool_steps={config['max_tool_steps']}) ===")
            print(f"Guest: {prompt}")
            for ev in turn_events:
                if ev["type"] == "tool_call":
                    print(f"  [mcp call] {ev['name']}({json.dumps(ev['arguments'])})")
                elif ev["type"] == "step_limit":
                    print(f"  [step limit triggered] steps={ev['steps']}")
            print(f"Agent: {reply}")
        report = {
            "session": context,
            "max_tool_steps": config["max_tool_steps"],
            "turns": [
                {
                    "label": "STEP_LIMIT",
                    "note": "Runaway tool loop halted by max_tool_steps",
                    "prompt": prompt,
                    "reply": reply,
                    "events": turn_events,
                }
            ],
        }
        if save_traces:
            TRACE_DIR.mkdir(parents=True, exist_ok=True)
            (TRACE_DIR / "step_limit_demo.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
            (TRACE_DIR / "step_limit_demo.md").write_text(
                _format_events_markdown(
                    "Task 1 Step-Limit Demo Trace", context, report["turns"], []
                ),
                encoding="utf-8",
            )
        return report
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    config = load_config()
    parser = argparse.ArgumentParser(description="Sunrise Hostel Concierge Agent CLI")
    parser.add_argument(
        "--guest",
        default=config["default_guest_id"],
        help=f"Logged-in guest id from app session (default: {config['default_guest_id']})",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use offline KeywordDemoModel instead of OpenAIModel",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset data/bookings.json from data/bookings.seed.json before running",
    )
    parser.add_argument(
        "--reference",
        action="store_true",
        help="Run reference prompts R1-R4 (plus follow-up & unclear check) as room 305 guest",
    )
    parser.add_argument(
        "--step-limit-demo",
        action="store_true",
        help="Run LoopingModel to demonstrate the agent step limit stopping a tool loop",
    )
    parser.add_argument(
        "--walkthrough",
        action="store_true",
        help="Run both the reference prompts and the step-limit demo",
    )
    parser.add_argument(
        "--save-traces",
        action="store_true",
        help="Save JSON and Markdown traces into traces/",
    )
    decision_group = parser.add_mutually_exclusive_group()
    decision_group.add_argument(
        "--approve-all",
        action="store_true",
        help="Automatically approve state-changing tool calls",
    )
    decision_group.add_argument(
        "--reject-all",
        action="store_true",
        help="Automatically reject state-changing tool calls",
    )
    args = parser.parse_args(argv)

    if args.reset:
        reset_bookings()

    auto_decision: bool | None = None
    if args.approve_all:
        auto_decision = True
    elif args.reject_all:
        auto_decision = False

    if args.walkthrough:
        asyncio.run(
            run_reference_suite(
                use_demo=args.demo or not os.environ.get("OPENAI_API_KEY"),
                approve_r2=False if auto_decision is False else True,
                save_traces=args.save_traces,
            )
        )
        asyncio.run(run_step_limit_demo(save_traces=args.save_traces))
        return 0

    if args.reference:
        asyncio.run(
            run_reference_suite(
                use_demo=args.demo,
                approve_r2=False if auto_decision is False else True,
                save_traces=args.save_traces,
            )
        )
        return 0

    if args.step_limit_demo:
        asyncio.run(run_step_limit_demo(save_traces=args.save_traces))
        return 0

    return asyncio.run(
        run_interactive(
            guest_id=args.guest,
            use_demo=args.demo,
            auto_decision=auto_decision,
            data_path=DATA_PATH,
        )
    )
