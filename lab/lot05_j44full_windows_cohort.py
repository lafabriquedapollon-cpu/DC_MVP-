"""Native Windows 23-table synthetic roundtrip, no admission or activation."""
from contextlib import closing
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
from backend.services import windows_pair_acl_lab as acl
from lab.lot05_j44full_windows_envelope import root_for, environment
from lab.lot05_j44full_windows_pair import seed
from lab.lot05_j44a3_r3_photos import require, validate, NOW, PAST, FUTURE, check_schema
from lab.lot05_j44a2_schema import describe
from backend.services import offline_backup_runtime_lab as offline

MARKS=("EXACT_23_POPULATED","NATIVE_SEMANTIC_PREFLIGHT","SOURCE_ADMISSION_REFUSED",
       "ENCRYPTED_PAIR_READBACK","RESTORED_ALL_SCHEMA_ROWS","RESTORED_SEMANTIC_MEDIA",
       "RESTORED_ADMISSION_REFUSED","SOURCE_UNCHANGED_CLEANUP")
TERMINAL="J44COHORT_8_CHECKS_COMPLETE_NOT_ADMISSION"


def worker():
    from backend.core.runtime_safety import is_explicitly_isolated
    root=acl._root(Path(os.environ["DC_LAB_ROOT"]))
    db=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    require(os.environ.get("DC_LAB_ROOT")==str(root)
        and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
        and os.environ.get("DATABASE_URL")==f"sqlite:///{db}"
        and os.environ.get("MEDIA_ROOT")==str(media)
        and os.environ.get("DIGITALCROWN_USER_DATA_DIR")==str(root/"data")
        and os.environ.get("DIGITALCROWN_RUNTIME_DIR")==str(root/"runtime")
        and is_explicitly_isolated(os.environ["DATABASE_URL"]),"WINCOHORT_CONFIG")
    acl.assert_private_tree(root)
    from backend import database,models
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.services import backup_pair_lab as pair
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    key=sqlcipher_passphrase()
    lock=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    require(lock is not None,"WINCOHORT_LOCK")
    with lock:
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            check_schema(describe(c))
        seed(media)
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

        photo_base=[
            ("INSERT INTO patient_companion_emergency_photo_uploads(id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(901,upload_public,901,tenant,pid,photo_digest,len(photo_raw),2,"UPLOADING",PAST,SIGNED,FUTURE)),
        ]
        encrypted=[pc._encrypt_chunk(part,access_id=901,upload_id=upload_public,chunk_index=i) for i,part in enumerate(parts)]
        def chunk(i):
            return ("INSERT INTO patient_companion_emergency_photo_chunks(id,upload_id,chunk_index,chunk_sha256,content,created_at) VALUES (?,?,?,?,?,?)",(901+i,901,i,hashlib.sha256(parts[i]).hexdigest(),encrypted[i],BEFORE))
        full=photo_base+[chunk(1),chunk(0)]
        from lab.lot05_j44full_cohort import campaign
        campaign(root,db,media,key,base[2:]+consent_base+full,
                 tenant,pid,doc,files,validate,NOW,PAST)
        acl.assert_private_tree(root)


def launch():
    require(os.name=="nt" and os.environ.get("GITHUB_ACTIONS")=="true","WINCOHORT_LAB")
    root=root_for("cohort")
    try:
        env=environment(root,True)
        p=subprocess.run([sys.executable,"-B","-m","backend.scripts.ci_fresh_backend_rehearsal"],
                         env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        require(p.returncode==0 and "FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0" in p.stdout.splitlines(),"WINCOHORT_BASELINE")
        print("WINCOHORT_BASELINE_PASS",flush=True)
        # Redirect to private files, not inherited pipes. Poll only safe marker
        # lines; on timeout retain last checkpoint, kill the child tree.
        import time
        out=root/"diagnostic.stdout"
        err=root/"diagnostic.stderr"
        seen=0
        started=time.monotonic()
        with out.open("wb") as stdout, err.open("wb") as stderr:
            child=subprocess.Popen([sys.executable,"-B","-m","lab.lot05_j44full_windows_cohort","worker"],
                                   env=env,stdout=stdout,stderr=stderr)
            try:
                while True:
                    lines=out.read_text(encoding="utf-8",errors="replace").splitlines()
                    for line in lines[seen:]:
                        if re.fullmatch(r"(?:J44[A-Z0-9_]+_(?:PASS|HOLD|ONLY|RELEASE|ADMISSION)|R20DIAG_[A-Z_]+|WINPAIR_ACL_TIMING entries=\d+ elapsed_ms=\d+)",line):
                            print("DIAG "+line,flush=True)
                    seen=len(lines)
                    if child.poll() is not None:
                        break
                    if time.monotonic()-started>600:
                        print("R20DIAG_WORKER_TIMEOUT",flush=True)
                        raise TimeoutError("WINCOHORT_DIAGNOSTIC_TIMEOUT")
                    time.sleep(1)
            finally:
                if child.poll() is None:
                    subprocess.run(["taskkill","/PID",str(child.pid),"/T","/F"],capture_output=True,timeout=30)
                    child.wait(timeout=30)
        p=subprocess.CompletedProcess(child.args,child.returncode,
            out.read_text(encoding="utf-8",errors="replace"),err.read_text(encoding="utf-8",errors="replace"))
        for line in p.stderr.splitlines():
            if re.fullmatch(r"WINCOHORT_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|TRACE [a-z0-9_]+\.py [0-9]+)",line):
                print(line,flush=True)
        expected=["J44COHORT_"+m+"_PASS" for m in MARKS]+[TERMINAL]
        observed=[line for line in p.stdout.splitlines() if line.startswith("J44COHORT_")]
        from lab.lot05_j44full_admission import MARKS as ADMISSION_MARKS,TERMINAL as ADMISSION_TERMINAL
        expected_admission=["J44ADMIT_"+m+"_PASS" for m in ADMISSION_MARKS]+[ADMISSION_TERMINAL]
        observed_admission=[line for line in p.stdout.splitlines() if line.startswith("J44ADMIT_")]
        for line in observed_admission:
            if line in expected_admission:
                print(line,flush=True)
        require(observed_admission==expected_admission,"WINADMISSION_EXACT_EVIDENCE")
        from lab.lot05_j44full_iam_quarantine import MARKS as IAM_MARKS,TERMINAL as IAM_TERMINAL
        expected_iam=["J44IAM_"+m+"_PASS" for m in IAM_MARKS]+[IAM_TERMINAL]
        observed_iam=[line for line in p.stdout.splitlines() if line.startswith("J44IAM_")]
        for line in observed_iam:
            if line in expected_iam:
                print(line,flush=True)
        require(observed_iam==expected_iam,"WINIAM_EXACT_EVIDENCE")
        from lab.lot05_j44full_iam_persistent_lock import MARKS as LOCK_MARKS,TERMINAL as LOCK_TERMINAL
        expected_lock=["J44LOCK_"+m+"_PASS" for m in LOCK_MARKS]+[LOCK_TERMINAL]
        observed_lock=[line for line in p.stdout.splitlines() if line.startswith("J44LOCK_")]
        for line in observed_lock:
            if line in expected_lock:
                print(line,flush=True)
        require(observed_lock==expected_lock,"WINLOCK_EXACT_EVIDENCE")
        from lab.lot05_j44full_active_restore_lock import MARKS as ACTIVE_MARKS,TERMINAL as ACTIVE_TERMINAL
        expected_active=["J44ACTIVE_"+m+"_PASS" for m in ACTIVE_MARKS]+[ACTIVE_TERMINAL]
        observed_active=[line for line in p.stdout.splitlines() if line.startswith("J44ACTIVE_")]
        for line in observed_active:
            if line in expected_active:
                print(line,flush=True)
        require(observed_active==expected_active,"WINACTIVE_EXACT_EVIDENCE")
        from lab.lot05_j44full_restore_orchestration import MARKS as ORCH_MARKS,TERMINAL as ORCH_TERMINAL
        expected_orch=["J44ORCH_"+m+"_PASS" for m in ORCH_MARKS]+[ORCH_TERMINAL]
        observed_orch=[line for line in p.stdout.splitlines() if line.startswith("J44ORCH_")]
        for line in observed_orch:
            if line in expected_orch:
                print(line,flush=True)
        require(observed_orch==expected_orch,"WINORCH_EXACT_EVIDENCE")
        for line in observed:
            if line in expected:
                print(line,flush=True)
        require(p.returncode==0 and observed==expected,"WINCOHORT_EXACT_EVIDENCE")
        acl.assert_private_tree(root)
    finally:
        shutil.rmtree(root)
        require(not root.exists(),"WINCOHORT_CLEANUP")
        print("WINCOHORT_CLEANUP_PASS",flush=True)


if __name__=="__main__":
    if sys.argv[1:]==["worker"]:
        try:
            worker()
        except BaseException as exc:
            import traceback
            for frame in traceback.extract_tb(exc.__traceback__):
                name=Path(frame.filename).name
                if name in ("lot05_j44full_windows_cohort.py","lot05_j44full_cohort.py","lot05_j44full_admission.py","lot05_j44full_iam_quarantine.py","lot05_j44full_iam_persistent_lock.py","lot05_j44full_active_restore_lock.py","lot05_j44full_restore_orchestration.py","lot05_j44a3_r3_photos.py","windows_pair_acl_lab.py","backup_pair_lab.py","offline_backup_runtime_lab.py"):
                    print("WINCOHORT_TRACE "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
            print("WINCOHORT_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
            sys.exit(1)
    else:
        launch()
