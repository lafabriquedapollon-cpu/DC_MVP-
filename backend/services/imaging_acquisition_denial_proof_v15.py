"""B06 denial/recovery boundary, LAB only. No route, issuer or clinical activation.

The caller must obtain expected context from trusted server-side identity/policy.
A signature alone is insufficient: the external authority must atomically verify
durability, current anchor, policy and consume the request nonce. This module
does not establish OS isolation or provision trust.
"""
from dataclasses import dataclass, asdict
import hashlib
import json
import re
from typing import Callable
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN = b"DC/B06/DENIAL/LAB/v1\x00"
HEX64 = re.compile(r"[0-9a-f]{64}")
MAX_RECEIPT = 4096
MAX_TTL = 60


@dataclass(frozen=True)
class Context:
    tenant: int
    staff: int
    patient: int
    station: str
    session_hash: str
    nonce: str
    route: str


@dataclass(frozen=True)
class Receipt:
    context: Context
    policy_epoch: int
    sequence: int
    issued: int
    expires: int
    ledger_digest: str
    previous_anchor: str
    anchor: str


def _positive(value):
    return type(value) is int and 0 < value < 2**63


def _digest(value):
    return type(value) is str and HEX64.fullmatch(value) is not None


def _context_valid(ctx):
    return (type(ctx) is Context
            and all(_positive(v) for v in (ctx.tenant, ctx.staff, ctx.patient))
            and type(ctx.station) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ctx.station)
            and _digest(ctx.session_hash) and _digest(ctx.nonce)
            and type(ctx.route) is str and re.fullmatch(r"/[a-zA-Z0-9/_-]{1,180}", ctx.route))


def next_anchor(previous, sequence, ledger_digest, policy_epoch):
    if not (_digest(previous) and _digest(ledger_digest)
            and _positive(sequence) and _positive(policy_epoch)):
        raise ValueError("B06_CHECKPOINT")
    data = json.dumps([sequence, ledger_digest, policy_epoch],
                      separators=(",", ":")).encode("ascii")
    commitment = hashlib.sha256(DOMAIN + data).digest()
    return hashlib.sha256(bytes.fromhex(previous) + commitment).hexdigest()


def _valid(receipt):
    return (type(receipt) is Receipt and _context_valid(receipt.context)
            and all(_positive(v) for v in (receipt.policy_epoch, receipt.sequence,
                                           receipt.issued, receipt.expires))
            and 0 < receipt.expires - receipt.issued <= MAX_TTL
            and _digest(receipt.ledger_digest)
            and _digest(receipt.previous_anchor) and _digest(receipt.anchor)
            and receipt.anchor == next_anchor(receipt.previous_anchor, receipt.sequence,
                                              receipt.ledger_digest, receipt.policy_epoch))


def canonical(receipt):
    if not _valid(receipt):
        raise ValueError("B06_INVALID_RECEIPT")
    return DOMAIN + json.dumps(asdict(receipt), sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True).encode("ascii")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("B06_DUPLICATE_FIELD")
        result[key] = value
    return result


def decode(payload):
    if type(payload) is not bytes or len(payload) > MAX_RECEIPT or not payload.startswith(DOMAIN):
        raise ValueError("B06_FRAME")
    body = json.loads(payload[len(DOMAIN):].decode("ascii"), object_pairs_hook=_unique)
    if type(body) is not dict or type(body.get("context")) is not dict:
        raise ValueError("B06_SCHEMA")
    receipt = Receipt(context=Context(**body.pop("context")), **body)
    if canonical(receipt) != payload:
        raise ValueError("B06_NONCANONICAL")
    return receipt


def checkpoint_matches(receipt, *, ledger_sequence, ledger_digest, observed_anchor,
                       policy_epoch):
    """Readback comparison only; never proves the observer's independence."""
    return bool(_valid(receipt)
                and type(ledger_sequence) is int and ledger_sequence == receipt.sequence
                and _digest(ledger_digest) and ledger_digest == receipt.ledger_digest
                and _digest(observed_anchor) and observed_anchor == receipt.anchor
                and type(policy_epoch) is int and policy_epoch == receipt.policy_epoch)


def denial_status_lab(expected: Context, payload: bytes, signature: bytes, *,
                      public_key: Ed25519PublicKey | None = None,
                      now: int, verify_durable_and_consume: Callable[[Receipt], bool] | None = None):
    """503 unless all checks pass; 403 is LAB evidence, never a clinical ACK.

    The callback is a trust boundary, not an ordinary backend plugin. It must
    atomically verify current policy, independently read durable ledger/anchor,
    and consume nonce under its own serialization. No fallback is allowed.
    """
    try:
        if not _context_valid(expected) or not _positive(now):
            return 503
        if not isinstance(public_key, Ed25519PublicKey) or not callable(verify_durable_and_consume):
            return 503
        if type(signature) is not bytes or len(signature) != 64:
            return 503
        receipt = decode(payload)
        if receipt.context != expected or not receipt.issued <= now < receipt.expires:
            return 503
        public_key.verify(signature, payload)
        if verify_durable_and_consume(receipt) is not True:
            return 503
        return 403
    except Exception:
        return 503


def preflight_lab(content, *, claimed_mime_type=None, original_filename=None):
    """Reuse the real Media Core parser. No ingestion, storage, identity or ACK."""
    from backend.services.clinical_asset_ingestion import validate_clinical_import_payload
    validated = validate_clinical_import_payload(
        content, claimed_mime_type=claimed_mime_type, original_filename=original_filename)
    return {"mime_type": validated.mime_type, "byte_size": len(validated.content),
            "upload_permitted": False, "server_confirmed": False,
            "status": "LAB_PREFLIGHT_ONLY"}
