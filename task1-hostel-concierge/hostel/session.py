import json
import secrets
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import Client, StdioServerParameters

from hostel.agent import HostelAgent
from hostel.config import ROOT, load_config
from hostel.store import find_guest, load_bookings


def session_context(guest_id: str, data_path: Path) -> dict:
    booking = find_guest(load_bookings(data_path), guest_id)
    if booking is None:
        raise ValueError(f"No guest with id {guest_id} is in the bookings file.")
    return {"guest_id": booking["id"], "room": str(booking["room"])}


@asynccontextmanager
async def open_agent(
    *,
    guest_id: str,
    data_path: Path,
    model,
    approver,
    max_steps: int | None = None,
    approval_tools: set[str] | None = None,
):
    config = load_config()
    context = session_context(guest_id, data_path)
    secret = secrets.token_hex(32)
    grant_dir = Path(tempfile.mkdtemp(prefix="hostel-grant-"))
    grant_path = grant_dir / "grant.json"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "hostel.server"],
        cwd=str(ROOT),
        env={
            "HOSTEL_SESSION_CONTEXT": json.dumps(context),
            "HOSTEL_DATA_PATH": str(data_path),
            "HOSTEL_GRANT_PATH": str(grant_path),
            "HOSTEL_APPROVAL_SECRET": secret,
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
        },
    )
    tools = set(approval_tools) if approval_tools is not None else set(config["tools_requiring_approval"])
    limit = config["max_tool_steps"] if max_steps is None else max_steps
    try:
        async with Client(params) as client:
            agent = HostelAgent(
                client=client,
                model=model,
                approver=approver,
                secret=secret,
                grant_path=grant_path,
                max_steps=limit,
                approval_tools=tools,
                session=context,
            )
            await agent.bind()
            yield agent
    finally:
        shutil.rmtree(grant_dir, ignore_errors=True)
