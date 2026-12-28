"""Trusted pending-only clinical handoff candidate. No token issuance or licence grant.
Requires final admitted frozen executable and actual independently approved reference.
Not registered in any HTTP router or ordinary R12 startup.
"""
from __future__ import annotations
import base64,json,os,sys
from pathlib import Path
from local_owner_admission_common import (
    parse_pending_reference,verify_installed,fixed_pending_roots,unseal,
    RECORD,MAX_REF,require,_ordinary,verify_private_acl,
)
from platform_first_start_controller_candidate import Config,read_pending_owner_evidence
from platform_first_start_store_candidate import open_store

def read_verified_pending_context(platform_session_token):
    """Read only; no provider calls, no clinical data/root creation, no session grant."""
    require(os.name=="nt" and getattr(sys,"frozen",False),"WINDOWS_FROZEN_ONLY")
    install,store=fixed_pending_roots()
    require(Path(sys.executable).parent.resolve(strict=True)==install and
            store.is_dir() and store.resolve(strict=True)==store and _ordinary(store),"ADMITTED_ROOT")
    record_path=store/RECORD
    require(record_path.is_file() and _ordinary(record_path) and record_path.stat().st_size<=MAX_REF*2,
            "ADMISSION_RECORD_REQUIRED")
    verify_private_acl([store,record_path])
    rec=json.loads(unseal(record_path.read_bytes()).decode("utf-8"))
    require(type(rec) is dict and set(rec)=={"reference_b64","reference_sha256","installation_root","key_hex"} and
            rec["installation_root"]==str(install),"ADMISSION_RECORD_SCOPE")
    ref=parse_pending_reference(base64.b64decode(rec["reference_b64"],validate=True),rec["reference_sha256"])
    verify_installed(install,ref)
    cfg=Config(ref["installation_id"],ref["audience"],ref["expected_email"],ref["redirect_uri"])
    dbpath=store/"platform_owner.db"
    verify_private_acl([store,dbpath])
    from backend.core.oidc_pending_practitioner_candidate import PendingOnboardingContext
    with open_store(store,rec["key_hex"]) as db:
        evidence=read_pending_owner_evidence(db,cfg,platform_session_token,
            installation_reference=rec["reference_sha256"])
        require(evidence["scope"]=="PLATFORM_PENDING_REVIEW_ONLY","PENDING_EVIDENCE_SCOPE")
        return PendingOnboardingContext(
            installation_id=evidence["installation_id"],
            issuer=evidence["issuer"],
            subject=evidence["subject"],
            verified_email=evidence["verified_email"],
            installation_reference=evidence["installation_reference"],
            consent_version=evidence["consent_version"],
            consent_at=evidence["consent_at"],
        )

def resolve_pending_context(context,platform_session_token):
    """Actual independent reference plus current verified session/consent; pending only."""
    return read_verified_pending_context(platform_session_token)==context
