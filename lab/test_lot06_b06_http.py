"""FUE-I: real loopback HTTP + same proof contract + SQLCipher/swtpm.
The TPM is a disposable emulator; the service/credential are software fixtures.
"""
import dataclasses
import pathlib
import shutil
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"lab"))
from test_lot06_b06_boundary import TpmWitness,b
from scripts.ci_j5_02c_recovery_lab import fixture,assertion
from scripts.lot06_b06_desktop_lab import DesktopProof,encode,decode,RP,ORIGIN
from scripts.lot06_b06_http_lab import loopback,load_router
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class Authority:
    def __init__(self,w,ctx,f,clock):
        self.w=w
        self.sk=Ed25519PrivateKey.generate()
        self.clock=clock
        self.proof=DesktopProof(ctx,{"cid":f[0],"cose":encode(f[1])},clock=clock)
        self.context=ctx
        self.last=None
        self.before_consume=None

    def challenge(self):
        return self.proof.challenge()

    def issue_desktop(self,patient_id,credential):
        def issue(ctx):
            seq,digest,prev,anchor=self.w.append("denial",dataclasses.asdict(ctx))
            now=int(self.clock())
            r=b.Receipt(ctx,1,seq,now,now+30,digest,prev,anchor)
            raw=b.canonical(r)
            self.last=(raw,self.sk.sign(raw))
            return {"payload":raw.hex(),"signature":self.last[1].hex()}
        return self.proof.authorize_and_issue(patient_id,credential,issue)

    def consume(self,payload,signature):
        if self.before_consume is not None:
            self.before_consume()
        # The witness is under authority control, not a client-supplied callback.
        return b.denial_status_lab(self.context,payload,signature,
            public_key=self.sk.public_key(),now=int(self.clock()),
            verify_durable_and_consume=self.w.consume)==403


class HttpTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="dc-b06-http-")
        self.addCleanup(tmp.cleanup)
        self.root=pathlib.Path(tmp.name)
        self.w=TpmWitness(self.root)
        self.addCleanup(self.w.tpm.close)
        self.ctx=b.Context(1,2,3,"lab-station","a"*64,"b"*64,"/lab/denial")
        self.f=fixture()
        self.now=int(time.time())
        self.a=Authority(self.w,self.ctx,self.f,lambda:self.now)

    def http(self):
        return loopback(boundary=b,expected=self.ctx,key=self.a.sk.public_key(),
                        authority=self.a,clock=lambda:self.now)

    def assertion(self,client,**kw):
        q=client.get("/lab/denial/challenge")
        self.assertEqual(q.status_code,200)
        self.assertEqual(q.json()["rp_id"],RP)
        return assertion(self.f,decode(q.json()["challenge"]),origin=kw.pop("origin",ORIGIN),
                         rp=kw.pop("rp",RP),flags=kw.pop("flags",5),count=1,**kw)

    def post(self,client,proof,patient=3):
        r=client.post("/lab/denial",json={"patient_id":patient,"credential":proof})
        self.assertFalse(r.json()["server_confirmed"])
        self.assertFalse(r.json()["clinical_enabled"])
        self.assertEqual(r.headers["cache-control"],"no-store")
        return r.status_code

    def test_real_http_nominal_and_replay(self):
        with self.http() as c:
            proof=self.assertion(c)
            self.assertEqual(self.post(c,proof),403)
            self.assertEqual(self.w.state()[1],"consumed")
            self.assertEqual(self.post(c,proof),503)

    def test_bad_origin_rp_uv_challenge_and_patient(self):
        with self.http() as c:
            for kw in ({"origin":"https://wrong.invalid"},{"rp":"wrong.invalid"},{"flags":1},
                       {"extra":{"challenge":"YQ"}},{"extra":{"crossOrigin":True}}):
                self.assertEqual(self.post(c,self.assertion(c,**kw)),503)
            proof=self.assertion(c)
            self.assertEqual(self.post(c,proof,patient=9),503)
            self.assertEqual(self.w.state()[1],"genesis")
            self.assertEqual(self.post(c,proof),403)

    def test_expired_and_revoked_challenge(self):
        with self.http() as c:
            proof=self.assertion(c)
            self.now+=46
            self.assertEqual(self.post(c,proof),503)
            proof=self.assertion(c)
            self.a.proof.revoke()
            self.assertEqual(self.post(c,proof),503)
            self.assertEqual(self.w.state()[1],"genesis")

    def test_unknown_credential_and_wrong_signature(self):
        with self.http() as c:
            q=c.get("/lab/denial/challenge").json()
            other=fixture()
            self.assertEqual(self.post(c,assertion(other,decode(q["challenge"]),
                             origin=ORIGIN,rp=RP,flags=5,count=1)),503)
            forged=(self.f[0],self.f[1],other[2])
            # Same credential ID but signature from another private key.
            self.assertEqual(self.post(c,assertion(forged,decode(q["challenge"]),
                             origin=ORIGIN,rp=RP,flags=5,count=1)),503)
            self.assertEqual(self.w.state()[1],"genesis")

    def test_rollback_between_signed_receipt_and_consume(self):
        old=self.root/"old.db"
        shutil.copyfile(self.w.path,old)
        self.a.before_consume=lambda:shutil.copyfile(old,self.w.path)
        with self.http() as c:
            proof=self.assertion(c)
            self.assertEqual(self.post(c,proof),503)
            self.assertEqual(self.post(c,proof),503)
        with self.assertRaises(ValueError):
            self.w.state()

    def test_concurrent_one_acceptance(self):
        with self.http() as c:
            proof=self.assertion(c)
            with ThreadPoolExecutor(max_workers=2) as workers:
                statuses=list(workers.map(lambda _:self.post(c,proof),range(2)))
            self.assertEqual(sorted(statuses),[403,503])
            self.assertEqual(self.w.state()[1],"consumed")

    def test_oversize_duplicate_fields_no_side_effect(self):
        with self.http() as c:
            for body in (b"x"*16385,b'{"patient_id":3,"patient_id":3,"credential":{}}'):
                self.assertEqual(c.post("/lab/denial",content=body,
                    headers={"content-type":"application/json"}).status_code,503)
            self.assertEqual(self.w.state()[1],"genesis")

    def test_red_software_authenticator_can_assert_uv(self):
        # Critical limitation: this success uses an exportable synthetic key.
        # It proves verifier behavior, never genuine human presence.
        with self.http() as c:
            self.assertEqual(self.post(c,self.assertion(c)),403)
        print("B06_RED_SOFTWARE_AUTHENTICATOR_UV_REPRODUCED",flush=True)

    def test_clock_rollback_refused(self):
        with self.http() as c:
            proof=self.assertion(c)
            self.now-=1
            self.assertEqual(self.post(c,proof),503)
            self.assertEqual(c.get("/lab/denial/challenge").status_code,503)
            self.assertEqual(self.w.state()[1],"genesis")

    def test_anchored_revocation_after_issue(self):
        # Trusted controller appends revocation before receipt consumption.
        self.a.before_consume=lambda:self.w.append("revoked",{"fixture":"revoked"})
        with self.http() as c:
            proof=self.assertion(c)
            self.assertEqual(self.post(c,proof),503)
            self.assertEqual(self.w.state()[1],"revoked")
            self.assertEqual(self.post(c,proof),503)

    def test_non_lab_factory_refused(self):
        with self.assertRaises(ValueError):
            load_router().make_lab_router(mode="production",boundary=b,expected=self.ctx,
                key=self.a.sk.public_key(),authority=self.a,clock=lambda:self.now)



