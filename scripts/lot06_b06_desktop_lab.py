"""B06 synthetic Desktop proof contract. Never a real authenticator enrollment.
The authority owns the challenge and the pinned credential. Test RP/origin are
not production decisions. A software credential with UV bits is not human proof.
"""
import base64
import hashlib
import json
import secrets
import threading
import time
from dataclasses import asdict
from webauthn import verify_authentication_response

MODE="B06_SYNTHETIC_ONLY"
RP="localhost"
ORIGIN="https://localhost"
TTL=45


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode(value):
    if type(value) is not str or not 0<len(value)<=16384:
        raise ValueError("B06_ENCODING")
    raw=base64.urlsafe_b64decode(value+"="*(-len(value)%4))
    if encode(raw)!=value:
        raise ValueError("B06_ENCODING")
    return raw


class DesktopProof:
    def __init__(self,context,credential,*,clock=time.time):
        if type(credential) is not dict or set(credential)!={"cid","cose"}:
            raise ValueError("B06_CREDENTIAL_PIN")
        self.context=context
        self.cid=credential["cid"]
        if not 16<=len(decode(self.cid))<=1024:
            raise ValueError("B06_CREDENTIAL_ID")
        self.key=decode(credential["cose"])
        if not 16<=len(self.key)<=1024:
            raise ValueError("B06_KEY")
        self.clock=clock
        self.lock=threading.Lock()
        self.pending=None
        self.revoked=False
        self.used=False

    def challenge(self):
        with self.lock:
            if self.revoked or self.used:
                raise ValueError("B06_NO_CHALLENGE")
            now=int(self.clock())
            if self.pending is not None and now<self.pending[1]:
                raise ValueError("B06_CLOCK_ROLLBACK")
            if self.pending is None or now>=self.pending[2]:
                bound=json.dumps(asdict(self.context),sort_keys=True,separators=(",",":")).encode("ascii")
                value=hashlib.sha256(b"DC/B06/DESKTOP/LAB/v1\x00"+secrets.token_bytes(32)+bound).digest()
                self.pending=(value,now,now+TTL)
            return {"challenge":encode(self.pending[0]),"rp_id":RP,
                    "credential_id":self.cid,"expires_at":self.pending[2]}

    def revoke(self):
        # Only the trusted test controller may call this; no HTTP or pipe operation.
        with self.lock:
            self.revoked=True
            self.pending=None

    def authorize_and_issue(self,patient_id,credential,issue):
        with self.lock:
            now=int(self.clock())
            if (self.revoked or self.used or self.pending is None or
                not self.pending[1]<=now<self.pending[2] or type(patient_id) is not int or
                patient_id!=self.context.patient):
                raise ValueError("B06_AUTHORITY_POLICY")
            if (type(credential) is not dict or credential.get("id")!=self.cid or
                credential.get("rawId")!=self.cid or credential.get("type")!="public-key"):
                raise ValueError("B06_CREDENTIAL")
            response=credential.get("response")
            if type(response) is not dict:
                raise ValueError("B06_ASSERTION")
            client=json.loads(decode(response["clientDataJSON"]))
            if client.get("crossOrigin",False) is not False:
                raise ValueError("B06_CROSS_ORIGIN")
            result=verify_authentication_response(
                credential=credential,expected_challenge=self.pending[0],
                expected_rp_id=RP,expected_origin=ORIGIN,
                credential_public_key=self.key,credential_current_sign_count=0,
                require_user_verification=True)
            if result.credential_id!=decode(self.cid) or result.new_sign_count!=1:
                raise ValueError("B06_COUNTER_OR_ID")
            # Consume challenge before any side effect. No retry after ambiguous failure.
            self.used=True
            self.pending=None
            return issue(self.context)


# This is a signed LAB admission snapshot, NOT a second IAM or production grant.
# The trusted controller is deliberately separate from the backend SID and service.
# Revocation latches closed for the lifetime of this fresh, non-restartable fixture.
POLICY_DOMAIN=b"DC/B06/DESKTOP-POLICY/LAB/v1\x00"
POLICY_SOURCE="SYNTHETIC_CONTROLLER"
PROVENANCE="SOFTWARE_FIXTURE"
MAX_POLICY=8192
LAB_ROUTE="/lab/denial"
PRODUCT_REHEARSAL_ROUTE="/api/imaging/acquisition/denial"


def policy_bytes(body):
    return POLICY_DOMAIN+json.dumps(body,sort_keys=True,separators=(",",":"),
                                    ensure_ascii=True).encode("ascii")


def _unique(pairs):
    out={}
    for key,value in pairs:
        if key in out:
            raise ValueError("B06_POLICY_DUPLICATE")
        out[key]=value
    return out


