"""Role-based access control for people. (The agent's own limits live in agent/policies.py.)

Checked in the service layer, so neither the UI nor a direct API call can bypass it.
See docs/06-tools-and-safety.md.
"""

PERMISSIONS = {
    "create_request":    {"requester", "pm", "engineer", "approver", "admin"},
    "post_message":      {"requester", "pm", "engineer", "approver", "admin"},
    "view_all":          {"pm", "engineer", "approver", "admin"},
    "view_audit":        {"pm", "engineer", "approver", "admin"},
    "approve_prd":       {"pm", "admin"},
    "approve_config":    {"approver", "admin"},
    "resolve_conflict":  {"pm", "admin"},
    "review_pr":         {"engineer", "admin"},
    "update_ticket":     {"engineer", "pm", "admin"},
    "give_feedback":     {"pm", "engineer", "approver", "admin"},
    "reopen":            {"requester", "pm", "engineer", "admin"},
    "set_faults":        {"admin"},
}

APPROVAL_PERMISSION = {"prd": "approve_prd", "config_change": "approve_config", "conflict": "resolve_conflict"}


class Forbidden(Exception):
    pass


def can(role: str, action: str) -> bool:
    return role in PERMISSIONS.get(action, set())


def require(user: dict, action: str) -> None:
    if not can(user["role"], action):
        raise Forbidden(f"{user['name']} ({user['role']}) is not allowed to {action.replace('_', ' ')}")
