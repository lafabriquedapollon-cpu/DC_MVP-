from __future__ import annotations

from typing import Any

from backend.services.practitioner_policy import is_reserved_platform_identity

# Preserve the historical root cabinet ADMIN role, not platform identity or
# employee ADMIN. P3 independently resolves the active approved clinical author.
CERTIFICATE_SIGNER_ROLES = frozenset({'DENTISTE', 'ADMIN'})


def certificate_signer_role(user: Any) -> str:
    if user is None:
        return ''
    role = getattr(user, 'role', '')
    value = getattr(role, 'value', role)
    return str(value or '').strip().upper()


def is_authorized_certificate_signer(user: Any) -> bool:
    if user is None or is_reserved_platform_identity(user):
        return False
    role = certificate_signer_role(user)
    if role == 'ADMIN' and getattr(user, 'employer_id', None) is not None:
        return False
    return role in CERTIFICATE_SIGNER_ROLES


def resolve_certificate_signer_name(user: Any) -> str:
    if user is None:
        raise ValueError('Praticien signataire introuvable.')
    if not is_authorized_certificate_signer(user):
        raise ValueError('Seul un médecin-dentiste autorisé peut émettre un certificat.')

    name = str(getattr(user, 'nom_complet', '') or '').strip()
    if not name:
        raise ValueError('Le nom du praticien signataire est requis.')
    return name
