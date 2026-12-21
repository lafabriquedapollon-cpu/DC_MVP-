"""Candidate staff API. Host supplies a live, request-bound authority lease.

The lease MUST keep identity/grants valid until Queue commit (including
revocation serialization). This adapter is not an IAM implementation and must
not be mounted using a static or client-controlled grant resolver. No schema
creation, clinical writes, implicit grants or application startup here.
"""
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Annotated

from fastapi import APIRouter, HTTPException, Request, Path
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from queue_core.domain import QueueDomainError
from queue_core.service.staff_arrival import staff_arrival
from queue_core.service.staff_call import staff_call, staff_move_to_chair
from queue_core.service.staff_lifecycle import staff_lifecycle, REASONS

Action = Literal['arrival','call','chair','recall','unlocated','return_to_waiting','done','cancel','no_show']
ScopeId = Annotated[str, Path(min_length=1, max_length=36, pattern=r'^[A-Za-z0-9_-]+$')]
ResourceId = Annotated[str, Field(min_length=1, max_length=36, pattern=r'^[A-Za-z0-9_-]+$')]
# Explicit roles and grants, not Desktop has_permission() with admin bypass.
# NO_SHOW is restricted to RECEPTION for this DEV candidate; its product mapping
# requires confirmation. Override is intentionally not exposed pending catalogue.
ROLE_ACTIONS = {
    'RECEPTION': frozenset({'queue:staff_arrival','queue:cancel','queue:no_show'}),
    'STAFF': frozenset({'queue:call','queue:chair','queue:recall','queue:unlocated','queue:return_to_waiting','queue:done'}),
}

@dataclass(frozen=True, slots=True)
class Authority:
    actor_ref: str
    tenant_id: str
    role: str
    queue_grants: frozenset[tuple[str,str]]
    resource_grants: frozenset[tuple[str,str,str]]

    def allows(self, actor, tenant, queue, resource, op):
        return (actor == self.actor_ref and tenant == self.tenant_id
                and op in ROLE_ACTIONS.get(self.role, ())
                and (queue,op) in self.queue_grants
                and (resource is None or (queue,resource,op) in self.resource_grants))

class Command(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Action
    expected_version: Annotated[StrictInt, Field(ge=0, le=2**63-2)]
    resource_id: ResourceId | None = None
    reason_code: Annotated[str, Field(max_length=64)] | None = None

    @model_validator(mode='after')
    def shape(self):
        if (self.action in ('call','chair')) != (self.resource_id is not None):
            raise ValueError('RESOURCE_SHAPE_INVALID')
        if self.action == 'arrival':
            valid = self.reason_code is None or self.reason_code == 'ARRIVED_LATER'
        elif self.action in REASONS:
            valid = self.reason_code in REASONS[self.action]
        else:
            valid = self.reason_code is None
        if not valid:
            raise ValueError('AUDIT_REASON_CODE_INVALID')
        return self

class Receipt(BaseModel):
    visit_id: str
    status: str
    version: int
    queue_sequence: int | None
    held_resource_id: str | None

# Explicit stable public errors; unknown/internal domain codes fail closed.
FORBIDDEN = frozenset({'CHECK_IN_FORBIDDEN','CALL_FORBIDDEN','CHAIR_FORBIDDEN','QUEUE_ACTION_FORBIDDEN','QUEUE_RESOURCE_FORBIDDEN','QUEUE_OVERRIDE_FORBIDDEN','NO_SHOW_AFTER_ARRIVAL_FORBIDDEN','NO_SHOW_BEFORE_APPOINTMENT_FORBIDDEN'})
CONFLICT = frozenset({'VISIT_VERSION_CONFLICT','QUEUE_NOT_AVAILABLE','QUEUE_OVERRIDE_REQUIRED','CALL_NOT_ELIGIBLE_OR_STALE','RESOURCE_NOT_AVAILABLE','CHECK_IN_STATE_CONFLICT','CALL_STATE_CONFLICT','CHAIR_STATE_CONFLICT','RECALL_STATE_CONFLICT','UNLOCATED_STATE_CONFLICT','RETURN_TO_WAITING_STATE_CONFLICT','DONE_STATE_CONFLICT','CANCEL_STATE_CONFLICT','NO_SHOW_STATE_CONFLICT','EVENT_TIME_REGRESSION','NO_SHOW_REENTRY_REASON_REQUIRED'})


class SafeValidationRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def safe_handler(request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422,content={'detail':'QUEUE_COMMAND_INVALID'})
        return safe_handler


def create_staff_router(engine: Engine, *, authority_lease: Callable[[Request],AbstractContextManager[Authority]], clock: Callable[[],datetime] | None = None,
                        before_commit: Callable[[], None] | None = None) -> APIRouter:
    """Mount only in a DEV host with its own dedicated Queue engine and IAM.

    A synchronous lease must authenticate the request, hold authority through
    commit and release on exit; 401/403 are supplied by the host on denial.
    The clock is a server dependency, never an HTTP field.
    """
    if not callable(authority_lease):
        raise TypeError('QUEUE_AUTHORITY_LEASE_REQUIRED')
    now = clock or (lambda: datetime.now(timezone.utc))
    router = APIRouter(prefix='/v1/queues', tags=['Queue DEV candidate'], route_class=SafeValidationRoute)

    @router.post('/{queue_id}/visits/{visit_id}/commands', response_model=Receipt)
    def command(queue_id: ScopeId, visit_id: ScopeId, body: Command, request: Request):
        try:
            with authority_lease(request) as identity:
                if not isinstance(identity,Authority) or not identity.actor_ref or not identity.tenant_id:
                    raise HTTPException(401,'QUEUE_AUTH_REQUIRED')
                common = dict(tenant_id=identity.tenant_id,queue_id=queue_id,visit_id=visit_id,
                              actor_ref=identity.actor_ref,expected_version=body.expected_version,at=now(),
                              before_commit=before_commit)
                if body.action == 'arrival':
                    result = staff_arrival(engine,**common,reentry_reason=body.reason_code,
                        authorize=lambda a,t,q,op:identity.allows(a,t,q,None,op))
                elif body.action in ('call','chair'):
                    fn = staff_call if body.action == 'call' else staff_move_to_chair
                    result = fn(engine,**common,resource_id=body.resource_id,authorize=identity.allows)
                else:
                    result = staff_lifecycle(engine,**common,action=body.action,reason_code=body.reason_code,authorize=identity.allows)
        except QueueDomainError as exc:
            if exc.code in FORBIDDEN: raise HTTPException(403,exc.code) from None
            if exc.code in CONFLICT: raise HTTPException(409,exc.code) from None
            if exc.code == 'VISIT_NOT_FOUND': raise HTTPException(404,exc.code) from None
            raise HTTPException(409,'QUEUE_COMMAND_REJECTED') from None
        except SQLAlchemyError:
            raise HTTPException(503,'QUEUE_STORAGE_UNAVAILABLE') from None
        return Receipt(visit_id=result.visit_id,status=result.status.value,version=result.version,
                       queue_sequence=result.queue_sequence,held_resource_id=result.held_resource_id)
    return router
