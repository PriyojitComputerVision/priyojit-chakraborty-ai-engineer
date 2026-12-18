"""Role- and attribute-based access control for agent tools and the admin
panel.

Authorization is enforced at two boundaries only:

* Tool level: whatever the model asks for, a tool runs only if the calling
  principal's role is granted that tool (RBAC) and its attributes satisfy the
  tool's policy (ABAC): clearance >= resource classification, allowed purpose.
* Admin level: admin actions need the admin role (RBAC) plus an authenticated,
  fresh login with maintenance purpose and internal clearance (ABAC).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Principal(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str
    roles: frozenset[str]
    attributes: dict[str, str]


class Resource(BaseModel):
    name: str
    classification: Literal["public", "internal", "confidential"]


class AccessDeniedError(PermissionError):
    pass


VISITOR = Principal(
    subject="anonymous",
    roles=frozenset({"visitor"}),
    attributes={"clearance": "public", "purpose": "resume_discovery"},
)

CLASSIFICATION_LEVEL = {"public": 0, "internal": 1, "confidential": 2}


@dataclass(frozen=True)
class ToolPolicy:
    roles: frozenset[str]
    purposes: frozenset[str]
    condition: Callable[[Principal], bool] | None = None


TOOL_POLICIES: dict[str, ToolPolicy] = {
    "tool:search_resume": ToolPolicy(
        roles=frozenset({"visitor", "admin"}),
        purposes=frozenset({"resume_discovery", "resume_maintenance"}),
    ),
}


ADMIN_SESSION_MAX_AGE_SECONDS = 8 * 60 * 60


def _fresh_authenticated_admin(principal: Principal) -> bool:
    """ABAC: a real login (not just a role claim) that is less than 8 hours
    old.
    """
    if principal.attributes.get("authenticated") != "true":
        return False
    try:
        login_at = float(principal.attributes.get("login_at", "0"))
    except ValueError:
        return False
    return 0 <= time.time() - login_at <= ADMIN_SESSION_MAX_AGE_SECONDS


ADMIN = frozenset({"admin"})
MAINTENANCE = frozenset({"resume_maintenance"})

# Admin-level policies: RBAC (admin role) + ABAC (maintenance purpose, internal
# clearance, authenticated and fresh login).
ADMIN_POLICIES: dict[str, ToolPolicy] = {
    "admin:view_dashboard": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:read_messages": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:read_chats": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:read_feedback": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    # The LangSmith card (tracing status and the newest traces): its own grant.
    "admin:view_tracing": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    # The dashboard's live-refresh call (GET /admin/live): its own grant, and
    # each section it returns is checked against that section's policy as well.
    "admin:live_refresh": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:upload_resume": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:manage_certificates": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    # Database upkeep, one grant per action: "Refresh database now" (prunes old
    # log rows and compacts), "Reload IP location data" (re-imports DB-IP), and
    # the one-file Excel export of every report (GET /admin/reports.xlsx).
    "admin:refresh_database": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:refresh_ip_data": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    "admin:export_reports": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
    # Today's LLM call count (OpenRouter requests across the keys): its own
    # grant, so seeing the dashboard alone never shows it.
    "admin:view_llm_usage": ToolPolicy(
        ADMIN, MAINTENANCE, _fresh_authenticated_admin
    ),
}

# The LLM call count is internal: admin clearance or higher (ABAC), never
# visitors.
LLM_USAGE_RESOURCE = Resource(name="llm_call_usage", classification="internal")


def is_authorized(
    principal: Principal, action: str, resource: Resource
) -> bool:
    policy = TOOL_POLICIES.get(action) or ADMIN_POLICIES.get(action)
    if policy is None:  # deny by default: unknown actions never run
        return False
    clearance = CLASSIFICATION_LEVEL.get(
        principal.attributes.get("clearance", ""), -1
    )
    return (
        bool(principal.roles & policy.roles)
        and principal.attributes.get("purpose") in policy.purposes
        and clearance >= CLASSIFICATION_LEVEL[resource.classification]
        and (policy.condition is None or policy.condition(principal))
    )


def authorize(principal: Principal, action: str, resource: Resource) -> None:
    """Apply role-based tool grants and attribute-based context checks."""
    if not is_authorized(principal, action, resource):
        raise AccessDeniedError(
            f"{principal.subject} is not authorized to {action}."
        )
