"""J4.4-A3-R3: native LAB encrypted photo fragments and semantic reference preflight, not restore authorization.
No new runtime entry point, no whitelist extension, no clinical data.
"""
from contextlib import closing
import base64
import io
import random
import re
import uuid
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


def photos(c,now,files,media):
    from backend.services import patient_companion_emergency_photo as pc
    from backend.services import clinical_asset_storage as storage
    from backend.services import backup_pair_lab as pair
    counts={"photo_partial":0,"photo_assembled":0,"photo_received":0}
    for uid,public,access,tenant,pid,digest,size,n,status,asset,created,updated,expires,completed in c.execute(
        "SELECT id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,asset_id,created_at,updated_at,expires_at,completed_at FROM patient_companion_emergency_photo_uploads"
    ):
        patient(c,pid,tenant)
        identity,at,ap,access_at,revoked=one(c,"SELECT identity_id,employer_id,patient_id,created_at,revoked_at FROM patient_companion_accesses WHERE id=?",(access,),"PHOTO_ACCESS_MISSING")
        require((at,ap)==(tenant,pid),"PHOTO_ACCESS_BINDING")
        identity_at,identity_revoked=one(c,"SELECT created_at,revoked_at FROM patient_companion_identities WHERE id=?",(identity,),"PHOTO_IDENTITY_MISSING")
        require(pc._valid_uuid(public)==public,"PHOTO_UUID")
        require(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) is not None,"PHOTO_DIGEST_FORMAT")
        require(type(size) is int and 0<size<=pc.CLINICAL_PHOTO_MAX_BYTES and type(n) is int and 0<n<=pc.PC07_MAX_CHUNKS and n==(size+pc.PC07_CHUNK_BYTES-1)//pc.PC07_CHUNK_BYTES,"PHOTO_GEOMETRY")
        start,last,deadline=timestamp(created),timestamp(updated),timestamp(expires)
        require(max(timestamp(access_at),timestamp(identity_at))<=start<=last<=now and start<deadline,"PHOTO_TIME")
        require(status in ("UPLOADING","RECEIVED"),"PHOTO_STATE")
        chunks=c.execute("SELECT chunk_index,chunk_sha256,content,created_at FROM patient_companion_emergency_photo_chunks WHERE upload_id=? ORDER BY chunk_index",(uid,)).fetchmany(n+1)
        require(len(chunks)<=n,"PHOTO_CHUNK_COUNT")
        if status=="RECEIVED":
            require(asset is not None and completed is not None and not chunks,"PHOTO_RECEIVED_STATE")
            when=timestamp(completed)
            require(start<=when<=last and when<deadline,"PHOTO_COMPLETION_TIME")
            for cutoff in (revoked,identity_revoked):
                require(cutoff is None or when<timestamp(cutoff),"PHOTO_REVOKED")
            owner,ap,kind,source,ref,prov,key,fmt,sha,byte_size,stored=one(c,
                "SELECT employer_id,patient_id,asset_type,source_kind,source_ref,provenance_json,storage_key,storage_format,sha256,byte_size,stored_at FROM clinical_assets WHERE id=?",(asset,),"PHOTO_ASSET_MISSING")
            require((owner,ap)==(tenant,pid),"PHOTO_ASSET_BINDING")
            require((kind,source,ref)==("PHOTO","DEVICE_CAPTURE","PATIENT_COMPANION_EMERGENCY_PHOTO"),"PHOTO_ASSET_KIND")
            try:
                provenance=json.loads(prov)
            except (TypeError,ValueError):
                raise ValueError("A3_PHOTO_PROVENANCE") from None
            require(isinstance(provenance,dict) and all(provenance.get(k)==v for k,v in {"ingestion_channel":"PATIENT_COMPANION","capture_kind":"EMERGENCY_PHOTO","upload_id":public}.items()),"PHOTO_PROVENANCE")
            require(fmt=="AESGCM_V1" and isinstance(sha,str) and re.fullmatch(r"[0-9a-f]{64}",sha) is not None and type(byte_size) is int and 0<byte_size<=pc.CLINICAL_PHOTO_MAX_BYTES and stored is not None and key==storage._storage_key(tenant,sha),"PHOTO_ASSET_STORAGE")
            require(key in files,"PHOTO_MEDIA_MISSING")
            try:
                storage._read_verified_path(media/pair._safe_name(key),employer_id=tenant,digest=sha,byte_size=byte_size)
            except (storage.ClinicalAssetStorageError,OSError):
                raise ValueError("A3_PHOTO_MEDIA_INTEGRITY") from None
            # Original object digest cannot be recomputed after normalization and chunk deletion.
            counts["photo_received"]+=1
            continue
        require(asset is None and completed is None,"PHOTO_UPLOADING_STATE")
        require(now<deadline,"PHOTO_EXPIRED")
        require(revoked is None and identity_revoked is None,"PHOTO_REVOKED")
        seen=set()
        assembled=hashlib.sha256()
        total=0
        for index,sha,payload,chunk_at in chunks:
            require(type(index) is int and 0<=index<n and index not in seen,"PHOTO_CHUNK_INDEX")
            seen.add(index)
            require(start<=timestamp(chunk_at)<=last,"PHOTO_CHUNK_TIME")
            require(isinstance(payload,bytes) and 0<len(payload)<=pc.PC07_CHUNK_BYTES+64,"PHOTO_CHUNK_ENVELOPE")
            try:
                raw=pc._decrypt_chunk(payload,access_id=access,upload_id=public,chunk_index=index)
            except storage.ClinicalAssetStorageError:
                raise ValueError("A3_PHOTO_CHUNK_AUTH") from None
            expected=pc.PC07_CHUNK_BYTES if index<n-1 else size-pc.PC07_CHUNK_BYTES*(n-1)
            require(len(raw)==expected,"PHOTO_CHUNK_SIZE")
            require(hashlib.sha256(raw).hexdigest()==sha,"PHOTO_CHUNK_HASH")
            assembled.update(raw)
            total+=len(raw)
        if len(seen)==n:
            require(total==size and assembled.hexdigest()==digest,"PHOTO_OBJECT_HASH")
            counts["photo_assembled"]+=1
        else:
            # Out-of-order arrival and gaps are legitimate; object hash not yet provable.
            counts["photo_partial"]+=1
    require(c.execute("SELECT 1 FROM patient_companion_emergency_photo_chunks ch LEFT JOIN patient_companion_emergency_photo_uploads u ON u.id=ch.upload_id WHERE u.id IS NULL LIMIT 1").fetchone() is None,"PHOTO_CHUNK_ORPHAN")
    return counts


def validate(c,now,files,media):
    require(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY_REQUIRED")
    require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"INTEGRITY")
    result=clinical(c)
    result["mobile"]=mobile(c,now)
    result.update(consent(c,files,now))
    result.update(photos(c,now,files,media))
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
        from PIL import Image
        from backend.models_media_core import ClinicalAsset
        from backend.services import patient_companion_emergency_photo as pc
        from backend.services.clinical_photo_normalization import normalize_clinical_photo
        from backend.services.clinical_asset_storage import store_clinical_asset_bytes
        upload_public="00000000-0000-4000-8000-000000000907"
        out=io.BytesIO()
        Image.frombytes("RGB",(192,192),random.Random(707).randbytes(192*192*3)).save(out,format="PNG")
        photo_raw=out.getvalue()
        parts=[photo_raw[i:i+pc.PC07_CHUNK_BYTES] for i in range(0,len(photo_raw),pc.PC07_CHUNK_BYTES)]
        require(len(parts)==2,"PHOTO_FIXTURE_GEOMETRY")
        photo_digest=hashlib.sha256(photo_raw).hexdigest()
        normalized=normalize_clinical_photo(photo_raw)
        require(hashlib.sha256(normalized).hexdigest()!=photo_digest,"PHOTO_NORMALIZATION_FIXTURE")
        with database.SessionLocal() as session:
            owner=session.query(models.Patient).one()
            completed_asset=ClinicalAsset(employer_id=owner.employer_id,patient_id=owner.id,asset_type="PHOTO",source_kind="DEVICE_CAPTURE",source_ref="PATIENT_COMPANION_EMERGENCY_PHOTO",provenance_json={"ingestion_channel":"PATIENT_COMPANION","capture_kind":"EMERGENCY_PHOTO","upload_id":upload_public})
            session.add(completed_asset)
            session.flush()
            store_clinical_asset_bytes(session,employer_id=owner.employer_id,patient_id=owner.id,asset_id=completed_asset.id,content=normalized)
            completed_id=completed_asset.id
            completed_key=completed_asset.storage_key
            session.commit()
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
            asset,=c.execute("SELECT id FROM clinical_assets WHERE source_ref='PATIENT_PROFILE_PHOTO'").fetchone()
            public_id,=c.execute("SELECT public_id FROM cabinet_configs WHERE owner_id=?",(tenant,)).fetchone()
            group,version,digest,size=c.execute("SELECT document_group_id,version_number,file_hash,file_size FROM document_archives WHERE id=?",(doc,)).fetchone()
        require(tenant!=other and pid!=otherpid,"FIXTURE_ISOLATION")
        refs,files=offline.references(db,media,key)
        require(len(refs)==8 and len(files)==8 and refs["clinical_assets.storage_key"]==2,"MEDIA_ORACLE")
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
        def read(path, media_files, media_root):
            with closing(offline._conn(path,key)) as c:
                return validate(c,NOW,media_files,media_root)

        def case(label,actions,error=None,use_bound=False,expected=None,corrupt_media=False,clinical_only=False,corrupt_asset=False,missing_asset=False):
            with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,base+consent_base+(bound if use_bound else [])+actions)
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                media_files=files
                media_root=media
                if corrupt_media or corrupt_asset or missing_asset:
                    copied_media=Path(tmp)/"media"
                    shutil.copytree(media,copied_media)
                    if corrupt_media:
                        (copied_media/"documents/fake.pdf").write_bytes(b"%PDF-1.4\n% ALTERED SYNTHETIC\n")
                    elif corrupt_asset:
                        target=copied_media/completed_key
                        original_blob=target.read_bytes()
                        target.write_bytes(original_blob[:-1]+bytes([original_blob[-1]^1]))
                    else:
                        (copied_media/completed_key).unlink()
                    media_root=copied_media
                    media_files=pair._inventory(copied_media)
                if clinical_only:
                    with closing(offline._conn(copy,key)) as c:
                        expected_error(lambda:clinical(c),"A3_"+error)
                elif error:
                    expected_error(lambda:read(copy,media_files,media_root),"A3_"+error)
                else:
                    oracle={"asset_parent":0,"document_analysis":1,"trash":1,"ortho_evidence":1,"mobile":1,"consent_requests":1,"consent_evidence":1,"photo_partial":0,"photo_assembled":0,"photo_received":0}
                    oracle.update(expected or {})
                    require(read(copy,media_files,media_root)==oracle,"POSITIVE_ORACLE")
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

        # Native product AEAD, real normalized synthetic JPEG stored under the
        # product media encryption key. No remote handler, network, or activation.
        photo_base=[
            ("INSERT INTO patient_companion_emergency_photo_uploads(id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(901,upload_public,901,tenant,pid,photo_digest,len(photo_raw),2,"UPLOADING",PAST,SIGNED,FUTURE)),
        ]
        encrypted=[pc._encrypt_chunk(part,access_id=901,upload_id=upload_public,chunk_index=i) for i,part in enumerate(parts)]
        def chunk(i):
            return ("INSERT INTO patient_companion_emergency_photo_chunks(id,upload_id,chunk_index,chunk_sha256,content,created_at) VALUES (?,?,?,?,?,?)",(901+i,901,i,hashlib.sha256(parts[i]).hexdigest(),encrypted[i],BEFORE))
        full=photo_base+[chunk(1),chunk(0)]
        done=photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET status='RECEIVED',asset_id=?,completed_at=?",(completed_id,SIGNED))]
        case("R3_EMPTY_UPLOAD",photo_base,expected={"photo_partial":1})
        case("R3_GAPPED_UPLOAD",photo_base+[chunk(1)],expected={"photo_partial":1})
        case("R3_ASSEMBLED_REVERSE_INSERTION",full,expected={"photo_assembled":1})
        case("R3_RECEIVED_MEDIA",done,expected={"photo_received":1})
        case("R3_RECEIVED_LATER_REVOKED",done+[("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,))],expected={"photo_received":1})
        case("R3_EXPIRED",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET expires_at=?",(LATER,))],"PHOTO_EXPIRED")
        case("R3_REVOKED_UPLOADING",photo_base+[("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,))],"PHOTO_REVOKED")
        case("R3_WRONG_TENANT",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET employer_id=?,patient_id=?",(other,otherpid))],"PHOTO_ACCESS_BINDING")
        case("R3_ORPHAN_ACCESS",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET access_id=999999",())],"PHOTO_ACCESS_MISSING")
        case("R3_WRONG_GEOMETRY",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET chunk_count=1",())],"PHOTO_GEOMETRY")
        case("R3_OUT_OF_RANGE",full+[("UPDATE patient_companion_emergency_photo_chunks SET chunk_index=2 WHERE id=902",())],"PHOTO_CHUNK_INDEX")
        tampered=encrypted[0][:-1]+bytes([encrypted[0][-1]^1])
        case("R3_TAMPERED_CIPHERTEXT",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(tampered,))],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_UPLOAD_AAD",full+[("UPDATE patient_companion_emergency_photo_uploads SET public_id='00000000-0000-4000-8000-000000000908'",())],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_INDEX_AAD",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(encrypted[1],))],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_ACCESS_AAD",full+[
            ("INSERT INTO patient_companion_identities(id,provider,subject,created_at) VALUES (?,?,?,?)",(902,"firebase","synthetic-other",PAST)),
            ("INSERT INTO patient_companion_accesses(id,public_id,identity_id,employer_id,patient_id,relationship_type,created_at) VALUES (?,?,?,?,?,?,?)",(902,"00000000-0000-4000-8000-000000000909",902,tenant,pid,"SELF",PAST)),
            ("UPDATE patient_companion_emergency_photo_uploads SET access_id=902",())],"PHOTO_CHUNK_AUTH")
        case("R3_CHUNK_HASH",full+[("UPDATE patient_companion_emergency_photo_chunks SET chunk_sha256=? WHERE id=901",("f"*64,))],"PHOTO_CHUNK_HASH")
        short=pc._encrypt_chunk(parts[0][:-1],access_id=901,upload_id=upload_public,chunk_index=0)
        case("R3_CHUNK_SIZE",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(short,))],"PHOTO_CHUNK_SIZE")
        case("R3_OBJECT_HASH",full+[("UPDATE patient_companion_emergency_photo_uploads SET object_sha256=?",("f"*64,))],"PHOTO_OBJECT_HASH")
        case("R3_ORPHAN_CHUNK",[chunk(0)],"PHOTO_CHUNK_ORPHAN")
        case("R3_RECEIVED_WITH_CHUNK",done+[chunk(0)],"PHOTO_RECEIVED_STATE")
        case("R3_RECEIVED_NO_ASSET",done+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=NULL",())],"PHOTO_RECEIVED_STATE")
        case("R3_UPLOADING_WITH_ASSET",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=?",(completed_id,))],"PHOTO_UPLOADING_STATE")
        case("R3_WRONG_ASSET_KIND",done+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=?",(asset,))],"PHOTO_ASSET_KIND")
        case("R3_WRONG_PROVENANCE",done+[("UPDATE clinical_assets SET provenance_json='{}' WHERE id=?",(completed_id,))],"PHOTO_PROVENANCE")
        case("R3_MISSING_MEDIA",done,"PHOTO_MEDIA_MISSING",missing_asset=True)
        case("R3_CORRUPT_MEDIA",done,"PHOTO_MEDIA_INTEGRITY",corrupt_asset=True)
        case("R3_RECEIVED_WRONG_PATIENT",done+[
            ("INSERT INTO clinical_assets(id,employer_id,patient_id,asset_type,source_kind,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(903,other,otherpid,"PHOTO","DEVICE_CAPTURE",PAST,PAST)),
            ("UPDATE patient_companion_emergency_photo_uploads SET asset_id=903",())],"PHOTO_ASSET_BINDING")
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
    print("J44A3_R3_87_CHECKS_COMPLETE_NOT_RESTORE_QUALIFICATION",flush=True)


if __name__=="__main__":
    main()
