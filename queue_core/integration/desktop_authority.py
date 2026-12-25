"""R4B candidate: project a trusted, explicitly bound Desktop grant into Queue.

This is NOT authentication or an authority lease. The host must call the real
Desktop authentication dependency and load the account, owner and grant from
current trusted storage under a lease that serializes revocation and grant
changes through Queue commit. Never deserialize a binding from HTTP input.
No store, schema, route mounting, legacy permission fallback or auto-grant.
"""
from dataclasses import dataclass
import re

from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy.orm import object_session

from backend.models import User, UserRole
from queue_core.api.staff import Authority, ROLE_ACTIONS

_SCOPE = re.compile(r"[A-Za-z0-9_-]{1,36}\Z")
_ACTOR = re.compile(r"[A-Za-z0-9_:-]{1,64}\Z")


@dataclass(frozen=True, slots=True)
class DesktopQueueBinding:
    """Server-provisioned binding, not a request model or persisted schema."""
    desktop_user_id: int
    desktop_owner_id: int
    queue_tenant_id: str
    queue_actor_ref: str
    queue_role: str
    queue_grants: frozenset[tuple[str, str]]
    resource_grants: frozenset[tuple[str, str, str]]


def _reject():
    raise HTTPException(status_code=403, detail="QUEUE_AUTHORITY_DENIED")


def _positive_id(value):
    return type(value) is int and value > 0


def _scope(value):
    return type(value) is str and _SCOPE.fullmatch(value) is not None


def _eligible(user):
    return (isinstance(user, User) and inspect(user).persistent
            and _positive_id(user.id) and user.is_active is True
            and user.is_archived is False and user.is_suspended is False
            and user.approval_status == "approved"
            and isinstance(user.role, UserRole))


def project_desktop_authority(user: User, owner: User,
                              binding: DesktopQueueBinding | None) -> Authority:
    """Fail closed on absent/invalid grants or mismatched actor/owner scope.

    Explicit Queue role is independent from legacy Desktop role defaults;
    an ADMIN/owner is not automatically authorized. The policy that provisions
    bindings is deliberately outside this candidate. Caller holds the lease.
    """
    if not _eligible(user) or not _eligible(owner):
        _reject()
    if (object_session(user) is not object_session(owner)
            or owner.employer_id is not None
            or owner.role not in (UserRole.DENTISTE, UserRole.ADMIN)):
        _reject()
    owner_id = user.employer_id if user.employer_id is not None else user.id
    if not _positive_id(owner_id) or owner.id != owner_id:
        _reject()
    if type(binding) is not DesktopQueueBinding:
        _reject()
    if (not _positive_id(binding.desktop_user_id)
            or not _positive_id(binding.desktop_owner_id)
            or binding.desktop_user_id != user.id
            or binding.desktop_owner_id != owner_id
            or not _scope(binding.queue_tenant_id)
            or type(binding.queue_actor_ref) is not str
            or _ACTOR.fullmatch(binding.queue_actor_ref) is None
            or type(binding.queue_role) is not str
            or binding.queue_role not in ROLE_ACTIONS):
        _reject()
    actions = ROLE_ACTIONS[binding.queue_role]
    if type(binding.queue_grants) is not frozenset or type(binding.resource_grants) is not frozenset:
        _reject()
    if not binding.queue_grants:
        _reject()
    for grant in binding.queue_grants:
        if (type(grant) is not tuple or len(grant) != 2
                or not _scope(grant[0]) or type(grant[1]) is not str
                or grant[1] not in actions):
            _reject()
    for grant in binding.resource_grants:
        if (type(grant) is not tuple or len(grant) != 3
                or not _scope(grant[0]) or not _scope(grant[1])
                or type(grant[2]) is not str or (grant[0], grant[2]) not in binding.queue_grants):
            _reject()
    return Authority(binding.queue_actor_ref, binding.queue_tenant_id,
                     binding.queue_role, binding.queue_grants, binding.resource_grants)
