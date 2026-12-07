"""R22 family-D populated encrypted roundtrip and real consumer checks.

No release, no actual recovery/rebind, no server lifespan or network.
Active historical rights are evidence only; pre-revoked fixture rows
test existing consumers, not a product revocation transaction.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4
from datetime import datetime,timedelta,timezone
from contextlib import closing

GROUPS={"mobile":("device_tokens","mobile_bridge_contexts","mobile_paired_devices",
                  "mobile_passkey_credentials","mobile_push_subscriptions","mobile_webauthn_challenges",
                  "revoked_tokens","zka_pairing_tokens"),
        "station":("workstation_modes","workstation_pairing_codes","workstation_patient_sessions",
                   "workstation_security_policies"),
        "pocket":("patient_companion_accesses","patient_companion_identities","patient_companion_invitations",
                  "patient_companion_notification_receipts"),
        "remote":("patient_companion_cabinet_remote_keys","patient_companion_relay_bindings",
                  "patient_companion_relay_outbox","patient_companion_remote_keysets",
                  "patient_companion_remote_receipts","patient_companion_teleconsult_sessions",
                  "patient_companion_teleconsult_signals")}
COMMON=("REGISTRY","TWO_TENANTS","POPULATED","SOURCE_ADMISSION_REFUSED","PAIR_READBACK",
        "RESTORED_EXACT","RESTORED_ADMISSION_REFUSED","PRE_DB_HOLD","RESTART_HOLD",
        "READ_ONLY_CONSUMERS","EVIDENCE_UNCHANGED","NO_NETWORK")
EXTRA={"mobile":("REVOKED_DEVICE","BRIDGE_DENIED","UV_GATE","CHALLENGE_USED",
                 "CHALLENGE_EXPIRED","PUSH_REVOKED","REVOCATION_LEDGER"),
       "station":("STATION_SCOPE","REVOKED_STATION","SESSION_DENIED","PIN_NOT_CONFIGURED"),
       "pocket":("ACTIVE_CONTROL","REVOKED_IDENTITY","REVOKED_ACCESS","CROSS_SCOPE",
                 "INVITATION_REVOKED","INVITATION_EXPIRED","INVITATION_CONSUMED","RECEIPT_HISTORY"),
       "remote":("KEY_REVOKED","ACCESS_REVOKED","KEYSET_REVOKED","RELAY_INERT",
                 "REPLAY_LEDGER","TELECONSULT_CLOSED","SIGNAL_HISTORY")}
def need(ok,label):
    if not ok:
        raise AssertionError("R22_"+label)
def mark(label):
    print("R22_"+label+"_PASS",flush=True)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def uid():
    return str(uuid4())
def mkdir(p):
    if os.name=="nt":
        p.mkdir()
    else:
        p.mkdir(mode=0o700)

def network_guard():
    attempts=[]
    def audit(event,args):
        if event in ("socket.connect","socket.sendto","socket.getaddrinfo","socket.gethostbyname",
                     "socket.gethostbyaddr","socket.getnameinfo"):
            attempts.append(event)
            raise RuntimeError("R22_NETWORK_FORBIDDEN")
    sys.addaudithook(audit)
    return attempts

def guard():
    from backend.core.runtime_safety import is_explicitly_isolated
    root=Path(os.environ["DC_LAB_ROOT"])
    need(root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.resolve(strict=True)==root
         and root.name.startswith(("dc-j41-r22-","dc-j41-win-r22-"))
         and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and os.environ.get("DATABASE_URL")==f"sqlite:///{root/'fresh-rehearsal.db'}"
         and os.environ.get("MEDIA_ROOT")==str(root/"rehearsal-media")
         and os.environ.get("DIGITALCROWN_USER_DATA_DIR")==str(root/"data")
         and os.environ.get("DIGITALCROWN_RUNTIME_DIR")==str(root/"runtime")
         and is_explicitly_isolated(os.environ["DATABASE_URL"])
         and not os.environ.get("PATIENT_COMPANION_RELAY_URL")
         and not os.environ.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET"),"GUARD")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        from backend.services.offline_backup_runtime_lab import guard as old_guard
        need(old_guard()[0]==root,"POSIX_GUARD")
    return root

def seed(group,db):
    from backend import models
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    from backend.routers.patient_companion_common import LOCAL_BRIDGE_PROVIDER
    from backend.routers.patient_companion_pairing import token_hash,manual_code_hash
    now=datetime.utcnow()
    past=now-timedelta(days=1)
    future=now+timedelta(days=1)
    owners=[]
    def insert(table,**values):
        db.execute(models.Base.metadata.tables[table].insert().values(**values))
    for i in (1,2):
        owner=_make_user(db,f"r22-{group}-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R22-{group}-{i}")
        t,p=owner.id,patient.id
        revoked=now if i==2 else None
        d={"tenant":t,"patient":p,"identity":i,"access":i,"public":uid(),
           "device":uid(),"station":uid(),"cookie":"synthetic-"+uid(),
           "claim":"synthetic-"+uid(),"context":uid(),"jti":uid(),
           "challenge":uid(),"expired_challenge":uid(),"session":uid(),"signal":uid(),
           "sig":uid(),"enc":uid(),"binding":i,"keyset":i,"invites":[]}
        owners.append(d)
        if group=="mobile":
            insert("device_tokens",id=i,employer_id=t,fcm_token="synthetic-fcm-"+uid(),
                   platform="android",created_at=past,updated_at=past)
            insert("mobile_paired_devices",device_id=d["device"],user_id=t,employer_id=t,
                   client_public_key_hex="04"+"0"*128,refresh_jti=uid(),
                   revoked_at=revoked,created_at=past,last_seen_at=past)
            insert("zka_pairing_tokens",id=i,token=uid(),employer_id=t,user_id=t,
                   public_id=f"r22synthetic{i}",master_key="0"*64,role="DENTISTE",
                   expires_at=future,used_at=revoked,created_at=past)
            insert("mobile_bridge_contexts",id=i,context_key=d["context"],pairing_id=i,
                   employer_id=t,target_user_id=t,device_id=d["device"],resource_type="patient",
                   resource_id=p,created_at=past)
            insert("mobile_passkey_credentials",id=i,credential_id=uid(),user_id=t,employer_id=t,
                   device_id=d["device"],credential_public_key="synthetic-not-a-public-key",
                   sign_count=1,transports=[],credential_backed_up=False,created_at=past,
                   last_used_at=past,enabled_at=past if i==1 else None)
            for identifier,expires,used in ((d["challenge"],future,revoked),(d["expired_challenge"],past,None)):
                insert("mobile_webauthn_challenges",id=identifier,challenge_b64url="c3ludGhldGlj",
                       purpose="authentication",user_id=t,employer_id=t,device_id=d["device"],
                       expires_at=expires,used_at=used,created_at=past)
            insert("mobile_push_subscriptions",id=i,device_id=d["device"],user_id=t,employer_id=t,
                   endpoint="https://example.invalid/"+uid(),p256dh="synthetic",auth="synthetic",
                   platform="web",vapid_public_key="synthetic",created_at=past,updated_at=past)
            insert("revoked_tokens",jti=d["jti"],expires_at=future)
        elif group=="station":
            insert("workstation_modes",id=d["station"],employer_id=t,
                   token_hash=digest(d["cookie"]),display_name="SYNTHETIC",
                   default_experience="station",mode_revision=1,revoked_at=revoked,
                   created_at=past,updated_at=past)
            insert("workstation_pairing_codes",id=i,employer_id=t,code_hash=digest(uid()),
                   expires_at=future,used_at=revoked,created_by_user_id=t,created_at=past)
            insert("workstation_patient_sessions",id=d["session"],employer_id=t,
                   workstation_id=d["station"],claim_token_hash=digest(d["claim"]),
                   fallback_failed_attempts=0,created_at=past,expires_at=future,purged_at=revoked)
            insert("workstation_security_policies",employer_id=t,
                   owner_pin_hash="synthetic-not-a-password-hash" if i==1 else None,
                   pairing_failed_attempts=2,pairing_failure_window_started_at=now,
                   pairing_locked_until=future if i==2 else None,
                   updated_by_user_id=t,created_at=past,updated_at=past)
        else:
            insert("patient_companion_identities",id=i,provider=LOCAL_BRIDGE_PROVIDER,
                   subject="synthetic:"+uid(),created_at=past,revoked_at=revoked)
            insert("patient_companion_accesses",id=i,public_id=d["public"],identity_id=i,
                   employer_id=t,patient_id=p,relationship_type="SELF",created_at=past,
                   revoked_at=revoked)
            if group=="pocket":
                # Three distinct refusal causes plus an unused future invitation.
                for j,(expires,consumed,rev) in enumerate(((future,None,revoked),(past,None,None),
                                                            (future,now,None)),start=1):
                    token="synthetic-"+uid()
                    code=f"{i}{j}1234"
                    d["invites"].append(token)
                    insert("patient_companion_invitations",id=i*10+j,public_id=uid(),employer_id=t,
                           patient_id=p,token_hash=token_hash(token),manual_code_hash=manual_code_hash(code),
                           recipient_type="local_bridge",recipient_hash=digest(uid()),
                           relationship_type="SELF",created_by_user_id=t,created_at=past,
                           expires_at=expires,consumed_at=consumed,revoked_at=rev)
                insert("patient_companion_notification_receipts",id=i,access_id=i,employer_id=t,
                       patient_id=p,source_key="synthetic:"+uid(),read_at=past,
                       snoozed_until=future,created_at=past,updated_at=past)
            else:
                for use,kid in (("sig",d["sig"]),("enc",d["enc"])):
                    insert("patient_companion_cabinet_remote_keys",employer_id=t,kid=kid,key_use=use,
                           public_jwk_json="{}",protected_private_jwk_b64="synthetic-not-a-key",
                           status="ACTIVE" if i==1 else "REVOKED",created_at=past,revoked_at=revoked)
                insert("patient_companion_remote_keysets",id=i,public_id=uid(),access_id=i,
                       patient_signing_kid=uid(),patient_signing_public_jwk_json="{}",
                       patient_encryption_kid=uid(),patient_encryption_public_jwk_json="{}",
                       cabinet_signing_kid=d["sig"],cabinet_encryption_kid=d["enc"],
                       status="ACTIVE" if i==1 else "REVOKED",created_at=past,revoked_at=revoked)
                insert("patient_companion_relay_bindings",id=i,access_id=i,relay_url="https://example.invalid",
                       cabinet_inbox_id=uid(),patient_inbox_id=uid(),
                       protected_cabinet_read_cap_b64="synthetic",protected_patient_write_cap_b64="synthetic",
                       status="ACTIVE" if i==1 else "REVOKED",created_at=past,revoked_at=revoked)
                insert("patient_companion_relay_outbox",id=i,binding_id=i,source_envelope_id=uid(),
                       ack_envelope_id=uid(),blob="synthetic-not-an-envelope",created_at=past,delivered_at=None)
                insert("patient_companion_remote_receipts",id=i,access_id=i,message_id=uid(),
                       idempotency_key=uid(),operation="synthetic",
                       status="PROCESSING" if i==1 else "ACCEPTED",
                       response_json=None if i==1 else '{"synthetic":true}',
                       completed_at=revoked,created_at=past)
                insert("patient_companion_teleconsult_sessions",id=i,public_id=d["session"],access_id=i,
                       employer_id=t,patient_id=p,created_by_user_id=t,
                       state="WAITING_PATIENT" if i==1 else "EXPIRED",created_at=past,
                       expires_at=future if i==1 else past,ended_at=revoked,ended_by="SYSTEM" if i==2 else None)
                insert("patient_companion_teleconsult_signals",id=i,public_id=d["signal"],
                       session_id=i,client_signal_id=uid(),sender_kind="STAFF",sender_user_id=t,
                       signal_type="OFFER",payload_json='{"synthetic":true}',created_at=past)
    db.commit()
    return owners

def expect_http(code,fn):
    from fastapi import HTTPException
    try:
        fn()
    except HTTPException as exc:
        need(exc.status_code==code,"HTTP_STATUS")
    else:
        raise AssertionError("R22_EXPECTED_HTTP_DENIAL")
def expect_value(reason,fn):
    try:
        fn()
    except ValueError as exc:
        need(str(exc)==reason,"VALUE_REASON")
    else:
        raise AssertionError("R22_EXPECTED_VALUE_DENIAL")

def consumers(group,db,owners):
    from backend import models
    from fastapi import Request,Response
    a,b=owners
    user_a=db.get(models.User,a["tenant"])
    user_b=db.get(models.User,b["tenant"])
    def req(cookie=None):
        from backend.routers.workstation_mode import WORKSTATION_COOKIE
        headers=[] if cookie is None else [(b"cookie",f"{WORKSTATION_COOKIE}={cookie}".encode())]
        return Request({"type":"http","method":"POST","scheme":"http","path":"/synthetic",
                        "headers":headers,"client":("127.0.0.1",12345),"server":("127.0.0.1",8765)})
    if group=="mobile":
        from backend.routers import mobile_legacy, mobile_resource_bridge
        from backend.services import mobile_biometric as bio
        from backend.services.mobile_push_service import send_push_for_alert_types
        from backend.security import SECRET_KEY,ALGORITHM,token_blacklist
        from backend.core.key_material import MOBILE_KEY_VERSION
        from jose import jwt
        def bearer(d):
            return "Bearer "+jwt.encode({"sub":str(d["tenant"]),"tenant_id":d["tenant"],
                   "device_id":d["device"],"type":"mobile","mobile_key_version":MOBILE_KEY_VERSION,
                   "jti":uid(),"exp":datetime.now(timezone.utc)+timedelta(minutes=10)},
                   SECRET_KEY,algorithm=ALGORITHM)
        expect_http(401,lambda:mobile_legacy._decode_mobile_identity(bearer(b),db))
        mark("REVOKED_DEVICE")
        expect_http(401,lambda:mobile_resource_bridge._validated_mobile_context(db,bearer(b),b["context"]))
        mark("BRIDGE_DENIED")
        cred=bio.credential_for_device(db,user_id=a["tenant"],employer_id=a["tenant"],device_id=a["device"])
        need(cred is not None and cred.enabled_at is not None,"UV_FIXTURE")
        expect_http(423,lambda:bio.require_bound_biometric_uv({"type":"mobile"},cred,active=True))
        bio.require_bound_biometric_uv({"type":"mobile","biometric_uv":True,
                                      "biometric_binding":bio.credential_uv_binding(cred)},cred,active=True)
        mark("UV_GATE")
        def consume(d,challenge):
            return bio.consume_challenge(db,challenge_id=challenge,purpose="authentication",
                   user_id=d["tenant"],employer_id=d["tenant"],device_id=d["device"])
        expect_http(410,lambda:consume(b,b["challenge"]))
        mark("CHALLENGE_USED")
        expect_http(410,lambda:consume(a,a["expired_challenge"]))
        mark("CHALLENGE_EXPIRED")
        need(send_push_for_alert_types(db,b["tenant"],["synthetic-alert"])==0,"PUSH")
        mark("PUSH_REVOKED")
        need(token_blacklist.is_revoked(b["jti"],db) and not token_blacklist.is_revoked(uid(),db),"LEDGER")
        mark("REVOCATION_LEDGER")
    elif group=="station":
        from backend.routers import workstation_mode as ws,station_patient_session as station
        need(ws._find_workstation(req(a["cookie"]),db,a["tenant"]).id==a["station"]
             and ws._find_workstation(req(a["cookie"]),db,b["tenant"]) is None,"STATION_SCOPE")
        mark("STATION_SCOPE")
        expect_http(423,lambda:ws.enforce_workstation_access_from_values(db=db,user=user_b,
                    workstation_cookie=b["cookie"],escape_cookie=None,session_jti=None))
        mark("REVOKED_STATION")
        expect_http(409,lambda:station.claim_station_patient_session(
                    station.StationPatientClaim(token=b["claim"],accessId=b["public"]),Response(),db,
                    identity=None))
        mark("SESSION_DENIED")
        expect_http(409,lambda:ws._require_pin(db,user_b,"1234"))
        mark("PIN_NOT_CONFIGURED")
    elif group=="pocket":
        from backend.models_patient_companion import PatientCompanionIdentity,PatientCompanionAccess
        from backend.models_patient_companion_notifications import PatientCompanionNotificationReceipt
        from backend.routers import patient_companion_common as pc,patient_companion_pairing as pairing
        ia=db.get(PatientCompanionIdentity,a["identity"]); ib=db.get(PatientCompanionIdentity,b["identity"])
        aa=db.get(PatientCompanionAccess,a["access"]); ab=db.get(PatientCompanionAccess,b["access"])
        need(pc._patient_device_identity(pc.create_patient_device_token(ia,aa),db).id==ia.id,"ACTIVE_CONTROL")
        mark("ACTIVE_CONTROL")
        expect_http(401,lambda:pc._patient_device_identity(pc.create_patient_device_token(ib,ab),db))
        mark("REVOKED_IDENTITY")
        expect_http(404,lambda:pc.principal_for_access(db,ib,b["public"]))
        mark("REVOKED_ACCESS")
        expect_http(404,lambda:pc.principal_for_access(db,ia,b["public"]))
        mark("CROSS_SCOPE")
        for i,label in enumerate(("INVITATION_REVOKED","INVITATION_EXPIRED","INVITATION_CONSUMED")):
            expect_http(400,lambda:pairing.pair_local_patient_device(
                        pairing.LocalPairRequest(token=b["invites"][i]),req(),Response(),db))
            mark(label)
        receipt=db.get(PatientCompanionNotificationReceipt,b["access"])
        need(receipt.access_id==ab.id and receipt.employer_id==ab.employer_id
             and receipt.patient_id==ab.patient_id and receipt.read_at is not None,"HISTORY")
        mark("RECEIPT_HISTORY")
    else:
        from backend.models_patient_companion import (PatientCompanionAccess,PatientCompanionRemoteKeyset,
            PatientCompanionRelayBinding,PatientCompanionRemoteReceipt,PatientCompanionTeleconsultSession,
            PatientCompanionTeleconsultSignal)
        from backend.services import patient_companion_remote_worker as remote,patient_companion_relay_worker as relay
        from backend.services import patient_companion_remote_receipts as receipts,patient_companion_teleconsultation as tele
        aa=db.get(PatientCompanionAccess,a["access"]); ab=db.get(PatientCompanionAccess,b["access"])
        ka=db.get(PatientCompanionRemoteKeyset,a["keyset"]); kb=db.get(PatientCompanionRemoteKeyset,b["keyset"])
        def remote_denied(fn):
            try:
                fn()
            except remote.RemoteTransportRejected:
                return
            raise AssertionError("R22_REMOTE_ALLOWED")
        need(remote._cabinet_key(db,employer_id=a["tenant"],kid=a["sig"],key_use="sig").kid==a["sig"],"KEY_CONTROL")
        remote_denied(lambda:remote._cabinet_key(db,employer_id=b["tenant"],kid=b["sig"],key_use="sig"))
        mark("KEY_REVOKED")
        remote_denied(lambda:remote.process_remote_envelope(db,access=ab,keyset=kb,compact_jwe="synthetic"))
        mark("ACCESS_REVOKED")
        remote_denied(lambda:remote.process_remote_envelope(db,access=aa,keyset=kb,compact_jwe="synthetic"))
        mark("KEYSET_REVOKED")
        binding=db.get(PatientCompanionRelayBinding,b["binding"])
        # No transport client or unprotect function can be reached on revoked binding.
        need(relay._active_keyset(db,binding)==(None,None)
             and relay.process_relay_binding_once(db,binding=binding,client=None)==
                 {"processed":0,"delivered":0,"invalid":0},"RELAY")
        mark("RELAY_INERT")
        expect_value("remote command result is not complete",
                     lambda:receipts.receipt_response(db.get(PatientCompanionRemoteReceipt,a["access"])))
        need(receipts.receipt_response(db.get(PatientCompanionRemoteReceipt,b["access"]))==
             {"status":"ACCEPTED","response":{"synthetic":True}},"RECEIPT")
        mark("REPLAY_LEDGER")
        session=db.get(PatientCompanionTeleconsultSession,b["access"])
        expect_value("SESSION_CLOSED",lambda:tele.add_signal(db,session,sender_kind="PATIENT",
                         sender_user_id=None,client_signal_id=uid(),signal_type="OFFER",payload={}))
        mark("TELECONSULT_CLOSED")
        signal=db.get(PatientCompanionTeleconsultSignal,b["access"])
        need(signal.session_id==session.id and signal.sender_user_id==b["tenant"]
             and signal.payload_json=='{"synthetic":true}',"SIGNAL_HISTORY")
        mark("SIGNAL_HISTORY")

def worker(group):
    from backend.services import offline_backup_runtime_lab as offline
    from backend.services import backup_pair_lab as pair
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from backend.core.restore_provenance import MARKER
    root=guard()
    attempts=network_guard()
    # Import complete recovered registry, never run lifespan or a server.
    from backend.main import app
    from backend import database,models
    from sqlalchemy import create_engine,text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    db=root/"fresh-rehearsal.db"
    key=sqlcipher_passphrase()
    media=root/"rehearsal-media"
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease:
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as con:
            schema=describe(con)
        check_schema(schema)
        names=[name for group_names in GROUPS.values() for name in group_names]
        need(len(names)==len(set(names))==23 and set(names)==set(FAMILIES["D"]) and set(names)<=set(schema),"REGISTRY")
        mark("REGISTRY")
        with database.SessionLocal() as session:
            owners=seed(group,session)
        database.engine.dispose()
        offline._sidecars(db)
        need(owners[0]["tenant"]!=owners[1]["tenant"] and owners[0]["patient"]!=owners[1]["patient"],"TENANTS")
        mark("TWO_TENANTS")
        source_hash=sha(db)
        source_schema,source_rows=offline.inventory(db,key,check_scope=False)
        expected=set(GROUPS[group])
        if group=="remote":
            expected.update(("patient_companion_accesses","patient_companion_identities"))
        need({t for t in names if source_rows[t]}==expected
             and all(len(source_rows[t])>=2 for t in expected),"POPULATED")
        mark("POPULATED")
        def refused(path):
            try:
                offline.inventory(path,key)
            except ValueError as exc:
                need(str(exc).startswith("OFFLINE_UNREVIEWED_POPULATED_TABLE:")
                     and str(exc).split(":",1)[1] in expected,"ADMISSION")
            else:
                raise AssertionError("R22_ADMISSION_ALLOWED")
        refused(db)
        mark("SOURCE_ADMISSION_REFUSED")
        data=root/"data"
        stage=data/"cabinet.db"
        stage_media=data/"media"
        backups=data/"backups"
        need(not any(p.exists() for p in (stage,stage_media,backups,data/"backup.key")),"STAGE")
        shutil.copyfile(db,stage)
        shutil.copytree(media,stage_media)
        mkdir(backups)
        args={"cabinet_id":uid(),"pair_id":uid(),"passphrase":key}
        built=pair.build_pair(root,**args)
        bundle=backups/("pair-"+args["pair_id"]+".zip")
        manifest=pair.verify_pair(root,**args)
        need(built["status"]==("LAB_PAIR_WINDOWS_READBACK_VERIFIED" if os.name=="nt" else "LAB_PAIR_VERIFIED")
             and not built["cabinet_backup_verified"] and built["sha256"]==sha(bundle)
             and manifest["inventory"]==pair._inventory(media),"PAIR")
        mark("PAIR_READBACK")
        archive_hash=sha(bundle)
        stage_hash=sha(stage)
        with pair._scratch_directory(prefix=".r22-readback-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(bundle,scratch)
            quarantine=scratch/"dc-restore-quarantine"
            mkdir(quarantine)
            create_marker(quarantine)
            restored=quarantine/"restored.db"
            restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            before=sha(restored)
            need(offline.inventory(restored,key,check_scope=False)==(source_schema,source_rows)
                 and pair._inventory(recovered)==manifest["inventory"],"RESTORED")
            mark("RESTORED_EXACT")
            refused(restored)
            mark("RESTORED_ADMISSION_REFUSED")
            probe(restored)
            mark("PRE_DB_HOLD")
            probe(restored)
            mark("RESTART_HOLD")
            # Direct read-only Session on isolated evidence; this is not application
            # startup and does not release quarantine or authorize a real request.
            engine=create_engine(database.engine.url.set(database=str(restored)),module=cipher,
                creator=lambda:offline._conn(restored,key),poolclass=NullPool,hide_parameters=True)
            try:
                with Session(engine) as session:
                    need(session.execute(text("PRAGMA query_only")).scalar()==1,"READ_ONLY")
                    consumers(group,session,owners)
            finally:
                engine.dispose()
            mark("READ_ONLY_CONSUMERS")
            offline._sidecars(restored)
            need(sha(restored)==before and offline.inventory(restored,key,check_scope=False)==(source_schema,source_rows)
                 and (quarantine/MARKER).read_bytes()==b"RESTORED_EVIDENCE_ONLY_V1\n"
                 and pair._inventory(recovered)==manifest["inventory"]
                 and sha(bundle)==archive_hash and sha(stage)==stage_hash and sha(db)==source_hash,
                 "IMMUTABLE")
        offline._sidecars(db)
        offline._sidecars(stage)
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        mark("EVIDENCE_UNCHANGED")
        need(not attempts,"NETWORK_ATTEMPTS")
        mark("NO_NETWORK")
    print("R22_"+group.upper()+"_COMPLETE_KEEP_HOLD",flush=True)

def baseline():
    # Catch at the LAB boundary, including import-time exceptions.
    # No raw exception messages, locals, paths or configuration in logs.
    attempts=network_guard()
    from backend.scripts.ci_v15_lot04_latin_fonts import provision
    provision()
    from backend.scripts.ci_fresh_backend_rehearsal import main
    main()
    need(not attempts,"BASELINE_NETWORK_ATTEMPTS")

def launch(group):
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-" if os.name=="nt" else "dc-j41-r22-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (root/name).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],
                         env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        allowed=re.compile(r"(?:PINNED_FONT_ASSETS_PASS 12 faces \+ notice|FASTAPI_IMPORT_PASS|OPERATOR_BASELINE_METADATA_PASS|PRINT_AUDIT_[A-Z_]+_PASS (?:count|tables)=\d+|SQLCIPHER_WRONG_KEY_DENIED_PASS|NONEMPTY_BASELINE_REFUSED_PASS|SYNTHETIC_FIXTURE_FK_INTEGRITY_PASS|FRESH_SQLCIPHER_BASELINE_PASS tables=\d+ revision=[a-z0-9]+ users=\d+ patients=\d+|R22_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R22_[A-Z_]+|ERRNO \d+|WINERROR \d+))")
        for line in p.stdout.splitlines()+p.stderr.splitlines():
            if allowed.fullmatch(line):
                print(line,flush=True)
        print("R22DIAG_BASELINE_EXIT "+str(p.returncode),flush=True)
        need(p.returncode==0 and "PINNED_FONT_ASSETS_PASS 12 faces + notice" in p.stdout.splitlines() and "FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0" in p.stdout.splitlines(),"BASELINE")
        print("R22_BASELINE_PASS",flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","worker",group],
                         env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R22_"+x+"_PASS" for x in COMMON[:9]+EXTRA[group]+COMMON[9:]]
        expected.append("R22_"+group.upper()+"_COMPLETE_KEEP_HOLD")
        observed=[line for line in p.stdout.splitlines() if line in expected]
        for line in observed:
            print(line,flush=True)
        for line in p.stderr.splitlines():
            if re.fullmatch(r"R22_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R22_[A-Z_]+)",line):
                print(line,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R22_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if len(sys.argv)==3 and sys.argv[1]=="worker" and sys.argv[2] in GROUPS:
            worker(sys.argv[2])
        elif sys.argv[1:]==["baseline"]:
            baseline()
        elif len(sys.argv)==2 and sys.argv[1] in GROUPS:
            launch(sys.argv[1])
        else:
            raise AssertionError("R22_GROUP")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R22_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R22_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        for attr,label in (("errno","ERRNO"),("winerror","WINERROR")):
            number=getattr(exc,attr,None)
            if isinstance(number,int) and number>=0:
                print("R22_SAFE_"+label+" "+str(number),file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R22_[A-Z_]+",str(exc)):
            print("R22_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
