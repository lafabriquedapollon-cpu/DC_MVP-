"""J4.4-A3-R2: native LAB consent and semantic reference preflight, not restore authorization.
No new runtime entry point, no whitelist extension, no clinical data.
"""
from contextlib import closing
import base64
import io
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a2_schema import REGISTRY, describe, canonical
from lab.lot05_j44a_runtime import seed, expected_error

SCHEMA_SHA = "75740e1b1c29d70c380d4740d7929d064adf04ee042044ab38872d3cc915b638"
NOW = datetime(2030, 1, 1, 12)
PAST = "2030-01-01 11:59:00"
FUTURE = "2030-01-01 12:04:00"


def require(ok, reason):
    if not ok:
        raise ValueError("A3_" + reason)


def one(c, query, args, reason):
    rows = c.execute(query, args).fetchmany(2)
    require(len(rows) == 1, reason)
    return rows[0]


def patient(c, pid, tenant=None, active=False):
    owner, deleted = one(c, "SELECT employer_id,deleted_at FROM patients WHERE id=?", (pid,), "PATIENT_MISSING")
    require(tenant is None or owner == tenant, "PATIENT_TENANT")
    require(not active or deleted is None, "PATIENT_DELETED")
    return owner


def same_patient(c, table, rid, pid):
    require(table in {"clinical_assets","cephalo_analyses","panoramic_analyses","document_archives"}, "RESOURCE_TYPE")
    actual, = one(c, "SELECT patient_id FROM " + offline._id(table) + " WHERE id=?", (rid,), "RESOURCE_MISSING")
    require(actual == pid, "RESOURCE_PATIENT")


