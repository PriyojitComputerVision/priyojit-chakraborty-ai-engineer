import pytest

from app.access_control import (
    VISITOR,
    AccessDeniedError,
    Principal,
    Resource,
    authorize,
    is_authorized,
)

PUBLIC = Resource(name="public_resume", classification="public")


def test_visitor_may_call_the_resume_search_tool() -> None:
    authorize(VISITOR, "tool:search_resume", PUBLIC)


def test_unknown_tools_are_denied_by_default() -> None:
    with pytest.raises(AccessDeniedError):
        authorize(VISITOR, "tool:delete_index", PUBLIC)


def test_rbac_requires_a_granted_role() -> None:
    stranger = Principal(
        subject="x",
        roles=frozenset({"guest"}),
        attributes=dict(VISITOR.attributes),
    )
    assert not is_authorized(stranger, "tool:search_resume", PUBLIC)


def test_abac_requires_purpose_and_clearance() -> None:
    wrong_purpose = Principal(
        subject="x",
        roles=frozenset({"visitor"}),
        attributes={"clearance": "public", "purpose": "marketing"},
    )
    assert not is_authorized(wrong_purpose, "tool:search_resume", PUBLIC)
    assert not is_authorized(
        VISITOR,
        "tool:search_resume",
        Resource(name="hr_notes", classification="confidential"),
    )
