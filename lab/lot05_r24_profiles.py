"""R24 bounded synthetic profiles. No production revocation API.
All edits are scoped to the target synthetic tenant inside the caller's
single SQLCipher transaction. History-only rows remain unchanged.
"""
from datetime import datetime,timedelta,timezone
from lab.lot05_r22_iam import seed,uid,expect_http,expect_value
from lab.lot05_r24_iam import need,mark

# (table, scope, changed columns, additional predicate, expected count)
SPECS={
 "mobile":(
  ("mobile_paired_devices","employer_id",{"revoked_at":"NOW"},"revoked_at IS NULL",1),
  ("zka_pairing_tokens","employer_id",{"used_at":"NOW"},"used_at IS NULL",1),
  ("mobile_passkey_credentials","employer_id",{"enabled_at":None},"enabled_at IS NOT NULL",1),
  ("mobile_webauthn_challenges","employer_id",{"used_at":"NOW"},"used_at IS NULL",2),
 ),
 "station":(
  ("workstation_modes","employer_id",{"revoked_at":"NOW"},"revoked_at IS NULL",1),
  ("workstation_pairing_codes","employer_id",{"used_at":"NOW"},"used_at IS NULL",1),
  ("workstation_patient_sessions","employer_id",{"purged_at":"NOW"},"purged_at IS NULL",1),
 ),
 "remote":(
  ("patient_companion_accesses","employer_id",{"revoked_at":"NOW"},"revoked_at IS NULL",1),
  ("patient_companion_cabinet_remote_keys","employer_id",{"status":"REVOKED","revoked_at":"NOW"},"revoked_at IS NULL",2),
  ("patient_companion_remote_keysets","access_id",{"status":"REVOKED","revoked_at":"NOW"},"revoked_at IS NULL",1),
  ("patient_companion_relay_bindings","access_id",{"status":"REVOKED","revoked_at":"NOW"},"revoked_at IS NULL",1),
  ("patient_companion_teleconsult_sessions","employer_id",{"state":"ENDED","ended_at":"NOW","ended_by":"SYSTEM"},"ended_at IS NULL",1),
 )
}

def clause(field):
    if field=="employer_id":
        return "employer_id=?"
    need(field=="access_id","PROFILE_SCOPE")
    return "access_id IN (SELECT id FROM patient_companion_accesses WHERE employer_id=?)"

def apply(c,group,tenant,now):
    for table,field,values,predicate,count in SPECS[group]:
        setters=",".join(k+"=?" for k in values)
        params=tuple(now if v=="NOW" else v for v in values.values())+(tenant,)
        need(c.execute("UPDATE "+table+" SET "+setters+" WHERE "+clause(field)+" AND "+predicate,params).rowcount==count,
             "PROFILE_ROW_COUNT")

def recover_write(c,group,tenant):
    table,field,values,predicate,count=SPECS[group][0]
    k=next(iter(values))
    need(c.execute("UPDATE "+table+" SET "+k+"=? WHERE "+clause(field)+" AND "+predicate,
                   ("2000-01-01 00:00:00",tenant)).rowcount==count,"RECOVERY_WRITE")

def verify_scope(c,d,group,a,b):
    for table,field,values,predicate,count in SPECS[group]:
        columns=[x[1] for x in c.execute("PRAGMA table_info("+table+")")]
        # All columns not named in the contract, all rows.
        select=",".join('"'+x+'"' for x in columns if x not in values)
        need(c.execute("SELECT "+select+" FROM "+table+" ORDER BY "+select).fetchall()==
             d.execute("SELECT "+select+" FROM "+table+" ORDER BY "+select).fetchall(),"PROFILE_HISTORY")
        # Independently compare every column of the unaffected cabinet.
        query="SELECT * FROM "+table+" WHERE "+clause(field)
        need(c.execute(query,(b["tenant"],)).fetchall()==d.execute(query,(b["tenant"],)).fetchall(),"PROFILE_OTHER_TENANT")
        # No remaining target row eligible for this transition.
        need(d.execute("SELECT count(*) FROM "+table+" WHERE "+clause(field)+" AND "+predicate,(a["tenant"],)).fetchone()==(0,),
             "PROFILE_TRANSITION")

def request(cookie=None):
    from fastapi import Request
    from backend.routers.workstation_mode import WORKSTATION_COOKIE
    headers=[] if cookie is None else [(b"cookie",f"{WORKSTATION_COOKIE}={cookie}".encode())]
    return Request({"type":"http","method":"POST","scheme":"http","path":"/synthetic",
                    "headers":headers,"client":("127.0.0.1",12345),"server":("127.0.0.1",8765)})

