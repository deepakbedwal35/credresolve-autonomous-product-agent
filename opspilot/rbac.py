"""Role-based access control for people. (The agent's own limits live in agent/policies.py.)

Checked in the service layer, so neither the UI nor a direct API call can bypass it.
Read the table as: role -> what that role may do. See docs/06-tools-and-safety.md.
"""

# Everyone can raise requests, talk to the agent and look at the sandbox app.
EVERYONE = {"create_request", "post_message", "view_sandbox"}

ROLES = {
    # Raises problems; sees and reopens only their own cases.
    "requester": EVERYONE | {"reopen"},
    # Product manager: approves PRDs, settles stakeholder conflicts, tracks tickets.
    "pm":        EVERYONE | {"view_all", "view_audit", "approve_prd", "resolve_conflict", "update_ticket",
                             "give_feedback", "reopen"},
    # Engineer: reviews and merges the agent's PRs, works tickets.
    "engineer":  EVERYONE | {"view_all", "view_audit", "review_pr", "update_ticket", "give_feedback", "reopen"},
    # Compliance / approver: the only role that can approve a settings change.
    "approver":  EVERYONE | {"view_all", "view_audit", "approve_config", "give_feedback"},
    # Admin: everything, plus fault injection and loading demo data.
    "admin":     set(),   # filled below
}

ACTION_LABELS = {
    "create_request": "raise requests", "post_message": "reply to the agent", "view_sandbox": "view the sandbox app",
    "view_all": "see every case", "view_audit": "see the audit log", "approve_prd": "approve PRDs",
    "approve_config": "approve settings changes", "resolve_conflict": "resolve requirement conflicts",
    "review_pr": "review and merge PRs", "update_ticket": "update tickets", "give_feedback": "correct the AI",
    "reopen": "reopen cases", "set_faults": "inject faults and load demo data",
}
ROLES["admin"] = set(ACTION_LABELS)

# action -> roles, derived from the table above (used by can/require)
PERMISSIONS = {action: {role for role, acts in ROLES.items() if action in acts} for action in ACTION_LABELS}

APPROVAL_PERMISSION = {"prd": "approve_prd", "config_change": "approve_config", "conflict": "resolve_conflict"}


class Forbidden(Exception):
    pass


def can(role: str, action: str) -> bool:
    return role in PERMISSIONS.get(action, set())


def require(user: dict, action: str) -> None:
    if not can(user["role"], action):
        raise Forbidden(f"{user['name']} ({user['role']}) is not allowed to {action.replace('_', ' ')}")


def describe(role: str) -> list[str]:
    """Plain-language list of what a role can do (shown in the UI)."""
    return [ACTION_LABELS[a] for a in ACTION_LABELS if a in ROLES.get(role, set())]
