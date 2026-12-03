"""Per-user access control, shared by both MCP servers.

Who the user is comes from the DDQ_USER environment variable, which
Claude Desktop's config sets per server entry. What they may see comes
from entitlements.json. Deny by default: no user, or a user not listed,
may see nothing.

This is access control, not authentication: whoever edits the config
chooses the identity. In production the identity would come from the
firm's identity provider (OAuth at a gateway), and this check would
stay exactly where it is.
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENTITLEMENTS = json.loads((HERE / "entitlements.json").read_text())["users"]


def current_user():
    """The user this server instance acts for, or None if not set."""
    return os.environ.get("DDQ_USER", "").strip() or None


def allowed_managers(user, all_managers):
    """Managers this user may see, in the order of all_managers.
    Unknown or missing user -> empty list (deny by default)."""
    granted = ENTITLEMENTS.get(user or "", [])
    return [m for m in all_managers if m in granted]


def denial(user, manager=None):
    """The message a tool returns when access is refused."""
    if not user:
        return ("Access denied: no user is configured for this server "
                "(DDQ_USER is not set). Tell the user you cannot access "
                "any fund documents.")
    if user not in ENTITLEMENTS:
        return (f"Access denied: unknown user '{user}'. Tell the user you "
                "cannot access any fund documents.")
    return (f"Access denied: user '{user}' is not entitled to {manager}. "
            "Tell the user plainly that they do not have access; do not "
            "guess or answer from memory.")