def mobile_bearer(d):
    from backend.security import SECRET_KEY,ALGORITHM
    from backend.core.key_material import MOBILE_KEY_VERSION
    from jose import jwt
    return "Bearer "+jwt.encode({"sub":str(d["tenant"]),"tenant_id":d["tenant"],
        "device_id":d["device"],"type":"mobile","mobile_key_version":MOBILE_KEY_VERSION,
        "jti":uid(),"exp":datetime.now(timezone.utc)+timedelta(minutes=30)},SECRET_KEY,algorithm=ALGORITHM)

def escape(d):
    from backend.security import SECRET_KEY,ALGORITHM
    from jose import jwt
    return jwt.encode({"type":"workstation_escape","wsid":d["station"],"tenant":d["tenant"],
        "rev":1,"sub":str(d["tenant"]),"sid":d["jti"],"exp":datetime.now(timezone.utc)+timedelta(minutes=30)},
        SECRET_KEY,algorithm=ALGORITHM)

def prepare(group,db,owners=None):
    from sqlalchemy import text
    from backend import models
    a,b=seed(group,db) if owners is None else owners
    # Reactivate the minimum B witness on the disposable source only.
    if group=="mobile":
        from backend.routers import mobile_legacy
        db.execute(text("UPDATE mobile_paired_devices SET revoked_at=NULL WHERE employer_id=:t"),{"t":b["tenant"]})
        db.commit()
        from backend.services import mobile_biometric as bio
        from backend.security import token_blacklist
        # The active A credential requires a bound UV claim. Preserve the
        # actual installed decoder and demonstrate its negative control.
        expect_http(423,lambda:mobile_legacy._decode_mobile_identity(mobile_bearer(a),db))
        cred=bio.credential_for_device(db,user_id=a["tenant"],employer_id=a["tenant"],device_id=a["device"])
        need(cred is not None and cred.enabled_at is not None,"MOBILE_UV_FIXTURE")
        raw,_=bio.issue_biometric_access_token(
            user=db.get(models.User,a["tenant"]),employer_id=a["tenant"],device_id=a["device"],
            binding=bio.credential_uv_binding(cred),mobile_epoch=token_blacklist.current_mobile_epoch(a["tenant"],db))
        ta,tb="Bearer "+raw,mobile_bearer(b)
        for d,token in ((a,ta),(b,tb)):
            need(mobile_legacy._decode_mobile_identity(token,db)[1]==d["tenant"],"MOBILE_ACTIVE")
    elif group=="station":
        from backend.routers import workstation_mode as ws
        db.execute(text("UPDATE workstation_modes SET revoked_at=NULL WHERE employer_id=:t"),{"t":b["tenant"]})
        db.commit()
        ta,tb=escape(a),escape(b)
        for d,token in ((a,ta),(b,tb)):
            need(ws._find_workstation(request(d["cookie"]),db,d["tenant"]).id==d["station"],"STATION_ACTIVE")
            ws.enforce_workstation_access_from_values(db=db,user=db.get(models.User,d["tenant"]),
                workstation_cookie=d["cookie"],escape_cookie=token,session_jti=d["jti"])
    else:
        from backend.services import patient_companion_remote_worker as remote,patient_companion_relay_worker as relay
        from backend.models_patient_companion import PatientCompanionRelayBinding
        db.execute(text("UPDATE patient_companion_accesses SET revoked_at=NULL WHERE employer_id=:t"),{"t":b["tenant"]})
        db.execute(text("UPDATE patient_companion_cabinet_remote_keys SET status='ACTIVE',revoked_at=NULL WHERE employer_id=:t"),{"t":b["tenant"]})
        for table in ("patient_companion_remote_keysets","patient_companion_relay_bindings"):
            db.execute(text("UPDATE "+table+" SET status='ACTIVE',revoked_at=NULL WHERE access_id=:i"),{"i":b["access"]})
        db.commit()
        ta=tb=None
        for d in (a,b):
            need(remote._cabinet_key(db,employer_id=d["tenant"],kid=d["sig"],key_use="sig").kid==d["sig"],"REMOTE_ACTIVE")
            access,keyset=relay._active_keyset(db,db.get(PatientCompanionRelayBinding,d["binding"]))
            need(access is not None and keyset is not None and access.employer_id==d["tenant"],"RELAY_ACTIVE")
    need(a["tenant"]!=b["tenant"],"TENANTS")
    return a,b,ta,tb