def timestamp(raw):
    try:
        v = datetime.fromisoformat(raw)
        return v.astimezone(timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    except (ValueError, TypeError, OverflowError):
        raise ValueError("A3_TIMESTAMP") from None


def mobile(c, now):
    # Conservative restore-preflight policy: expired or partially bound
    # contexts are refused, not purged or reactivated. This is not an IAM oracle.
    count = 0
    for pair, tenant, target, device, kind, resource, created in c.execute(
        "SELECT pairing_id,employer_id,target_user_id,device_id,resource_type,resource_id,created_at FROM mobile_bridge_contexts"
    ):
        owner, user, expiry, used, issued = one(c, "SELECT employer_id,user_id,expires_at,used_at,created_at FROM zka_pairing_tokens WHERE id=?", (pair,), "PAIR_MISSING")
        require((owner,user) == (tenant,target), "PAIR_BINDING")
        emp, active, archived, suspended, approval = one(c, "SELECT employer_id,is_active,is_archived,is_suspended,approval_status FROM users WHERE id=?", (target,), "TARGET_MISSING")
        require((emp if emp else target) == tenant, "TARGET_TENANT")
        require(active == 1 and archived == 0 and suspended == 0 and (target == tenant or approval == "approved"), "TARGET_INACTIVE")
        start,end,context_at = timestamp(issued),timestamp(expiry),timestamp(created)
        require(start <= context_at <= now < end, "PAIR_STALE")
        if device is not None:
            require(used is not None, "DEVICE_WITHOUT_CONSUMPTION")
            require(start <= timestamp(used) <= now and timestamp(used) < end, "PAIR_CONSUMPTION_TIME")
            du,dt,revoked = one(c, "SELECT user_id,employer_id,revoked_at FROM mobile_paired_devices WHERE device_id=?", (device,), "DEVICE_MISSING")
            require((du,dt) == (target,tenant), "DEVICE_BINDING")
            require(revoked is None, "DEVICE_REVOKED")
        else:
            require(used is None, "CONSUMED_UNBOUND")
        if kind == "patient":
            patient(c,resource,tenant,True)
        elif kind in ("panoramic","document"):
            table = {"panoramic":"panoramic_analyses","document":"document_archives"}[kind]
            pid, = one(c, "SELECT patient_id FROM " + offline._id(table) + " WHERE id=?", (resource,), "RESOURCE_MISSING")
            patient(c,pid,tenant,True)
            if kind == "document":
                status, = one(c,"SELECT status FROM document_archives WHERE id=?",(resource,),"RESOURCE_MISSING")
                require(status == "ACTIF","DOCUMENT_INACTIVE")
        elif kind == "appointment":
            pid, owner = one(c,"SELECT patient_id,employer_id FROM appointments WHERE id=?",(resource,),"RESOURCE_MISSING")
            require(owner == tenant,"APPOINTMENT_TENANT")
            if pid is not None:
                patient(c,pid,tenant,True)
        else:
            raise ValueError("A3_RESOURCE_TYPE")
        count += 1
    return count


def clinical(c):
    counts = {"asset_parent":0,"document_analysis":0,"trash":0,"ortho_evidence":0}
    for tenant,pid,parent in c.execute("SELECT employer_id,patient_id,parent_asset_id FROM clinical_assets"):
        patient(c,pid,tenant)
        if parent is not None:
            same_patient(c,"clinical_assets",parent,pid)
            owner, = one(c,"SELECT employer_id FROM clinical_assets WHERE id=?",(parent,),"RESOURCE_MISSING")
            require(owner == tenant,"ASSET_PARENT_TENANT")
            counts["asset_parent"] += 1
    for pid,aid,raw in c.execute("SELECT patient_id,analysis_id,clinical_data FROM document_archives"):
        if aid is not None:
            same_patient(c,"cephalo_analyses",aid,pid)
            counts["document_analysis"] += 1
        # Only the explicitly known top-level reference; other JSON is not certified.
        if raw is not None:
            try:
                obj = json.loads(raw)
            except (TypeError,ValueError):
                raise ValueError("A3_DOCUMENT_JSON") from None
            if isinstance(obj,dict) and obj.get("cephalo_analysis_id") is not None:
                ref = obj["cephalo_analysis_id"]
                require(type(ref) is int and ref > 0,"DOCUMENT_JSON_REFERENCE")
                same_patient(c,"cephalo_analyses",ref,pid)
                require(aid is None or aid == ref,"DOCUMENT_REFERENCE_CONFLICT")
    for modality,aid,pid in c.execute("SELECT modality,analysis_id,patient_id FROM imaging_trash_records"):
        require(modality in ("cephalo","panoramic"),"TRASH_MODALITY")
        patient(c,pid)
        same_patient(c,{"cephalo":"cephalo_analyses","panoramic":"panoramic_analyses"}[modality],aid,pid)
        counts["trash"] += 1
    for tp,tenant,pid,asset,ceph,pano in c.execute("SELECT ortho_timepoint_id,employer_id,patient_id,clinical_asset_id,cephalo_analysis_id,panoramic_analysis_id FROM ortho_timepoint_evidences"):
        patient(c,pid,tenant)
        case,to,pp = one(c,"SELECT ortho_case_id,employer_id,patient_id FROM ortho_timepoints WHERE id=?",(tp,),"TIMEPOINT_MISSING")
        require((to,pp)==(tenant,pid),"TIMEPOINT_BINDING")
        co,cp = one(c,"SELECT employer_id,patient_id FROM ortho_cases WHERE id=?",(case,),"CASE_MISSING")
        require((co,cp)==(tenant,pid),"CASE_BINDING")
        refs = [(t,r) for t,r in zip(("clinical_assets","cephalo_analyses","panoramic_analyses"),(asset,ceph,pano)) if r is not None]
        require(len(refs)==1,"EVIDENCE_CARDINALITY")
        same_patient(c,refs[0][0],refs[0][1],pid)
        if asset is not None:
            ao, = one(c,"SELECT employer_id FROM clinical_assets WHERE id=?",(asset,),"RESOURCE_MISSING")
            require(ao==tenant,"EVIDENCE_ASSET_TENANT")
        counts["ortho_evidence"] += 1
    return counts


def consent(c, files, now):
    """Historical evidence integrity, not current access or legal signature validity."""
    from fastapi import HTTPException
    from backend.services.patient_signature_png import validate_patient_signature_png
    counts = {"consent_requests":0,"consent_evidence":0}
    for rid,tenant,pid,doc,share,group,version,digest,size,status,created,expires,revoked in c.execute(
        "SELECT id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at,revoked_at FROM patient_companion_consent_requests"
    ):
        patient(c,pid,tenant)
        st,sp,kind,resource,grant_at,grant_revoked = one(c,
            "SELECT employer_id,patient_id,resource_type,resource_id,created_at,revoked_at FROM patient_companion_share_grants WHERE id=?", (share,), "CONSENT_SHARE_MISSING")
        require((st,sp,kind,resource)==(tenant,pid,"document",doc),"CONSENT_SHARE_BINDING")
        dp,dg,dv,dh,ds,path = one(c,
            "SELECT patient_id,document_group_id,version_number,file_hash,file_size,file_path FROM document_archives WHERE id=?", (doc,), "CONSENT_DOCUMENT_MISSING")
        require(dp==pid,"CONSENT_DOCUMENT_PATIENT")
        require((group,version,digest,size)==(dg,dv,dh,ds),"CONSENT_DOCUMENT_VERSION")
        rel=offline._reference_path(path,"")
        require(files.get(rel)==[size,digest],"CONSENT_DOCUMENT_BYTES")
        born=timestamp(created)
        require(timestamp(grant_at)<=born<=now,"CONSENT_CREATION_TIME")
        require(expires is None or born<timestamp(expires),"CONSENT_EXPIRY_TIME")
        require(status in ("PENDING","SIGNED","REVOKED"),"CONSENT_STATE")
        require((revoked is not None)==(status=="REVOKED"),"CONSENT_REVOCATION_STATE")
        require(revoked is None or born<=timestamp(revoked)<=now,"CONSENT_REVOCATION_TIME")
        proofs=c.execute("SELECT access_id,employer_id,patient_id,signature_png,signature_sha256,signature_size,signed_at FROM patient_companion_consent_evidence WHERE consent_request_id=?",(rid,)).fetchmany(2)
        require(len(proofs)==(1 if status=="SIGNED" else 0),"CONSENT_EVIDENCE_STATE")
        if proofs:
            access,et,ep,png,sha,n,signed=proofs[0]
            require((et,ep)==(tenant,pid),"CONSENT_EVIDENCE_BINDING")
            identity,at,ap,access_at,access_revoked=one(c,
                "SELECT identity_id,employer_id,patient_id,created_at,revoked_at FROM patient_companion_accesses WHERE id=?",(access,),"CONSENT_ACCESS_MISSING")
            require((at,ap)==(tenant,pid),"CONSENT_ACCESS_BINDING")
            identity_at,identity_revoked=one(c,"SELECT created_at,revoked_at FROM patient_companion_identities WHERE id=?",(identity,),"CONSENT_IDENTITY_MISSING")
            when=timestamp(signed)
            require(max(born,timestamp(access_at),timestamp(identity_at))<=when<=now,"CONSENT_SIGNED_TIME")
            require(expires is None or when<timestamp(expires),"CONSENT_SIGNED_EXPIRED")
            # Later revocation preserves historical evidence; earlier revocation invalidates it.
            for cutoff in (grant_revoked,access_revoked,identity_revoked):
                require(cutoff is None or when<timestamp(cutoff),"CONSENT_SIGNED_REVOKED")
            require(isinstance(png,bytes) and 0<len(png)<=2*1024*1024 and len(png)==n,"CONSENT_SIGNATURE_SIZE")
            require(hashlib.sha256(png).hexdigest()==sha,"CONSENT_SIGNATURE_HASH")
            try:
                validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(png).decode("ascii"))
            except HTTPException:
                raise ValueError("A3_CONSENT_SIGNATURE_PNG") from None
            counts["consent_evidence"]+=1
        counts["consent_requests"]+=1
    return counts


