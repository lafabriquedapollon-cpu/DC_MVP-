"""D4-C preparation only: validate a captured preview against server bindings.

No file publication, transaction, permission grant or route. The future caller
must obtain current bindings from the authorized server transaction and capture
bytes using the qualified filesystem protocol. This helper grants no issuance.
"""
from dataclasses import dataclass
from hashlib import sha256
import re
from uuid import UUID

MAX_PDF_BYTES = 20 * 1024 * 1024
KINDS = frozenset(("libre", "certificat", "ordonnance", "devis", "honoraires"))


class PreflightRejected(ValueError):
    """Unqualified or stale evidence."""


@dataclass(frozen=True)
class ServerBinding:
    id: str
    draft_id: str
    employer_id: int
    actor_id: int
    author_id: int
    patient_id: int
    kind: str
    revision: int
    draft_sha256: str
    request_sha256: str
    context_sha256: str
    preview_sha256: str


@dataclass(frozen=True)
class CheckedPreview:
    content: bytes
    sha256: str
    size: int


def _uuid(value):
    try:
        return type(value) is str and str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _positive_int(value):
    return type(value) is int and value > 0


def _hash(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def check_confirmed_preview(proof, binding: ServerBinding, content: bytes, *, now: int) -> CheckedPreview:
    """Reject any mismatch; return the same immutable bytes, not new rendering.

    This is a pure evidence predicate, not an authorization or persistence API.
    """
    if type(binding) is not ServerBinding or not _positive_int(now):
        raise PreflightRejected("invalid server binding")
    if not (_uuid(binding.id) and _uuid(binding.draft_id)
            and type(binding.kind) is str and binding.kind in KINDS
            and binding.actor_id == binding.author_id
            and all(_positive_int(getattr(binding, k)) for k in
                    ("employer_id", "actor_id", "author_id", "patient_id", "revision"))
            and all(_hash(getattr(binding, k)) for k in
                    ("draft_sha256", "request_sha256", "context_sha256", "preview_sha256"))):
        raise PreflightRejected("invalid server binding")
    try:
        for k in ServerBinding.__dataclass_fields__:
            value = getattr(binding, k)
            if type(proof[k]) is not type(value) or proof[k] != value:
                raise PreflightRejected("evidence binding mismatch")
        confirmed, expires, size = proof["confirmed_at"], proof["expires_at"], proof["preview_size"]
    except (KeyError, TypeError, IndexError) as exc:
        raise PreflightRejected("incomplete evidence") from exc
    if not (_positive_int(confirmed) and _positive_int(expires)
            and confirmed <= now < expires):
        raise PreflightRejected("unconfirmed or expired evidence")
    if not (_positive_int(size) and size <= MAX_PDF_BYTES
            and type(content) is bytes and len(content) == size
            and content.startswith(b"%PDF-") and sha256(content).hexdigest() == binding.preview_sha256):
        raise PreflightRejected("preview bytes mismatch")
    import fitz
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if (doc.page_count < 1 or doc.needs_pass or doc.is_repaired
                    or doc.xref_get_key(-1, "Encrypt")[0] != "null"):
                raise PreflightRejected("invalid preview PDF")
    except (RuntimeError, ValueError) as exc:
        raise PreflightRejected("invalid preview PDF") from exc
    return CheckedPreview(content, binding.preview_sha256, size)
