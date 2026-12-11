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
