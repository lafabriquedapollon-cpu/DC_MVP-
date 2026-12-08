"""R26: bounded B/C historical evidence and revoked-access convergence.
Synthetic CI only. No product admission, release, startup or re-enrolment.
Clinical fixture adapted from the exact J44 Windows pair seed to R24 tenant A.
"""
import base64,hashlib,io,json,os,random,re,shutil,subprocess,sys,tempfile
from hashlib import sha256
from contextlib import closing
from datetime import datetime,timedelta
from pathlib import Path
from uuid import uuid4
from lab.lot05_r22_iam import guard,network_guard,sha,mkdir,uid,expect_http
from lab.lot05_j44full_families import FAMILIES
from lab.lot05_r25_admission import report,no_authority,native_refused

MARKS=("BC_POPULATED","SOURCE_SEMANTICS","SOURCE_HOLD","PAIR_READBACK",
       "RESTORED_EXACT","RESTORED_SEMANTICS","PRE_DB_HOLD","ACTIVE_CONTROL",
       "TRASH_NEGATIVE","CONSENT_NEGATIVE","CHUNK_NEGATIVE","ACT_NEGATIVE","TEMPLATE_NEGATIVE",
       "GLOBAL_REVOCATION","BC_ROWS_IMMUTABLE","SIGNED_HISTORY","UPLOAD_REVOKED",
       "RECEIVED_HISTORY","SHARE_DENIED","CONSENT_DENIED","PHOTO_DENIED","OTHER_TENANT",
       "POST_HOLD","SOURCE_UNCHANGED","NO_NETWORK")

def need(ok,label):
    if not ok:
        raise AssertionError("R26_"+label)

def mark(label):
    print("R26_"+label+"_PASS",flush=True)

def refused(fn,reason):
    try:
        fn()
    except ValueError as exc:
        need(str(exc)==reason,"REFUSAL_REASON")
    else:
        raise AssertionError("R26_UNEXPECTED_ACCEPT")

def seed_clinical(media,a):
    from backend import database,models
    from backend.models_media_core import ClinicalAsset
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    with database.SessionLocal() as db:
        owner=db.get(models.User,a["tenant"])
        patient=db.get(models.Patient,a["patient"])
        need(patient.employer_id==owner.id,"CLINICAL_OWNER")
        asset=ClinicalAsset(employer_id=owner.id,patient_id=patient.id,asset_type="PHOTO",
            source_kind="UPLOAD",source_ref="PATIENT_PROFILE_PHOTO")
        db.add(asset)
        db.flush()
        store_clinical_asset_bytes(db,employer_id=owner.id,patient_id=patient.id,
            asset_id=asset.id,content=b"SYNTHETIC WINPAIR")
        patient.photo_url=f"/api/patients/{patient.id}/photo"
        cfg=models.CabinetConfig(owner_id=owner.id,is_initialized=True,
            nom_cabinet="WINPAIR SYNTHETIC",nom_praticien="WINPAIR SYNTHETIC")
        db.add(cfg)
        db.flush()
        def fake(name,content):
            path=media/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(content)
            return name
        cfg.logo_path=fake("clinics/"+cfg.public_id+"/logo.png",b"FAKE_LOGO")
        cfg.letterhead_path=fake("clinics/"+cfg.public_id+"/letterhead.png",b"FAKE_LETTERHEAD")
        fake("uploads/radios/ceph.png",b"FAKE_CEPH")
        fake("uploads/panoramic/pano.png",b"FAKE_PANO")
        db.add(models.CephaloAnalysis(patient_id=patient.id,image_original_path="radios/ceph.png"))
        db.add(models.PanoramicAnalysis(patient_id=patient.id,image_path="panoramic/pano.png"))
        import fitz
        with fitz.open() as doc:
            doc.new_page().insert_text((72,72),"SYNTHETIC WINPAIR")
            pdf=doc.tobytes()
        path=fake("documents/fake.pdf",pdf)
        thumb=fake("documents/fake-thumb.png",b"FAKE_THUMB")
        db.add(models.DocumentArchive(patient_id=patient.id,uploaded_by_id=owner.id,
            document_type=models.DocumentType.DOCUMENT_LIBRE,filename="fake.pdf",
            original_filename="fake.pdf",document_group_id=str(uuid4()),file_hash=sha256(pdf).hexdigest(),
            file_size=len(pdf),file_path="static/"+path,thumbnail_path="static/"+thumb))
        db.commit()
    database.engine.dispose()



