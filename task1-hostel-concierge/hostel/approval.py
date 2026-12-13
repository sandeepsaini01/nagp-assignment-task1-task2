import hashlib
import hmac
import json
from pathlib import Path


def sign_grant(secret: str, tool: str, action: str, note: str) -> str:
    payload = {"action": action, "note": note, "tool": tool}
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()


def write_grant(path: Path, secret: str, tool: str, action: str, note: str) -> None:
    signature = sign_grant(secret, tool, action, note)
    document = {"tool": tool, "action": action, "note": note, "signature": signature}
    Path(path).write_text(json.dumps(document), encoding="utf-8")


def consume_grant(path: Path, secret: str, tool: str, action: str, note: str) -> tuple[bool, str]:
    """Validate a one-time approval file and delete it."""
    grant_path = Path(path)
    if not grant_path.exists():
        return False, "Human approval is required before this change. Nothing was updated."
    try:
        document = json.loads(grant_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        grant_path.unlink(missing_ok=True)
        return False, "The approval record could not be read. Nothing was updated."
    grant_path.unlink(missing_ok=True)
    signature = str(document.get("signature", ""))
    expected = sign_grant(secret, tool, action, note)
    matches = (
        document.get("tool") == tool
        and document.get("action") == action
        and document.get("note") == note
        and hmac.compare_digest(signature, expected)
    )
    if not matches:
        return False, "The approval does not match this action. Nothing was updated."
    return True, ""
