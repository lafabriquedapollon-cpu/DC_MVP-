"""Server-side practitioner validation gate for insurance submission drafts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from backend import models
from backend.services.practitioner_policy import is_assignable_practitioner
from backend.schemas.insurance_submission import (
    InsuranceDraftStatus,
    InsuranceOrganization,
    InsuranceSubmissionDraft,
    InsuranceTemplateTrust,
)
from backend.services.insurance_administrative import (
    missing_cnops_administrative_fields,
    missing_cnss_administrative_fields,
    missing_far_administrative_fields,
)
from backend.services.insurance_consistency import assert_draft_matches_honoraires_source
from backend.services.insurance_far_2021_1_profile import FAR_2021_1_DERIVED_MAX_LINES
from backend.services.insurance_source_store import load_stored_insurance_source
from backend.services.insurance_submission import apply_ngap_reference_to_draft


_ALLOWED_TEMPLATE_TRUSTS = {
    InsuranceTemplateTrust.OFFICIAL_PRIMARY,
    InsuranceTemplateTrust.CABINET_VALIDATED_BINARY,
    InsuranceTemplateTrust.CABINET_VALIDATED_DERIVED_REFERENCE,
}


def assert_insurance_template_source(*, source_store_root: Path, draft: InsuranceSubmissionDraft) -> None:
    if not draft.template.template_hash:
        raise ValueError("Insurance template is not SHA-256 locked")
    loaded = load_stored_insurance_source(
        root=source_store_root,
        namespace=f"template-{draft.organization.value.lower()}",
        version=draft.template.template_version,
        sha256=draft.template.template_hash,
    )
    manifest = loaded.manifest
    expected = {
        "kind": "INSURANCE_TEMPLATE",
        "organization": draft.organization.value,
        "source_url": draft.template.source_url,
        "trust": draft.template.trust.value if draft.template.trust else None,
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise ValueError(f"Insurance template manifest {key} mismatch")
    if draft.template.trust not in _ALLOWED_TEMPLATE_TRUSTS:
        raise ValueError("Insurance template trust is insufficient for practitioner validation")
    if draft.template.trust in {
        InsuranceTemplateTrust.CABINET_VALIDATED_BINARY,
        InsuranceTemplateTrust.CABINET_VALIDATED_DERIVED_REFERENCE,
    } and not str(manifest.get("cabinet_validated_by") or "").strip():
        raise ValueError("Cabinet-validated template has no validator identity")


def assert_insurance_ngap_source(*, source_store_root: Path, draft: InsuranceSubmissionDraft) -> None:
    version = str(draft.reference.ngap_reference_version or "").strip()
    source_hash = str(draft.reference.ngap_reference_hash or "").strip()
    if not version or len(source_hash) != 64:
        raise ValueError("NGAP reference is not locked")
    loaded = load_stored_insurance_source(root=source_store_root, namespace="ngap", version=version, sha256=source_hash)
    manifest = loaded.manifest
    if manifest.get("kind") != "NGAP_PRIMARY":
        raise ValueError("NGAP stored source kind mismatch")
    if manifest.get("status") != "VERIFIED_PRIMARY":
        raise ValueError("NGAP stored source is not VERIFIED_PRIMARY")


def validate_insurance_draft_by_practitioner(
    db: Session,
    *,
    draft: InsuranceSubmissionDraft,
    practitioner_id: int,
    source_store_root: Path,
    validated_at: datetime | None = None,
) -> InsuranceSubmissionDraft:
    """Rebuild all authoritative gates and return a newly validated immutable snapshot."""
    # Resolve eligibility independently of HTTP permissions and client provenance.
    patient = db.query(models.Patient).filter(
        models.Patient.id == int(draft.patient_id),
        models.Patient.deleted_at.is_(None),
    ).first()
    practitioner = db.query(models.User).filter(models.User.id == int(practitioner_id)).first()
    if patient is None or practitioner is None or not is_assignable_practitioner(practitioner, int(patient.employer_id)):
        raise ValueError("INSURANCE_PRACTITIONER_REQUIRED")

    source = assert_draft_matches_honoraires_source(db, draft=draft)
    if int(practitioner_id) != int(source.practitioner_id):
        raise ValueError("Only the source Honoraires practitioner can validate this submission")

    reference_version = str(draft.reference.ngap_reference_version or "").strip()
    if not reference_version:
        raise ValueError("NGAP reference version is required before practitioner validation")
    resolved = apply_ngap_reference_to_draft(db, draft=draft, reference_version=reference_version)

    if draft.organization == InsuranceOrganization.CNSS:
        administrative_missing = missing_cnss_administrative_fields(draft.administrative)
    elif draft.organization == InsuranceOrganization.CNOPS:
        administrative_missing = missing_cnops_administrative_fields(draft.administrative)
    elif draft.organization == InsuranceOrganization.FAR:
        administrative_missing = missing_far_administrative_fields(draft.administrative)
    else:
        raise ValueError("Administrative validation policy is not implemented for this insurer")

    unresolved = [value for value in resolved.unresolved_fields if not value.startswith("administrative.")]
    unresolved.extend(administrative_missing)
    if draft.organization == InsuranceOrganization.FAR:
        if len(resolved.lines) > FAR_2021_1_DERIVED_MAX_LINES:
            unresolved.append("form.capacity")
        # Prescription is a distinct clinical sub-document. Until its dedicated
        # validation contract is supplied, linking one must block the dental claim
        # rather than silently treating it as validated or deriving medication data.
        if draft.source_ordonnance_document_id is not None:
            unresolved.append("far_prescription.separate_validation_required")

    resolved = resolved.model_copy(update={
        "administrative": draft.administrative,
        "unresolved_fields": list(dict.fromkeys(unresolved)),
        "status": InsuranceDraftStatus.INCOMPLETE,
        "template": draft.template,
    })
    if resolved.unresolved_fields:
        raise ValueError("Insurance submission still has unresolved required fields")
    if any(line.mapping_status.value != "EXACT" for line in resolved.lines):
        raise ValueError("Insurance submission contains unresolved NGAP mappings")

    assert_insurance_template_source(source_store_root=Path(source_store_root), draft=resolved)
    assert_insurance_ngap_source(source_store_root=Path(source_store_root), draft=resolved)

    payload = resolved.model_dump()
    payload.update({
        "status": InsuranceDraftStatus.VALIDATED,
        "validated_by_practitioner_id": int(practitioner_id),
        "validated_at": validated_at or datetime.now(),
        "unresolved_fields": [],
    })
    return InsuranceSubmissionDraft.model_validate(payload)