def consumers(group,db,a,b,ta,tb,emit=mark):
    from backend import models
    from fastapi import Response
    if group=="mobile":
        from backend.routers import mobile_legacy,mobile_resource_bridge
        from backend.services import mobile_biometric as bio
        from backend.services.mobile_push_service import send_push_for_alert_types
        expect_http(401,lambda:mobile_legacy._decode_mobile_identity(ta,db))
        expect_http(401,lambda:mobile_resource_bridge._validated_mobile_context(db,ta,a["context"]))
        emit("TARGET_CONSUMER_DENIED")
        cred=bio.credential_for_device(db,user_id=a["tenant"],employer_id=a["tenant"],device_id=a["device"])
        need(cred is not None and cred.enabled_at is None,"PASSKEY_DISABLED")
        expect_http(410,lambda:bio.consume_challenge(db,challenge_id=a["challenge"],purpose="authentication",
                    user_id=a["tenant"],employer_id=a["tenant"],device_id=a["device"]))
        need(send_push_for_alert_types(db,a["tenant"],["synthetic-alert"])==0,"PUSH")
        emit("SECONDARY_DENIED")
        need(mobile_legacy._decode_mobile_identity(tb,db)[1]==b["tenant"],"OTHER_MOBILE")
    elif group=="station":
        from backend.routers import workstation_mode as ws,station_patient_session as station
        need(ws._find_workstation(request(a["cookie"]),db,a["tenant"]) is None,"STATION_REVOKED")
        expect_http(423,lambda:ws.enforce_workstation_access_from_values(db=db,user=db.get(models.User,a["tenant"]),
            workstation_cookie=a["cookie"],escape_cookie=ta,session_jti=a["jti"]))
        emit("TARGET_CONSUMER_DENIED")
        expect_http(409,lambda:station.claim_station_patient_session(
            station.StationPatientClaim(token=a["claim"],accessId=a["public"]),Response(),db,identity=None))
        emit("SECONDARY_DENIED")
        need(ws._find_workstation(request(b["cookie"]),db,b["tenant"]).id==b["station"]
             and ws._find_workstation(request(b["cookie"]),db,a["tenant"]) is None,"OTHER_STATION")
        ws.enforce_workstation_access_from_values(db=db,user=db.get(models.User,b["tenant"]),
            workstation_cookie=b["cookie"],escape_cookie=tb,session_jti=b["jti"])
    else:
        from backend.models_patient_companion import (PatientCompanionAccess,PatientCompanionRemoteKeyset,
            PatientCompanionRelayBinding,PatientCompanionTeleconsultSession)
        from backend.services import patient_companion_remote_worker as remote,patient_companion_relay_worker as relay
        from backend.services import patient_companion_teleconsultation as tele
        def denied(fn):
            try:
                fn()
            except remote.RemoteTransportRejected:
                return
            raise AssertionError("R24_REMOTE_ACCEPTED")
        denied(lambda:remote._cabinet_key(db,employer_id=a["tenant"],kid=a["sig"],key_use="sig"))
        denied(lambda:remote.process_remote_envelope(db,access=db.get(PatientCompanionAccess,a["access"]),
            keyset=db.get(PatientCompanionRemoteKeyset,a["keyset"]),compact_jwe="synthetic"))
        emit("TARGET_CONSUMER_DENIED")
        binding=db.get(PatientCompanionRelayBinding,a["binding"])
        need(relay._active_keyset(db,binding)==(None,None) and
             relay.process_relay_binding_once(db,binding=binding,client=None)=={"processed":0,"delivered":0,"invalid":0},"RELAY_INERT")
        expect_value("SESSION_CLOSED",lambda:tele.add_signal(db,db.get(PatientCompanionTeleconsultSession,a["access"]),
            sender_kind="PATIENT",sender_user_id=None,client_signal_id=uid(),signal_type="offer",payload={}))
        emit("SECONDARY_DENIED")
        need(remote._cabinet_key(db,employer_id=b["tenant"],kid=b["sig"],key_use="sig").kid==b["sig"],"OTHER_KEY")
        access,keyset=relay._active_keyset(db,db.get(PatientCompanionRelayBinding,b["binding"]))
        need(access is not None and keyset is not None and access.employer_id==b["tenant"],"OTHER_RELAY")
    emit("OTHER_TENANT_ACTIVE")
