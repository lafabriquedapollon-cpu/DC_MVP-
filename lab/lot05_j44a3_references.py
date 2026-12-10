"""J4.4-A3-R1: native LAB semantic reference preflight, not restore authorization.
No new runtime entry point, no whitelist extension, no clinical data.
"""
from contextlib import closing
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


def validate(c,now):
    require(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY_REQUIRED")
    require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"INTEGRITY")
    result=clinical(c)
    result["mobile"]=mobile(c,now)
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
        bound=[
            ("UPDATE zka_pairing_tokens SET used_at=? WHERE id=901",(PAST,)),
            ("INSERT INTO mobile_paired_devices(device_id,user_id,employer_id,client_public_key_hex,refresh_jti,created_at,last_seen_at) VALUES (?,?,?,?,?,?,?)",("fixture-device",tenant,tenant,"0"*130,"fixture-inert",PAST,PAST)),
            ("UPDATE mobile_bridge_contexts SET device_id=? WHERE id=901",("fixture-device",)),
        ]
        def read(path):
            with closing(offline._conn(path,key)) as c:
                return validate(c,NOW)

        def case(label,actions,error=None,use_bound=False):
            with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,base+(bound if use_bound else [])+actions)
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                if error:
                    expected_error(lambda:read(copy),"A3_"+error)
                else:
                    require(read(copy)=={"asset_parent":0,"document_analysis":1,"trash":1,"ortho_evidence":1,"mobile":1},"POSITIVE_ORACLE")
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
    print("J44A3_R1_26_CHECKS_COMPLETE_NOT_RESTORE_QUALIFICATION",flush=True)


if __name__=="__main__":
    main()
