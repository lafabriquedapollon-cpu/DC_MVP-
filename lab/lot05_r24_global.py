"""R24 integrated two-tenant fixture and atomic revocation LAB.
All four surfaces share the same cabinet identities. This is not a product
revocation primitive, hardware anchor, or startup authorization.
"""
from datetime import datetime,timedelta
from lab.lot05_r22_iam import uid,digest,expect_http,GROUPS
from lab.lot05_r24_iam import need,mark
from lab.lot05_r24_profiles import SPECS,clause,prepare,consumers

def seed_global(db):
    group="global"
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
        insert("patient_companion_identities",id=i,provider=LOCAL_BRIDGE_PROVIDER,
               subject="synthetic:"+uid(),created_at=past,revoked_at=revoked)
        insert("patient_companion_accesses",id=i,public_id=d["public"],identity_id=i,
               employer_id=t,patient_id=p,relationship_type="SELF",created_at=past,
               revoked_at=revoked)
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

STAGES=("mobile","station","pocket","remote")
# Shared access table belongs to the pocket step; Remote uses it but does not
# revoke it twice. Retain the independently proven profile contracts.
GLOBAL_SPECS={
    "mobile":SPECS["mobile"],
    "station":SPECS["station"],
    "pocket":(SPECS["remote"][0],
        ("patient_companion_invitations","employer_id",{"revoked_at":"NOW"},
         "revoked_at IS NULL AND consumed_at IS NULL",2)),
    "remote":SPECS["remote"][1:],
}
TABLES={spec[0] for specs in GLOBAL_SPECS.values() for spec in specs}

def prepare_global(db):
    from sqlalchemy import text
    from backend.models_patient_companion import PatientCompanionIdentity,PatientCompanionAccess
    from backend.routers import patient_companion_common as pc
    a,b=seed_global(db)
    # Station session witnesses must not reuse the historical revoked mobile JTI.
    for owner in (a,b):
        owner["jti"]=uid()
    # Same active shared patient identity across A and B, as in Pocket pilot.
    db.execute(text("UPDATE patient_companion_accesses SET identity_id=:i,revoked_at=NULL WHERE id=:a"),
               {"i":a["identity"],"a":b["access"]})
    db.commit()
    tokens={}
    for group in ("mobile","station","remote"):
        _,_,ta,tb=prepare(group,db,owners=(a,b))
        tokens[group]=(ta,tb)
    identity=db.get(PatientCompanionIdentity,a["identity"])
    aa=db.get(PatientCompanionAccess,a["access"])
    ab=db.get(PatientCompanionAccess,b["access"])
    ta,tb=pc.create_patient_device_token(identity,aa),pc.create_patient_device_token(identity,ab)
    need(pc._patient_device_identity(ta,db).id==identity.id and pc._patient_device_identity(tb,db).id==identity.id
         and pc.principal_for_access(db,identity,a["public"])[0].employer_id==a["tenant"]
         and pc.principal_for_access(db,identity,b["public"])[0].employer_id==b["tenant"],"GLOBAL_POCKET_ACTIVE")
    tokens["pocket"]=(ta,tb)
    return a,b,tokens

def apply_stage(c,group,tenant,now):
    for table,field,values,predicate,count in GLOBAL_SPECS[group]:
        setters=",".join(k+"=?" for k in values)
        params=tuple(now if v=="NOW" else v for v in values.values())+(tenant,)
        need(c.execute("UPDATE "+table+" SET "+setters+" WHERE "+clause(field)+" AND "+predicate,params).rowcount==count,
             "GLOBAL_ROW_COUNT")

def verify_global(c,d,a,b):
    # Exact per-row expected state, not just absence of eligible rows.
    timestamps=set()
    for specs in GLOBAL_SPECS.values():
        for table,field,values,predicate,count in specs:
            info=c.execute("PRAGMA table_info("+table+")").fetchall()
            cols=[x[1] for x in info]
            pk=[x[1] for x in sorted((x for x in info if x[5]),key=lambda x:x[5])]
            need(bool(pk),"GLOBAL_PK")
            indices=[cols.index(k) for k in pk]
            def key(row):
                return tuple(row[i] for i in indices)
            before={key(row):row for row in c.execute("SELECT * FROM "+table)}
            after={key(row):row for row in d.execute("SELECT * FROM "+table)}
            eligible={key(row) for row in c.execute("SELECT * FROM "+table+" WHERE "+clause(field)+" AND "+predicate,(a["tenant"],))}
            need(before.keys()==after.keys() and len(eligible)==count,"GLOBAL_ROW_SET")
            for k,row in before.items():
                actual=after[k]
                if k not in eligible:
                    need(actual==row,"GLOBAL_OTHER_OR_HISTORY")
                    continue
                for i,col in enumerate(cols):
                    if col not in values:
                        need(actual[i]==row[i],"GLOBAL_UNCHANGED_COLUMN")
                    elif values[col]=="NOW":
                        need(row[i] is None and isinstance(actual[i],str) and datetime.fromisoformat(actual[i])>=datetime(2026,1,1),"GLOBAL_TIMESTAMP")
                        timestamps.add(actual[i])
                    else:
                        need(actual[i]==values[col],"GLOBAL_VALUE")
    need(len(timestamps)==1,"GLOBAL_SINGLE_TIMESTAMP")

def check_consumers(db,a,b,tokens):
    from backend.models_patient_companion import PatientCompanionIdentity
    from backend.routers import patient_companion_common as pc,patient_companion_pairing as pairing
    from lab.lot05_r24_profiles import request
    from fastapi import Response
    for group in ("mobile","station","remote"):
        ta,tb=tokens[group]
        consumers(group,db,a,b,ta,tb,emit=lambda label:mark(group.upper()+"_"+label))
    ta,tb=tokens["pocket"]
    identity=db.get(PatientCompanionIdentity,a["identity"])
    expect_http(401,lambda:pc._patient_device_identity(ta,db))
    expect_http(404,lambda:pc.principal_for_access(db,identity,a["public"]))
    mark("POCKET_TARGET_CONSUMER_DENIED")
    expect_http(400,lambda:pairing.pair_local_patient_device(
        pairing.LocalPairRequest(token=a["invites"][0]),request(),Response(),db))
    mark("POCKET_SECONDARY_DENIED")
    need(pc._patient_device_identity(tb,db).id==identity.id and
         pc.principal_for_access(db,identity,b["public"])[0].employer_id==b["tenant"],"GLOBAL_OTHER_POCKET")
    mark("POCKET_OTHER_TENANT_ACTIVE")