class SignedDesktopPolicy:
    def __init__(self,path,public_key,client_sid,boundary,*,clock=time.time,expected_route=LAB_ROUTE):
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        self.path=Path(path)
        if not self.path.is_absolute() or type(public_key) is not str or len(public_key)!=64:
            raise ValueError("B06_POLICY_CONFIG")
        self.pin=Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
        self.client_sid=client_sid
        self.b=boundary
        if expected_route not in (LAB_ROUTE,PRODUCT_REHEARSAL_ROUTE):
            raise ValueError("B06_POLICY_PROFILE")
        self.expected_route=expected_route
        self.clock=clock
        self.closed=False
        self.high=0
        self.baseline=self._read()
        if self.baseline["active"] is not True or self.baseline["epoch"]!=1:
            raise ValueError("B06_POLICY_INITIAL")
        self.context=self.b.Context(**self.baseline["context"])
        self.credential=dict(self.baseline["credential"])

    def _read(self):
        if self.path.is_symlink() or not self.path.is_file():
            raise ValueError("B06_POLICY_PATH")
        with self.path.open("rb") as stream:
            raw=stream.read(MAX_POLICY+1)
        if len(raw)>MAX_POLICY:
            raise ValueError("B06_POLICY_SIZE")
        envelope=json.loads(raw,object_pairs_hook=_unique)
        if type(envelope) is not dict or set(envelope)!={"body","signature"}:
            raise ValueError("B06_POLICY_ENVELOPE")
        body=envelope["body"]
        if type(body) is not dict or set(body)!={"source","provenance","sid","context",
                "credential","epoch","active","issued","expires"}:
            raise ValueError("B06_POLICY_SCHEMA")
        signature=envelope["signature"]
        if type(signature) is not str or len(signature)!=128:
            raise ValueError("B06_POLICY_SIGNATURE")
        self.pin.verify(bytes.fromhex(signature),policy_bytes(body))
        now=int(self.clock())
        if (now<self.high or body["source"]!=POLICY_SOURCE or body["provenance"]!=PROVENANCE
            or body["sid"]!=self.client_sid or type(body["active"]) is not bool
            or type(body["epoch"]) is not int or body["epoch"]<1
            or type(body["issued"]) is not int or type(body["expires"]) is not int
            or not body["issued"]<=now<body["expires"] or not 0<body["expires"]-body["issued"]<=300):
            raise ValueError("B06_POLICY_INVALID")
        ctx=self.b.Context(**body["context"])
        if not self.b._context_valid(ctx) or ctx.route!=self.expected_route:
            raise ValueError("B06_POLICY_CONTEXT")
        cred=body["credential"]
        if type(cred) is not dict or set(cred)!={"cid","cose"}:
            raise ValueError("B06_POLICY_CREDENTIAL")
        if not 16<=len(decode(cred["cid"]))<=1024 or not 16<=len(decode(cred["cose"]))<=1024:
            raise ValueError("B06_POLICY_CREDENTIAL")
        self.high=now
        return body

    def require_active(self):
        if self.closed:
            raise ValueError("B06_POLICY_LATCHED")
        try:
            current=self._read()
            if current!=self.baseline or current["active"] is not True:
                raise ValueError("B06_POLICY_CHANGED")
        except Exception:
            self.closed=True
            raise
        return True


# Explicit, signed, terminal transition. The old document is not an ACK.
REVOCATION_DOMAIN=b"DC/B06/DESKTOP-REVOCATION/LAB/v1\x00"

def revocation_bytes(body):
    return REVOCATION_DOMAIN+json.dumps(body,sort_keys=True,separators=(",",":"),
                                       ensure_ascii=True).encode("ascii")

def revocation_body(baseline):
    return {"admission_digest":hashlib.sha256(policy_bytes(baseline)).hexdigest(),
            "epoch":2,"active":False}

def verify_revocation(policy,envelope,*,submission=True):
    if type(envelope) is not dict or set(envelope)!={"body","signature"}:
        raise ValueError("B06_REVOCATION_SCHEMA")
    body=envelope["body"]
    if type(body) is not dict or set(body)!={"admission_digest","epoch","active"} or type(body["epoch"]) is not int or body["active"] is not False or body!=revocation_body(policy.baseline):
        raise ValueError("B06_REVOCATION_BINDING")
    sig=envelope["signature"]
    if type(sig) is not str or len(sig)!=128:
        raise ValueError("B06_REVOCATION_SIGNATURE")
    policy.pin.verify(bytes.fromhex(sig),revocation_bytes(body))
    if submission:
        # Terminal revocation remains permitted after admission expiry.
        # No time-based reactivation or re-enrollment is allowed.
        if int(policy.clock())<policy.high:
            raise ValueError("B06_REVOCATION_CLOCK")
    raw=json.dumps(envelope,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
    return raw,hashlib.sha256(REVOCATION_DOMAIN+raw).hexdigest()