class SignedPolicyTests(unittest.TestCase):
    def setUp(self):
        import json
        from scripts.lot06_b06_desktop_lab import SignedDesktopPolicy,policy_bytes,POLICY_SOURCE,PROVENANCE
        from cryptography.hazmat.primitives import serialization
        self.json=json
        self.Policy=SignedDesktopPolicy
        self.canonical=policy_bytes
        tmp=tempfile.TemporaryDirectory(prefix="dc-b06-policy-")
        self.addCleanup(tmp.cleanup)
        self.path=pathlib.Path(tmp.name)/"policy.json"
        self.sk=Ed25519PrivateKey.generate()
        self.pin=self.sk.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()
        self.now=1000
        f=fixture()
        self.ctx=b.Context(11,22,33,"lab-dynamic","a"*64,"b"*64,"/lab/denial")
        self.body={"source":POLICY_SOURCE,"provenance":PROVENANCE,"sid":"S-1-5-21-123-456-789-1001",
                   "context":dataclasses.asdict(self.ctx),"credential":{"cid":f[0],"cose":encode(f[1])},
                   "epoch":1,"active":True,"issued":1000,"expires":1100}
        self.publish(self.body)

    def publish(self,body,signer=None):
        self.path.write_text(self.json.dumps({"body":body,
            "signature":(signer or self.sk).sign(self.canonical(body)).hex()}),encoding="utf-8")

    def policy(self,**kwargs):
        return self.Policy(self.path,self.pin,kwargs.get("sid",self.body["sid"]),b,clock=lambda:self.now)

    def test_signed_binding_and_sid(self):
        policy=self.policy()
        self.assertEqual(policy.context,self.ctx)
        self.assertEqual(policy.credential,self.body["credential"])
        self.assertTrue(policy.require_active())
        with self.assertRaises(Exception):
            self.policy(sid="S-1-5-21-123-456-789-1002")

    def test_untrusted_signer_and_fabricated_provenance(self):
        self.publish(self.body,Ed25519PrivateKey.generate())
        with self.assertRaises(Exception):
            self.policy()
        self.publish({**self.body,"provenance":"HARDWARE_ATTESTED"})
        with self.assertRaises(Exception):
            self.policy()

    def test_revocation_then_snapshot_restore(self):
        policy=self.policy()
        self.publish({**self.body,"active":False,"epoch":2})
        with self.assertRaises(Exception):
            policy.require_active()
        self.publish(self.body)
        with self.assertRaises(Exception):
            policy.require_active()

    def test_expiry_and_clock_rollback(self):
        policy=self.policy()
        self.now=999
        with self.assertRaises(Exception):
            policy.require_active()
        self.now=1100
        with self.assertRaises(Exception):
            self.policy()

    def test_signed_identity_change_is_not_silent_rebind(self):
        policy=self.policy()
        self.publish({**self.body,"context":{**self.body["context"],"tenant":999},"epoch":2})
        with self.assertRaises(Exception):
            policy.require_active()
        self.assertEqual(policy.context,self.ctx)


    def test_revocation_domain_and_binding(self):
        from scripts.lot06_b06_desktop_lab import revocation_body,revocation_bytes,verify_revocation
        policy=self.policy()
        terminal=revocation_body(self.body)
        envelope={"body":terminal,"signature":self.sk.sign(revocation_bytes(terminal)).hex()}
        raw,digest=verify_revocation(policy,envelope)
        self.assertEqual(verify_revocation(policy,self.json.loads(raw),submission=False),(raw,digest))
        for altered in ({**terminal,"epoch":3},{**terminal,"active":True},
                        {**terminal,"admission_digest":"0"*64}):
            with self.assertRaises(Exception):
                verify_revocation(policy,{"body":altered,"signature":self.sk.sign(revocation_bytes(altered)).hex()})
        with self.assertRaises(Exception):
            verify_revocation(policy,{**envelope,"signature":self.sk.sign(self.canonical(terminal)).hex()})

    def test_revocation_after_expiry_is_terminal(self):
        from scripts.lot06_b06_desktop_lab import revocation_body,revocation_bytes,verify_revocation
        policy=self.policy()
        terminal=revocation_body(self.body)
        envelope={"body":terminal,"signature":self.sk.sign(revocation_bytes(terminal)).hex()}
        self.now=1101
        self.assertTrue(verify_revocation(policy,envelope)[1])
        with self.assertRaises(Exception):
            policy.require_active()


if __name__=="__main__":
    unittest.main(verbosity=2)
