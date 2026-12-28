"""Staged fresh-cabinet pending projection. Not wired to any route or runtime.
No active clinical identity, licence or token is created.
"""
from __future__ import annotations
from dataclasses import dataclass
from sqlalchemy import text
from backend import models

@dataclass(frozen=True)
class PendingOnboardingContext:
    installation_id: str
    issuer: str
    subject: str
    verified_email: str
    installation_reference: str
    consent_version: str
    consent_at: int

def stage_pending_practitioner(session,context: PendingOnboardingContext,platform_session_token):
    """Caller must own the original fresh-root lock and transaction.
    The resolver must be the real, independently admitted server component, not
    an HTTP field or caller-supplied assertion. No resolver is configured today.
    """
    if type(context) is not PendingOnboardingContext:
        raise RuntimeError("Independent pending admission unavailable")
    try:
        from backend.core.oidc_independent_admission import resolve_pending_context
    except ImportError:
        raise RuntimeError("Independent pending admission unavailable") from None
    if any(type(value) is not str or not value.strip() for value in (
        context.installation_id,context.issuer,context.subject,
        context.verified_email,context.installation_reference,context.consent_version)) or type(context.consent_at) is not int or context.consent_at<=0:
        raise RuntimeError("Pending onboarding metadata required")
    if resolve_pending_context(context,platform_session_token) is not True:
        raise RuntimeError("Independent pending admission refused")
    try:
        from backend.core.oidc_fresh_clinical_bootstrap import assert_pending_fresh_transaction
    except ImportError:
        raise RuntimeError("Fresh clinical bootstrap unavailable") from None
    assert_pending_fresh_transaction(session,context.installation_id)
    if not session.in_transaction():
        raise RuntimeError("Fresh isolated transaction required")
    if session.get_bind().dialect.driver != "pysqlcipher" or not session.execute(text("PRAGMA cipher_version")).scalar():
        raise RuntimeError("SQLCipher required")
    if session.query(models.User).count() or session.query(models.CabinetConfig).count():
        raise RuntimeError("Existing clinical identity refused")
    owner=models.User(
        email=context.verified_email,hashed_password=None,
        principal_kind="oidc_clinic_pending",oidc_installation_id=context.installation_id,
        oidc_issuer=context.issuer,oidc_subject=context.subject,
        role=models.UserRole.DENTISTE,employer_id=None,
        is_active=False,is_licensed=False,is_suspended=True,approval_status="pending",
    )
    session.add(owner)
    session.flush()
    cabinet=models.CabinetConfig(owner_id=owner.id,is_initialized=False)
    session.add(cabinet)
    session.flush()
    return cabinet.public_id