def seed_bc(source,media,key,a):
    from backend import database,models,schemas
    from backend.seed_templates import get_classic_design
    from backend.models_media_core import ClinicalAsset
    from backend.services import backup_pair_lab as pair,offline_backup_runtime_lab as offline
    from backend.services import patient_companion_emergency_photo as pc
    from backend.services.clinical_photo_normalization import normalize_clinical_photo
    from backend.services.clinical_asset_storage import store_clinical_asset_bytes
    from backend.services.patient_signature_png import validate_patient_signature_png
    from PIL import Image,ImageDraw
    tenant,pid,access=a["tenant"],a["patient"],a["access"]
    now=datetime.utcnow()
    past=(now-timedelta(minutes=20)).isoformat(" ")
    signed=(now-timedelta(minutes=10)).isoformat(" ")
    future=(now+timedelta(hours=1)).isoformat(" ")
    active_public,completed_public=uid(),uid()
    out=io.BytesIO()
    Image.frombytes("RGB",(192,192),random.Random(707).randbytes(192*192*3)).save(out,format="PNG")
    raw=out.getvalue()
    parts=[raw[i:i+pc.PC07_CHUNK_BYTES] for i in range(0,len(raw),pc.PC07_CHUNK_BYTES)]
    need(len(parts)==2,"PHOTO_GEOMETRY")
    digest=sha256(raw).hexdigest()
    normalized=normalize_clinical_photo(raw)
    need(sha256(normalized).hexdigest()!=digest,"PHOTO_NORMALIZATION")
    with database.SessionLocal() as db:
        asset=ClinicalAsset(employer_id=tenant,patient_id=pid,asset_type="PHOTO",
            source_kind="DEVICE_CAPTURE",source_ref="PATIENT_COMPANION_EMERGENCY_PHOTO",
            provenance_json={"ingestion_channel":"PATIENT_COMPANION","capture_kind":"EMERGENCY_PHOTO","upload_id":completed_public})
        db.add(asset)
        db.flush()
        store_clinical_asset_bytes(db,employer_id=tenant,patient_id=pid,asset_id=asset.id,content=normalized)
        completed_id=asset.id
        db.commit()
    database.engine.dispose()
    img=Image.new("RGB",(64,64),"white")
    ImageDraw.Draw(img).line((8,8,50,50),fill="black",width=4)
    out=io.BytesIO()
    img.save(out,format="PNG")
    png=validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(out.getvalue()).decode("ascii"))
    cfg=schemas.DesignConfig.model_validate(get_classic_design()).model_dump(mode="json")
    with closing(pair._open_db(source,key)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=DELETE")
        c.execute("BEGIN IMMEDIATE")
        ceph,=c.execute("SELECT id FROM cephalo_analyses WHERE patient_id=?",(pid,)).fetchone()
        doc,group,version,dh,size=c.execute("SELECT id,document_group_id,version_number,file_hash,file_size FROM document_archives WHERE patient_id=?",(pid,)).fetchone()
        asset,=c.execute("SELECT id FROM clinical_assets WHERE patient_id=? AND source_ref='PATIENT_PROFILE_PHOTO'",(pid,)).fetchone()
        actions=[
            ("INSERT INTO specialties(id,name) VALUES (?,?)",(901,"SYNTHETIC COHORT")),
            ("INSERT INTO catalog_acts(id,specialty_id,name,code,base_price,is_active) VALUES (?,?,?,?,?,?)",(901,901,"SYNTHETIC ACT","COHORT-SYNTHETIC",0,1)),
            ("INSERT INTO actes(id,patient_id,praticien_id,type_acte,libelle,montant,date_debut,statut_paiement,is_accounted,is_collected,attachments,document_archive_id,catalog_act_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(901,pid,tenant,"SOIN","SYNTHETIC",0,past,"EN_ATTENTE",0,0,"[]",doc,901)),
            ("INSERT INTO document_templates(id,type,style_key,name,user_id,is_system,is_default,body_html,design_config,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",("r26-template","ORDONNANCE","classic","SYNTHETIC",tenant,0,0,"<p>Synthetic</p>",json.dumps(cfg),past,past)),
            ("INSERT INTO imaging_trash_records(id,modality,analysis_id,patient_id,deleted_at) VALUES (?,?,?,?,?)",(901,"cephalo",ceph,pid,past)),
            ("INSERT INTO ortho_cases(id,employer_id,patient_id,started_at,lifecycle_status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(901,tenant,pid,past,"ACTIVE",past,past)),
            ("INSERT INTO ortho_timepoints(id,ortho_case_id,employer_id,patient_id,ordinal,occurred_at,created_at) VALUES (?,?,?,?,?,?,?)",(901,901,tenant,pid,0,past,past)),
            ("INSERT INTO ortho_timepoint_evidences(id,ortho_timepoint_id,employer_id,patient_id,clinical_asset_id,created_at) VALUES (?,?,?,?,?,?)",(901,901,tenant,pid,asset,past)),
            ("UPDATE document_archives SET analysis_id=?,clinical_data=? WHERE id=?",(ceph,json.dumps({"cephalo_analysis_id":ceph}),doc)),
            ("INSERT INTO patient_companion_share_grants(id,public_id,employer_id,patient_id,resource_type,resource_id,created_at) VALUES (?,?,?,?,?,?,?)",(901,uid(),tenant,pid,"document",doc,past)),
            ("INSERT INTO patient_companion_consent_requests(id,public_id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(901,uid(),tenant,pid,doc,901,group,version,dh,size,"SIGNED",past,future)),
            ("INSERT INTO patient_companion_consent_requests(id,public_id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(902,uid(),tenant,pid,doc,901,group,version,dh,size,"PENDING",past,future)),
            ("INSERT INTO patient_companion_consent_evidence(id,public_id,consent_request_id,access_id,employer_id,patient_id,signature_png,signature_sha256,signature_size,signed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(901,uid(),901,access,tenant,pid,png,sha256(png).hexdigest(),len(png),signed)),
            ("INSERT INTO patient_companion_emergency_photo_uploads(id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(901,active_public,access,tenant,pid,digest,len(raw),2,"UPLOADING",past,signed,future)),
            ("INSERT INTO patient_companion_emergency_photo_uploads(id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,asset_id,created_at,updated_at,expires_at,completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(902,completed_public,access,tenant,pid,digest,len(raw),2,"RECEIVED",completed_id,past,signed,future,signed)),
        ]
        for i,part in enumerate(parts):
            actions.append(("INSERT INTO patient_companion_emergency_photo_chunks(id,upload_id,chunk_index,chunk_sha256,content,created_at) VALUES (?,?,?,?,?,?)",(901+i,901,i,sha256(part).hexdigest(),pc._encrypt_chunk(part,access_id=access,upload_id=active_public,chunk_index=i),signed)))
        for sql,args in actions:
            c.execute(sql,args)
        c.commit()
    offline._sidecars(source)

def semantics(path,media,key,now):
    from backend.services import offline_backup_runtime_lab as offline
    from lab.lot05_j44a3_r3_photos import clinical,consent,photos
    from lab.lot05_j44full_admission import contract
    from lab.lot05_j44a3_r4_attachments import plan
    h=sha(path)
    refs,files=offline.references(path,media,key)
    with closing(offline._conn(path,key)) as c:
        need(clinical(c)=={"asset_parent":0,"document_analysis":1,"trash":1,"ortho_evidence":1},"CLINICAL")
        need(consent(c,files,now)=={"consent_requests":2,"consent_evidence":1},"CONSENT")
        need(photos(c,now,files,media)=={"photo_partial":0,"photo_assembled":1,"photo_received":1},"PHOTOS")
        need(plan(c)=={},"ATTACHMENTS")
        # The older candidate deliberately excludes local-bridge identities.
        # Assert its preceding business checks pass; do not broaden that oracle.
        refused(lambda:contract(c,now),"IDENTITY_STATE")
    offline._sidecars(path)
    need(sha(path)==h,"SEMANTICS_READ_ONLY")

def worker():
    from backend.services import offline_backup_runtime_lab as offline,backup_pair_lab as pair
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    from lab.lot05_r24_global import prepare_global,STAGES,apply_stage,TABLES,verify_global
    from lab.lot05_r24_profiles import request
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema,clinical,consent,photos
    from lab.lot05_j44full_admission import contract
    root=guard()
    need("r22-r24-r25-r26-" in root.name,"ROOT")
    attempts=network_guard()
    from backend.main import app
    from backend import database
    from backend.models_patient_companion import PatientCompanionIdentity
    from backend.routers import patient_companion_common as pc,patient_companion_shares as shares,patient_companion_consents as consents,patient_companion_emergency_photo as photo
    from fastapi import Response
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    key=sqlcipher_passphrase()
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    need(lease is not None,"LEASE")
    with lease:
        baseline,_=offline.inventory(source,key)
        with closing(offline._conn(source,key)) as c:
            check_schema(describe(c))
        with database.SessionLocal() as db:
            a,b,tokens=prepare_global(db)
        database.engine.dispose()
        seed_clinical(media,a)
        seed_bc(source,media,key,a)
        initial=offline.inventory(source,key,check_scope=False)
        source_hash=sha(source)
        files=pair._inventory(media)
        bc=set(FAMILIES["B"]+FAMILIES["C"])
        expected=sorted(bc|set(FAMILIES["D"])|{"catalog_acts","specialties","ortho_cases","ortho_timepoints"})
        need({t for t,v in initial[1].items() if v}==set(FAMILIES["A"])|set(expected),"EXACT_SCOPE")
        mark("BC_POPULATED")
        semantics(source,media,key,datetime.utcnow())
        mark("SOURCE_SEMANTICS")
        before=report(source,media,key,baseline)
        need(before["blockers"]==expected and before["status"]=="HOLD_NON_A","BLOCKERS")
        no_authority(before)
        native_refused(source,key,expected)
        mark("SOURCE_HOLD")
        data=root/"data"
        stage=data/"cabinet.db"
        backups=data/"backups"
        shutil.copyfile(source,stage)
        shutil.copytree(media,data/"media")
        mkdir(backups)
        args={"cabinet_id":uid(),"pair_id":uid(),"passphrase":key}
        built=pair.build_pair(root,**args)
        archive=backups/("pair-"+args["pair_id"]+".zip")
        manifest=pair.verify_pair(root,**args)
        ah=sha(archive)
        need(built["sha256"]==ah and not built["cabinet_backup_verified"] and manifest["inventory"]==files,"PAIR")
        mark("PAIR_READBACK")
        with pair._scratch_directory(prefix=".r26-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(archive,scratch)
            q=scratch/"dc-restore-quarantine"
            mkdir(q)
            create_marker(q)
            target=q/"restored.db"
            target.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            recovered=pair._recover_media(scratch/"media.enc",scratch,files)
            need(sha(target)==manifest["snapshot_sha256"] and offline.inventory(target,key,check_scope=False)==initial
                and pair._inventory(recovered)==files,"RESTORED_EXACT")
            restored=report(target,recovered,key,baseline)
            need(restored=={**before,"db_sha256":manifest["snapshot_sha256"]},"REPORT")
            no_authority(restored)
            mark("RESTORED_EXACT")
            semantics(target,recovered,key,datetime.utcnow())
            mark("RESTORED_SEMANTICS")
            probe(target)
            mark("PRE_DB_HOLD")
            engine=create_engine(database.engine.url.set(database=str(target)),module=cipher,
                creator=lambda:offline._conn(target,key),poolclass=NullPool,hide_parameters=True)
            try:
                with Session(engine) as db:
                    identity=db.get(PatientCompanionIdentity,a["identity"])
                    need(pc._patient_device_identity(tokens["pocket"][0],db).id==identity.id,"ACTIVE_TOKEN")
                    need(len(shares.list_patient_shares(a["public"],identity,db)["items"])==1
                         and len(consents.list_patient_consents(a["public"],identity,db)["items"])==2,"ACTIVE_READS")
            finally:
                engine.dispose()
            need(offline.inventory(target,key,check_scope=False)==initial,"ACTIVE_IMMUTABLE")
            mark("ACTIVE_CONTROL")
            # Real SQLCipher copies; each targeted alteration is independent.
            cases=(
                ("TRASH_NEGATIVE","UPDATE imaging_trash_records SET patient_id=?",(b["patient"],),"A3_RESOURCE_PATIENT",lambda c:clinical(c)),
                ("CONSENT_NEGATIVE","UPDATE patient_companion_consent_requests SET document_version=document_version+1 WHERE id=901",(),"A3_CONSENT_DOCUMENT_VERSION",lambda c:consent(c,files,datetime.utcnow())),
                ("CHUNK_NEGATIVE","UPDATE patient_companion_emergency_photo_chunks SET content=zeroblob(length(content)) WHERE id=901",(),"A3_PHOTO_CHUNK_AUTH",lambda c:photos(c,datetime.utcnow(),files,recovered)),
                ("ACT_NEGATIVE","UPDATE actes SET montant=1",(),"ACT_STATE",lambda c:contract(c,datetime.utcnow())),
                ("TEMPLATE_NEGATIVE","UPDATE document_templates SET style_key='UNKNOWN'",(),"TEMPLATE_STATE",lambda c:contract(c,datetime.utcnow())),
            )
            for label,sql,params,reason,check in cases:
                with pair._scratch_directory(prefix=".r26-negative-",dir=q) as neg:
                    clone=Path(neg)/"negative.db"
                    shutil.copyfile(target,clone)
                    with closing(pair._open_db(clone,key)) as c:
                        c.execute("PRAGMA foreign_keys=ON")
                        need(c.execute(sql,params).rowcount==1,"NEGATIVE_ROW")
                        c.commit()
                    offline.inventory(clone,key,check_scope=False)
                    h=sha(clone)
                    with closing(offline._conn(clone,key)) as c:
                        refused(lambda:check(c),reason)
                    need(sha(clone)==h,"NEGATIVE_READ_ONLY")
                mark(label)
            need(sha(target)==manifest["snapshot_sha256"],"NEGATIVE_SOURCE")
            with closing(pair._open_db(target,key)) as c:
                c.execute("PRAGMA foreign_keys=ON")
                c.execute("PRAGMA journal_mode=DELETE")
                c.execute("BEGIN IMMEDIATE")
                cutoff=datetime.utcnow().isoformat(" ")
                for step in STAGES:
                    apply_stage(c,step,a["tenant"],cutoff)
                c.commit()
            post=offline.inventory(target,key,check_scope=False)
            with closing(offline._conn(source,key)) as c,closing(offline._conn(target,key)) as d:
                verify_global(c,d,a,b)
            need(post[0]==initial[0] and {t for t in post[1] if post[1][t]!=initial[1][t]}==TABLES,"GLOBAL_DELTA")
            mark("GLOBAL_REVOCATION")
            need(all(post[1][t]==initial[1][t] for t in bc) and pair._inventory(recovered)==files,"BC_HISTORY")
            mark("BC_ROWS_IMMUTABLE")
            posthash=sha(target)
            with closing(offline._conn(target,key)) as c:
                need(consent(c,files,datetime.utcnow())=={"consent_requests":2,"consent_evidence":1},"CONSENT_HISTORY")
                mark("SIGNED_HISTORY")
                refused(lambda:photos(c,datetime.utcnow(),files,recovered),"A3_PHOTO_REVOKED")
                mark("UPLOAD_REVOKED")
            # Validate completed historical photo separately, on a derivative
            # test copy; the actual quarantined target is never purged.
            with pair._scratch_directory(prefix=".r26-history-",dir=q) as hist:
                clone=Path(hist)/"history.db"
                shutil.copyfile(target,clone)
                with closing(pair._open_db(clone,key)) as c:
                    c.execute("PRAGMA foreign_keys=ON")
                    need(c.execute("DELETE FROM patient_companion_emergency_photo_chunks WHERE upload_id=901").rowcount==2,"HISTORY_FIXTURE_CHUNKS")
                    need(c.execute("DELETE FROM patient_companion_emergency_photo_uploads WHERE id=901").rowcount==1,"HISTORY_FIXTURE_UPLOAD")
                    c.commit()
                with closing(offline._conn(clone,key)) as c:
                    need(photos(c,datetime.utcnow(),files,recovered)=={"photo_partial":0,"photo_assembled":0,"photo_received":1},"RECEIVED")
                need(sha(target)==posthash,"HISTORY_TARGET")
            mark("RECEIVED_HISTORY")
            engine=create_engine(database.engine.url.set(database=str(target)),module=cipher,
                creator=lambda:offline._conn(target,key),poolclass=NullPool,hide_parameters=True)
            try:
                with Session(engine) as db:
                    identity=db.get(PatientCompanionIdentity,a["identity"])
                    expect_http(401,lambda:pc._patient_device_identity(tokens["pocket"][0],db))
                    expect_http(404,lambda:shares.list_patient_shares(a["public"],identity,db))
                    mark("SHARE_DENIED")
                    expect_http(404,lambda:consents.list_patient_consents(a["public"],identity,db))
                    expect_http(404,lambda:consents.patient_consent_remote_command(a["public"],consents.RemoteCommandEnvelope(blob="synthetic-invalid-envelope"),request(),identity,db))
                    mark("CONSENT_DENIED")
                    expect_http(404,lambda:photo.patient_emergency_photo_remote_command(a["public"],photo.RemoteCommandEnvelope(blob="synthetic-invalid-envelope"),request(),Response(),identity,db))
                    mark("PHOTO_DENIED")
                    need(pc._patient_device_identity(tokens["pocket"][1],db).id==identity.id
                        and pc.principal_for_access(db,identity,b["public"])[0].employer_id==b["tenant"]
                        and shares.list_patient_shares(b["public"],identity,db)["items"]==[],"OTHER_TENANT")
                    mark("OTHER_TENANT")
            finally:
                engine.dispose()
            final=report(target,recovered,key,baseline)
            need(final["blockers"]==expected and final["tables"]==before["tables"] and sha(target)==posthash
                 and offline.inventory(target,key,check_scope=False)==post and pair._inventory(recovered)==files,"POST")
            no_authority(final)
            native_refused(target,key,expected)
            probe(target)
            mark("POST_HOLD")
        need(sha(source)==source_hash and sha(stage)==source_hash and sha(archive)==ah
             and offline.inventory(source,key,check_scope=False)==initial and pair._inventory(media)==files,"SOURCE")
        mark("SOURCE_UNCHANGED")
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import assert_private_tree
            assert_private_tree(root)
        need(not attempts,"NETWORK")
        mark("NO_NETWORK")
    print("R26_PREFLIGHT_COMPLETE_KEEP_HOLD",flush=True)

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r24-r25-r26-" if os.name=="nt" else "dc-j41-r22-r24-r25-r26-",dir=base)).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"):
                (root/name).chmod(0o700)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        required=("PINNED_FONT_ASSETS_PASS 12 faces + notice","FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0")
        need(p.returncode==0 and all(x in p.stdout.splitlines() for x in required),"BASELINE")
        for x in required:
            print(x,flush=True)
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r26_bc","worker"],env=env,
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=3600)
        expected=["R26_"+x+"_PASS" for x in MARKS]+["R26_PREFLIGHT_COMPLETE_KEEP_HOLD"]
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed:
            print(x,flush=True)
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R26_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R26_[A-Z_]+)",x):
                print(x,flush=True)
        need(p.returncode==0 and observed==expected,"EXACT_MARKERS")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R26_CLEANUP_PASS",flush=True)

if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]:
            worker()
        elif len(sys.argv)==1:
            launch()
        else:
            raise AssertionError("R26_ARGS")
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            name=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",name):
                print("R26_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R26_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R26_[A-Z_]+",str(exc)):
            print("R26_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