def validate(c,now,files):
    require(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY_REQUIRED")
    require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"INTEGRITY")
    result=clinical(c)
    result["mobile"]=mobile(c,now)
    result.update(consent(c,files,now))
    require(c.execute("PRAGMA foreign_key_check").fetchone() is None,"FK")
    return result


def mark(label):
    print("J44A3_"+label+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend import database, models
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from sqlcipher3 import dbapi2 as sqlcipher
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            physical=describe(c)
        require(set(physical)==REGISTRY|{"mobile_bridge_contexts"},"SCHEMA_TABLES")
        require(hashlib.sha256(canonical(physical).encode("ascii")).hexdigest()==SCHEMA_SHA,"SCHEMA_HASH")
        mark("EXACT_130_SCHEMA")
        seed()
        with database.SessionLocal() as session:
            other_owner=_make_user(session,"j44a3-other@example.invalid")
            _make_patient(session,other_owner.id,"J44A3-OTHER")
            session.commit()
        database.engine.dispose()
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            tenant,pid=c.execute("SELECT employer_id,id FROM patients ORDER BY id LIMIT 1").fetchone()
            other,otherpid=c.execute("SELECT employer_id,id FROM patients ORDER BY id DESC LIMIT 1").fetchone()
            pano,=c.execute("SELECT id FROM panoramic_analyses").fetchone()
            ceph,=c.execute("SELECT id FROM cephalo_analyses").fetchone()
            doc,=c.execute("SELECT id FROM document_archives").fetchone()
            asset,=c.execute("SELECT id FROM clinical_assets").fetchone()
            public_id,=c.execute("SELECT public_id FROM cabinet_configs WHERE owner_id=?",(tenant,)).fetchone()
            group,version,digest,size=c.execute("SELECT document_group_id,version_number,file_hash,file_size FROM document_archives WHERE id=?",(doc,)).fetchone()
        require(tenant!=other and pid!=otherpid,"FIXTURE_ISOLATION")
        refs,files=offline.references(db,media,key)
        require(len(refs)==8 and len(files)==7,"MEDIA_ORACLE")
        offline._sidecars(db)
        original=pair.archive._sha256(db)
        mark("ORIGINAL_MEDIA_REFERENCES")

        def write(path,actions):
            with closing(sqlcipher.connect(path.as_uri()+"?mode=rw",uri=True)) as c:
                c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                # Only intentional fault injection into disposable copies.
                c.execute("PRAGMA foreign_keys=OFF")
                for sql,args in actions:
                    c.execute(sql,args)
                c.commit()

        base=[
            ("INSERT INTO zka_pairing_tokens(id,token,employer_id,user_id,public_id,master_key,role,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?)",(901,"c.fixture-inert",tenant,tenant,public_id,"0"*64,"dentiste",FUTURE,PAST)),
            ("INSERT INTO mobile_bridge_contexts(id,context_key,pairing_id,employer_id,target_user_id,resource_type,resource_id,created_at) VALUES (?,?,?,?,?,?,?,?)",(901,"fixture-inert",901,tenant,tenant,"patient",pid,PAST)),
            ("INSERT INTO imaging_trash_records(id,modality,analysis_id,patient_id,deleted_at) VALUES (?,?,?,?,?)",(901,"cephalo",ceph,pid,PAST)),
            ("INSERT INTO ortho_cases(id,employer_id,patient_id,started_at,lifecycle_status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(901,tenant,pid,PAST,"ACTIVE",PAST,PAST)),
            ("INSERT INTO ortho_timepoints(id,ortho_case_id,employer_id,patient_id,ordinal,occurred_at,created_at) VALUES (?,?,?,?,?,?,?)",(901,901,tenant,pid,0,PAST,PAST)),
            ("INSERT INTO ortho_timepoint_evidences(id,ortho_timepoint_id,employer_id,patient_id,clinical_asset_id,created_at) VALUES (?,?,?,?,?,?)",(901,901,tenant,pid,asset,PAST)),
            ("UPDATE document_archives SET analysis_id=?,clinical_data=? WHERE id=?",(ceph,json.dumps({"cephalo_analysis_id":ceph}),doc)),
        ]
        from PIL import Image, ImageDraw
        from backend.services.patient_signature_png import validate_patient_signature_png
        img=Image.new("RGB",(64,64),"white")
        ImageDraw.Draw(img).line((8,8,50,50),fill="black",width=4)
        out=io.BytesIO()
        img.save(out,format="PNG")
        png=validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(out.getvalue()).decode("ascii"))
        png_sha=hashlib.sha256(png).hexdigest()
        SIGNED="2030-01-01 11:59:30"
        LATER="2030-01-01 11:59:45"
        BEFORE="2030-01-01 11:59:15"
        consent_base=[
            ("INSERT INTO patient_companion_identities(id,provider,subject,created_at) VALUES (?,?,?,?)",(901,"firebase","synthetic-only",PAST)),
            ("INSERT INTO patient_companion_accesses(id,public_id,identity_id,employer_id,patient_id,relationship_type,created_at) VALUES (?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000901",901,tenant,pid,"SELF",PAST)),
            ("INSERT INTO patient_companion_share_grants(id,public_id,employer_id,patient_id,resource_type,resource_id,created_at) VALUES (?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000902",tenant,pid,"document",doc,PAST)),
            ("INSERT INTO patient_companion_consent_requests(id,public_id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000903",tenant,pid,doc,901,group,version,digest,size,"SIGNED",PAST,FUTURE)),
            ("INSERT INTO patient_companion_consent_evidence(id,public_id,consent_request_id,access_id,employer_id,patient_id,signature_png,signature_sha256,signature_size,signed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000904",901,901,tenant,pid,png,png_sha,len(png),SIGNED)),
        ]
        appointment=[
            ("INSERT INTO appointments(id,clinical_revision,patient_id,datetime_start,duration_minutes,status,scheduling_type,reminder_sent,employer_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(901,0,pid,FUTURE,30,"PREVU","EXACT_TIME",0,tenant,PAST)),
            ("UPDATE mobile_bridge_contexts SET resource_type='appointment',resource_id=901",()),
        ]
        def parent_for(owner,p):
            return [
                ("INSERT INTO clinical_assets(id,employer_id,patient_id,asset_type,source_kind,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(902,owner,p,"PHOTO","UPLOAD",PAST,PAST)),
                ("UPDATE clinical_assets SET parent_asset_id=902 WHERE id=?",(asset,)),
            ]
        bound=[
            ("UPDATE zka_pairing_tokens SET used_at=? WHERE id=901",(PAST,)),
            ("INSERT INTO mobile_paired_devices(device_id,user_id,employer_id,client_public_key_hex,refresh_jti,created_at,last_seen_at) VALUES (?,?,?,?,?,?,?)",("fixture-device",tenant,tenant,"0"*130,"fixture-inert",PAST,PAST)),
            ("UPDATE mobile_bridge_contexts SET device_id=? WHERE id=901",("fixture-device",)),
        ]
        def read(path, media_files):
            with closing(offline._conn(path,key)) as c:
                return validate(c,NOW,media_files)

        def case(label,actions,error=None,use_bound=False,expected=None,corrupt_media=False,clinical_only=False):
            with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,base+consent_base+(bound if use_bound else [])+actions)
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                media_files=files
                if corrupt_media:
                    copied_media=Path(tmp)/"media"
                    shutil.copytree(media,copied_media)
                    (copied_media/"documents/fake.pdf").write_bytes(b"%PDF-1.4\n% ALTERED SYNTHETIC\n")
                    media_files=pair._inventory(copied_media)
                if clinical_only:
                    with closing(offline._conn(copy,key)) as c:
                        expected_error(lambda:clinical(c),"A3_"+error)
                elif error:
                    expected_error(lambda:read(copy,media_files),"A3_"+error)
                else:
                    oracle={"asset_parent":0,"document_analysis":1,"trash":1,"ortho_evidence":1,"mobile":1,"consent_requests":1,"consent_evidence":1}
                    oracle.update(expected or {})
                    require(read(copy,media_files)==oracle,"POSITIVE_ORACLE")
                offline._sidecars(copy)
                require(pair.archive._sha256(copy)==fingerprint,"FIXTURE_MUTATED")
                mark(label)

        case("PENDING_CONTEXT",[])
        case("BOUND_CONTEXT",[],use_bound=True)
        case("PANORAMIC_CONTEXT",[("UPDATE mobile_bridge_contexts SET resource_type='panoramic',resource_id=?",(pano,))])
        case("DOCUMENT_CONTEXT",[("UPDATE mobile_bridge_contexts SET resource_type='document',resource_id=?",(doc,))])
        case("ORPHAN_PAIR",[("UPDATE mobile_bridge_contexts SET pairing_id=999999",())],"PAIR_MISSING")
        case("PAIR_TENANT_MISMATCH",[("UPDATE zka_pairing_tokens SET employer_id=? WHERE id=901",(other,))],"PAIR_BINDING")
        case("PAIR_USER_MISMATCH",[("UPDATE zka_pairing_tokens SET user_id=? WHERE id=901",(other,))],"PAIR_BINDING")
        case("EXPIRED_PAIR",[("UPDATE zka_pairing_tokens SET expires_at=? WHERE id=901",(PAST,))],"PAIR_STALE")
        case("REVOKED_DEVICE",[("UPDATE mobile_paired_devices SET revoked_at=?",(PAST,))],"DEVICE_REVOKED",True)
        case("DEVICE_TENANT_MISMATCH",[("UPDATE mobile_paired_devices SET employer_id=?",(other,))],"DEVICE_BINDING",True)
        case("ORPHAN_DEVICE",[("UPDATE mobile_bridge_contexts SET device_id='missing'",())],"DEVICE_MISSING",True)
        case("CONSUMED_UNBOUND",[("UPDATE zka_pairing_tokens SET used_at=? WHERE id=901",(PAST,))],"CONSUMED_UNBOUND")
        case("ORPHAN_PATIENT",[("UPDATE mobile_bridge_contexts SET resource_id=999999",())],"PATIENT_MISSING")
        case("CROSS_TENANT_PATIENT",[("UPDATE mobile_bridge_contexts SET resource_id=?",(otherpid,))],"PATIENT_TENANT")
        case("UNKNOWN_RESOURCE",[("UPDATE mobile_bridge_contexts SET resource_type='unknown'",())],"RESOURCE_TYPE")
        case("ORPHAN_POLYMORPHIC",[("UPDATE mobile_bridge_contexts SET resource_type='panoramic',resource_id=999999",())],"RESOURCE_MISSING")
        case("TRASH_WRONG_PATIENT",[("UPDATE imaging_trash_records SET patient_id=?",(otherpid,))],"RESOURCE_PATIENT")
        case("TRASH_UNKNOWN_MODALITY",[("UPDATE imaging_trash_records SET modality='unknown'",())],"TRASH_MODALITY")
        case("ORTHO_WRONG_PATIENT",[("UPDATE ortho_timepoints SET patient_id=?",(otherpid,))],"TIMEPOINT_BINDING")
        case("ORTHO_CASE_TENANT",[("UPDATE ortho_cases SET employer_id=?",(other,))],"CASE_BINDING")
        case("DOCUMENT_JSON_ORPHAN",[("UPDATE document_archives SET clinical_data=?",(json.dumps({"cephalo_analysis_id":999999}),))],"RESOURCE_MISSING")
        case("DOCUMENT_JSON_INVALID",[("UPDATE document_archives SET clinical_data=?",(json.dumps({"cephalo_analysis_id":"1"}),))],"DOCUMENT_JSON_REFERENCE")

        case("R2_SIGNED_CONSENT",[])
        case("R2_PENDING_CONSENT",[("DELETE FROM patient_companion_consent_evidence",()),("UPDATE patient_companion_consent_requests SET status='PENDING'",())],expected={"consent_evidence":0})
        case("R2_REVOKED_PENDING_HISTORY",[("DELETE FROM patient_companion_consent_evidence",()),("UPDATE patient_companion_consent_requests SET status='REVOKED',revoked_at=?",(LATER,))],expected={"consent_evidence":0})
        case("R2_SIGNED_THEN_REVOKED_SHARE_ACCESS_IDENTITY",[("UPDATE patient_companion_share_grants SET revoked_at=?",(LATER,)),("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,)),("UPDATE patient_companion_identities SET revoked_at=?",(LATER,))])
        case("R2_SIGNED_MISSING_EVIDENCE",[("DELETE FROM patient_companion_consent_evidence",())],"CONSENT_EVIDENCE_STATE")
        case("R2_PENDING_WITH_EVIDENCE",[("UPDATE patient_companion_consent_requests SET status='PENDING'",())],"CONSENT_EVIDENCE_STATE")
        case("R2_SIGNED_REVOKED_REQUEST",[("UPDATE patient_companion_consent_requests SET revoked_at=?",(LATER,))],"CONSENT_REVOCATION_STATE")
        case("R2_SHARE_WRONG_TENANT",[("UPDATE patient_companion_share_grants SET employer_id=?",(other,))],"CONSENT_SHARE_BINDING")
        case("R2_SHARE_WRONG_RESOURCE",[("UPDATE patient_companion_share_grants SET resource_id=999999",())],"CONSENT_SHARE_BINDING")
        case("R2_SHARE_WRONG_TYPE",[("UPDATE patient_companion_share_grants SET resource_type='photo'",())],"CONSENT_SHARE_BINDING")
        case("R2_DOCUMENT_WRONG_PATIENT",[("UPDATE patient_companion_consent_requests SET employer_id=?,patient_id=?",(other,otherpid)),("UPDATE patient_companion_share_grants SET employer_id=?,patient_id=?",(other,otherpid))],"CONSENT_DOCUMENT_PATIENT")
        case("R2_DOCUMENT_VERSION_CHANGED",[("UPDATE patient_companion_consent_requests SET document_version=document_version+1",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_GROUP_CHANGED",[("UPDATE patient_companion_consent_requests SET document_group_id='other'",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_HASH_CHANGED",[("UPDATE patient_companion_consent_requests SET document_file_hash=?",("f"*64,))],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_SIZE_CHANGED",[("UPDATE patient_companion_consent_requests SET document_file_size=document_file_size+1",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_BYTES_CHANGED",[],"CONSENT_DOCUMENT_BYTES",corrupt_media=True)
        case("R2_EVIDENCE_WRONG_PATIENT",[("UPDATE patient_companion_consent_evidence SET patient_id=?",(otherpid,))],"CONSENT_EVIDENCE_BINDING")
        case("R2_ACCESS_WRONG_TENANT",[("UPDATE patient_companion_accesses SET employer_id=?",(other,))],"CONSENT_ACCESS_BINDING")
        case("R2_ACCESS_ORPHAN",[("UPDATE patient_companion_consent_evidence SET access_id=999999",())],"CONSENT_ACCESS_MISSING")
        case("R2_IDENTITY_ORPHAN",[("UPDATE patient_companion_accesses SET identity_id=999999",())],"CONSENT_IDENTITY_MISSING")
        case("R2_SIGNATURE_HASH",[("UPDATE patient_companion_consent_evidence SET signature_sha256=?",("f"*64,))],"CONSENT_SIGNATURE_HASH")
        case("R2_SIGNATURE_SIZE",[("UPDATE patient_companion_consent_evidence SET signature_size=signature_size+1",())],"CONSENT_SIGNATURE_SIZE")
        bad=b"not a PNG"
        case("R2_NON_PNG_WITH_MATCHING_HASH",[("UPDATE patient_companion_consent_evidence SET signature_png=?,signature_sha256=?,signature_size=?",(bad,hashlib.sha256(bad).hexdigest(),len(bad)))],"CONSENT_SIGNATURE_PNG")
        case("R2_SIGN_AFTER_EXPIRY",[("UPDATE patient_companion_consent_requests SET expires_at=?",(BEFORE,))],"CONSENT_SIGNED_EXPIRED")
        case("R2_SIGN_AFTER_SHARE_REVOKED",[("UPDATE patient_companion_share_grants SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_SIGN_AFTER_ACCESS_REVOKED",[("UPDATE patient_companion_accesses SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_SIGN_AFTER_IDENTITY_REVOKED",[("UPDATE patient_companion_identities SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_APPOINTMENT_CONTEXT",appointment)
        case("R2_APPOINTMENT_WRONG_TENANT",appointment+[("UPDATE appointments SET employer_id=? WHERE id=901",(other,))],"APPOINTMENT_TENANT")
        case("R2_APPOINTMENT_WRONG_PATIENT",appointment+[("UPDATE appointments SET patient_id=? WHERE id=901",(otherpid,))],"PATIENT_TENANT")
        case("R2_PARENT_ASSET",parent_for(tenant,pid),expected={"asset_parent":1})
        case("R2_PARENT_ASSET_WRONG_PATIENT",parent_for(other,otherpid),"RESOURCE_PATIENT")
        case("R2_EVIDENCE_CARDINALITY",[("PRAGMA ignore_check_constraints=ON",()),("UPDATE ortho_timepoint_evidences SET cephalo_analysis_id=?",(ceph,))],"EVIDENCE_CARDINALITY",clinical_only=True)
        case("R2_EVIDENCE_CARDINALITY_NATIVE_INTEGRITY",[("PRAGMA ignore_check_constraints=ON",()),("UPDATE ortho_timepoint_evidences SET cephalo_analysis_id=?",(ceph,))],"INTEGRITY")
        with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
            copy=Path(tmp)/"fixture.db"
            shutil.copyfile(db,copy)
            write(copy,base)
            expected_error(lambda:offline.inventory(copy,key),"OFFLINE_UNREVIEWED_POPULATED_TABLE:imaging_trash_records")
            mark("UNCHANGED_RESTORE_WHITELIST")
        require(offline.references(db,media,key)==(refs,files),"SOURCE_MEDIA_CHANGED")
        offline._sidecars(db)
        require(pair.archive._sha256(db)==original,"SOURCE_DB_CHANGED")
        mark("SOURCE_DB_MEDIA_UNCHANGED")
    print("J44A3_R2_60_CHECKS_COMPLETE_NOT_RESTORE_QUALIFICATION",flush=True)


if __name__=="__main__":
    main()
