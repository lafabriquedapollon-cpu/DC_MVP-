"""FUE-0 only: real Desktop ORM, isolated SQLite, no auth mock or HTTP IAM claim."""
from dataclasses import replace

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.models import User, UserRole
from queue_core.integration.desktop_authority import DesktopQueueBinding, project_desktop_authority


@pytest.fixture
def context(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "synthetic-iam.sqlite"}')
    User.__table__.create(engine)
    with Session(engine) as db:
        def add(name, role, employer=None):
            row = User(email=f'{name}@example.invalid', hashed_password='NOT_A_PASSWORD_HASH',
                       role=role, employer_id=employer, is_active=True, approval_status='approved')
            db.add(row); db.flush(); return row
        owner = add('owner', UserRole.DENTISTE)
        other = add('other', UserRole.DENTISTE)
        user = add('employee', UserRole.DENTISTE, owner.id)
        admin = add('admin', UserRole.ADMIN, owner.id)
        db.commit()
        b = DesktopQueueBinding(user.id, owner.id, 'T', 'actor-1', 'STAFF',
                                frozenset({('Q', 'queue:call'), ('Q', 'queue:done')}),
                                frozenset({('Q', 'R', 'queue:call')}))
        yield db, owner, user, other, admin, b
    engine.dispose()


def deny(user, owner, binding):
    with pytest.raises(HTTPException) as e:
        project_desktop_authority(user, owner, binding)
    assert e.value.status_code == 403 and e.value.detail == 'QUEUE_AUTHORITY_DENIED'


def test_only_explicit_grants(context):
    db, owner, user, _, _, b = context
    a = project_desktop_authority(user, owner, b)
    assert a.allows('actor-1', 'T', 'Q', 'R', 'queue:call')
    for args in [('wrong', 'T', 'Q', 'R', 'queue:call'), ('actor-1', 'X', 'Q', 'R', 'queue:call'),
                 ('actor-1', 'T', 'X', 'R', 'queue:call'), ('actor-1', 'T', 'Q', 'X', 'queue:call'),
                 ('actor-1', 'T', 'Q', 'R', 'queue:done'), ('actor-1', 'T', 'Q', None, 'queue:chair')]:
        assert not a.allows(*args)


def test_no_implicit_admin_owner_or_legacy_permissions(context):
    db, owner, user, _, admin, b = context
    for u in (admin, owner, user):
        u.permissions = {'agenda': True, 'admin': True, 'queue:call': True}
        deny(u, owner, None)
        deny(u, owner, replace(b, queue_grants=frozenset()))


def test_cross_owner_and_user_binding(context):
    db, owner, user, other, admin, b = context
    deny(user, other, b)
    deny(admin, owner, b)
    deny(user, owner, replace(b, desktop_owner_id=other.id))
    deny(user, owner, replace(b, desktop_user_id=admin.id))


@pytest.mark.parametrize('field,value', [('is_active',False), ('is_archived',True), ('is_suspended',True), ('approval_status','pending'), ('approval_status','rejected')])
@pytest.mark.parametrize('target', ['user','owner'])
def test_account_or_owner_ineligible(context, field, value, target):
    db, owner, user, _, _, b = context
    setattr(user if target == 'user' else owner, field, value)
    db.commit()
    deny(user, owner, b)


@pytest.mark.parametrize('changes', [
    {'desktop_user_id': True}, {'desktop_owner_id': False}, {'queue_tenant_id':'../bad'},
    {'queue_actor_ref':'not an opaque id'}, {'queue_role':'ADMIN'}, {'queue_role':[]},
    {'queue_grants':frozenset({('Q','queue:cancel')})},
    {'queue_grants':frozenset({('Q',)})}, {'queue_grants':{('Q','queue:call')}},
    {'resource_grants':frozenset({('X','R','queue:call')})},
    {'resource_grants':frozenset({('Q','R','queue:chair')})},
    {'resource_grants':frozenset({('Q','../bad','queue:call')})},
])
def test_malformed_or_overbroad_binding(context, changes):
    db, owner, user, _, _, b = context
    deny(user, owner, replace(b, **changes))


def test_detached_and_transient_users_rejected(context):
    db, owner, user, _, _, b = context
    db.expunge(user)
    deny(user, owner, b)
    deny(User(id=b.desktop_user_id, employer_id=b.desktop_owner_id), owner, b)


def test_explicit_reception_role_never_infers_staff(context):
    db, owner, user, _, _, b = context
    a = project_desktop_authority(user, owner, replace(b, queue_role='RECEPTION',
        queue_grants=frozenset({('Q','queue:staff_arrival')}), resource_grants=frozenset()))
    assert a.allows('actor-1','T','Q',None,'queue:staff_arrival')
    assert not a.allows('actor-1','T','Q',None,'queue:no_show')
    assert not a.allows('actor-1','T','Q','R','queue:call')
