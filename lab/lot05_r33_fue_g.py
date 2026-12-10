"""Synthetic R33 FUE-G candidate: paired TCP, browser component, same-document recovery. No cabinet activation."""
import os,sys,tempfile,subprocess,shutil,re,threading,hashlib
from pathlib import Path
from contextlib import closing,ExitStack,contextmanager
import asyncio,time
from concurrent.futures import ThreadPoolExecutor
def need(ok,label):
    if not ok: raise AssertionError("R33_ARCHIVE_"+label)
@contextmanager
def local_asgi_loop():
    # CPython on Windows creates an internal loopback socketpair when
    # constructing the event loop. Establish only that infrastructure
    # before installing the unchanged network audit hook and importing app.
    loop=asyncio.new_event_loop()
    ready=threading.Event()
    def run():
        asyncio.set_event_loop(loop)
        try:
            loop.call_soon(ready.set)
            loop.run_forever()
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
            loop.close()
            asyncio.set_event_loop(None)
    thread=threading.Thread(target=run,name="r33-asgi-loop",daemon=True)
    thread.start()
    try:
        need(ready.wait(10),"LOOP_READY")
        yield loop
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(30)
        need(not thread.is_alive() and loop.is_closed(),"LOOP_CLEANUP")
@contextmanager
def local_http(loop,root):
    import socket,uvicorn
    from starlette.staticfiles import StaticFiles
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    sock.bind(("127.0.0.1",0));sock.listen(128)
    port=sock.getsockname()[1]
    attempts=[]
    def audit(event,args):
        if event=="socket.connect":
            if type(args[1]) is tuple and args[1]==("127.0.0.1",port): return
        elif event=="socket.getaddrinfo":
            if args[0] in ("127.0.0.1",b"127.0.0.1") and args[1] in (port,str(port),str(port).encode()): return
        elif event not in ("socket.sendto","socket.gethostbyname","socket.gethostbyaddr","socket.getnameinfo"):
            return
        attempts.append(event)
        raise RuntimeError("R33_FUE_NETWORK_REFUSED")
    sys.addaudithook(audit)
    from backend.main import app
    static=StaticFiles(directory=str(root/"fue-browser"),html=True) if os.name!="nt" else None
    async def combined(scope,receive,send):
        if static is not None and scope["type"]=="http" and scope["path"].startswith("/_r33_fue/"):
            await static(dict(scope,path=scope["path"].removeprefix("/_r33_fue"),root_path=""),receive,send)
        else:
            await app(scope,receive,send)
    server=uvicorn.Server(uvicorn.Config(combined,host="127.0.0.1",port=port,lifespan="off",
                       access_log=False,log_level="critical",proxy_headers=False,loop="asyncio"))
    future=asyncio.run_coroutine_threadsafe(server.serve(sockets=[sock]),loop)
    try:
        deadline=time.monotonic()+30
        while not server.started and not future.done() and time.monotonic()<deadline: time.sleep(.05)
        need(server.started and not future.done(),"REAL_HTTP_START")
        yield app,f"http://127.0.0.1:{port}",attempts
        need(not attempts,"EXTERNAL_NETWORK")
    finally:
        server.should_exit=True
        future.result(timeout=30)
        sock.close()
        need(not attempts,"EXTERNAL_NETWORK")
def worker():
    from lab.lot05_r22_iam import guard
    root=guard()
    with local_asgi_loop() as loop:
        with local_http(loop,root) as (app,origin,attempts):
            exercise_http(root,app,origin,attempts)
    print("R33_ARCHIVE_HTTP_LOOP_CLEANUP_PASS",flush=True)
def exercise_http(root,app,origin,attempts):
    import base64,io,uuid,json
    from datetime import datetime,timedelta
    from PIL import Image,ImageDraw
    from backend import database,models
    from backend.routers import mobile
    from backend.services.backup_runtime_boundary_lab import RehearsalRuntimeBoundary,FLAG,HTTP_FLAG
    from backend.services.backup_pair_lab import _open_db
    from backend.core.key_material import sqlcipher_passphrase
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    from backend.services.daily_scheduler import create_rehearsal_backup_boundary
    import httpx,fitz
    # Legacy signature path is relative. All writes must stay inside disposable root.
    os.chdir(root)
    source=root/"fresh-rehearsal.db"
    media=root/"rehearsal-media"
    key=sqlcipher_passphrase()
    orig=media/"archives"/"r33-mobile"
    orig.mkdir(parents=True,exist_ok=False)
    img=Image.new("RGBA",(96,64),(255,255,255,0))
    ImageDraw.Draw(img).line([(8,40),(25,10),(45,50),(80,20)],fill=(0,0,0,255),width=4)
    buf=io.BytesIO()
    img.save(buf,format="PNG")
    signature="data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72,72),"SYNTHETIC UNSIGNED")
        unsigned=pdf.tobytes()
    digest=hashlib.sha256(unsigned).hexdigest()
    files=[]
    with database.SessionLocal() as db:
        a=_make_user(db,"r33-mobile-a@example.invalid")
        a.license_expires_at=datetime.utcnow()+timedelta(days=30)
        ids=[]
        tokens=[]
        import secrets
        from backend.core.key_material import mobile_pairing_key_hex
        pairing_secret=secrets.token_urlsafe(32)
        for owner,label in ((a,"A"),):
            p=_make_patient(db,owner.id,"MOBILE"+label)
            db.add(models.CabinetConfig(owner_id=owner.id,nom_cabinet="SYNTHETIC"))
            db.add(models.ZKAPairingToken(token=pairing_secret,employer_id=owner.id,user_id=owner.id,
                public_id=secrets.token_hex(8),master_key=mobile_pairing_key_hex(),role=owner.role.value,
                expires_at=datetime.utcnow()+timedelta(minutes=5)))
            patient_id=p.id
            fp=orig/(label+".pdf")
            fp.write_bytes(unsigned)
            files.append(fp)
            record=models.DocumentArchive(patient_id=p.id,uploaded_by_id=owner.id,
                document_type=models.DocumentType.DEVIS,filename=fp.name,original_filename=fp.name,
                document_group_id=uuid.uuid4().hex,file_path="static/"+fp.relative_to(media).as_posix(),file_hash=digest,
                file_size=len(unsigned),clinical_data={"items":[{"acte":"SYNTHETIC","dent":"11","prix_unitaire":100.0}]})
            db.add(record);db.flush()
            ids.append((owner.id,record.id))
        db.commit()
    database.engine.dispose()
    (aid,adoc),=ids
    def rows():
        with closing(_open_db(source,key)) as c:
            return c.execute("SELECT id,file_path,file_hash,file_size,clinical_data,is_latest_version,document_group_id FROM document_archives ORDER BY id").fetchall()
    def signatures():
        return sorted((root/"static"/"uploads"/"signatures").glob("*.png"))
    before=rows()
    need(len(before)==1 and all(p.read_bytes()==unsigned for p in files),"BASELINE_DOCS")
    def unchanged():
        return rows()==before and not signatures() and all(p.is_file() and p.read_bytes()==unsigned for p in files)
    def req(doc,token=None,body=None):
        headers={"Authorization":"Bearer "+token} if token else {}
        with httpx.Client(base_url=origin,trust_env=False,timeout=90) as client:
            return client.post(f"/api/mobile/documents/{doc}/sign",headers=headers,json={"signature_base64":signature if body is None else body})
    def refused_auth(response,label,missing_header):
        # Only emit bounded status metadata, never headers, tokens or response content.
        print(f"R33_FUE_AUTH_STATUS {label} {response.status_code}",flush=True)
        need(response.status_code==(422 if missing_header else 401),label+"_STATUS")
        payload=response.json()
        need(isinstance(payload,dict) and set(payload)=={"detail"},label+"_ERROR_ONLY")
        if missing_header:
            details=payload["detail"]
            need(isinstance(details,list) and bool(details) and all(
                isinstance(item,dict) and item.get("type")=="missing"
                and item.get("loc")==["header","authorization"]
                and item.get("input") is None for item in details),label+"_HEADER")
        else:
            need(isinstance(payload["detail"],str) and bool(payload["detail"]),label+"_DETAIL")
        need(unchanged(),label+"_UNCHANGED")
    need(not app.dependency_overrides,"NO_OVERRIDES")
    os.environ[FLAG]="1"
    os.environ[HTTP_FLAG]="1"
    rt=RehearsalRuntimeBoundary()
    try:
        with rt.protect_http_sessions():
            from backend.services import backup_service,backup_pair_lab as pair,offline_backup_runtime_lab as offline
            from lab.lot05_r30_reference_contract import references
            from lab.lot05_r29_convergence import new_root,transfer_root
            from lab.lot05_j44full_windows_envelope import environment,digest as oracle_digest
            import secrets
            from sqlalchemy import event
            from concurrent.futures import ThreadPoolExecutor
            from cryptography.hazmat.primitives.asymmetric import ec
            from cryptography.hazmat.primitives import serialization,hashes
            from cryptography.hazmat.primitives.kdf.hkdf import HKDF
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            private=ec.generate_private_key(ec.SECP256R1())
            public=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex()
            claim={"token":pairing_secret,"client_public_key_hex":public}
            with httpx.Client(base_url=origin,trust_env=False,timeout=30) as client:
                r=client.post("/api/mobile/claim-token",json=claim)
                need(r.status_code==200,"REAL_CLAIM")
                phone=r.json()
                need(phone["user_id"]==aid and phone["tenant_id"]==aid and phone["device_id"],"CLAIM_IDENTITY")
                need(client.post("/api/mobile/claim-token",json=claim).status_code in (404,409),"CLAIM_REPLAY")
                shared=private.exchange(ec.ECDH(),ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),bytes.fromhex(phone["server_public_key_hex"])))
                k=HKDF(algorithm=hashes.SHA256(),length=32,salt=None,info=b"zka_mobile_bridge").derive(shared)
                box=bytes.fromhex(phone["encrypted_master_key_hex"])
                master=AESGCM(k).decrypt(box[:12],box[12:],None).decode("ascii")
                need(master==mobile_pairing_key_hex(),"CLAIM_KEY")
                tokens.append(phone["access_token"])
                list_path=f"/api/mobile/patients/{patient_id}/documents"
                refused_auth(client.get(list_path),"LIST_MISSING",True)
                refused_auth(client.get(list_path,headers={"Authorization":"Bearer invalid-synthetic-token"}),"LIST_INVALID",False)
            print("R33_ARCHIVE_FUE_REAL_PAIRED_CLAIM_PASS",flush=True)
            refused_auth(req(adoc,None),"SIGN_MISSING",True)
            refused_auth(req(adoc,"invalid-synthetic-token"),"SIGN_INVALID",False)
            print("R33_ARCHIVE_FUE_AUTH_NEGATIVES_PASS",flush=True)
            need(req(adoc,tokens[0],"not-a-png").status_code==422 and unchanged(),"WARM_UP")
            def browser_writer():
                if os.name=="nt":
                    return req(adoc,tokens[0])
                creds=dict(publicId=phone["publicId"],masterKey=master,access_token=phone["access_token"],
                           refresh_token=phone["refresh_token"],device_id=phone["device_id"],api_base_url=origin)
                env={k:os.environ[k] for k in ("PATH","HOME","TMP","TEMP") if k in os.environ}
                env.update(PLAYWRIGHT_PATH=os.environ["DC_FUE_PLAYWRIGHT"],CHROME=os.environ["DC_FUE_CHROME"])
                p=subprocess.run([os.environ["DC_FUE_NODE"],os.environ["DC_FUE_DRIVER"]],
                    input=json.dumps({"origin":origin,"patient":patient_id,"document":adoc,"creds":creds}),
                    env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120)
                for line in p.stderr.splitlines():
                    if re.fullmatch(r"R33_FUE_BROWSER_[A-Z_]+",line): print(line,file=sys.stderr,flush=True)
                need(p.returncode==0,"BROWSER_EXIT")
                data=json.loads(p.stdout)
                need(data.get("marker")=="R33_FUE_BROWSER_SIGNED" and data.get("status")==200
                     and data.get("body",{}).get("signed") is True,"BROWSER_HTTP_RESULT")
                print("R33_ARCHIVE_FUE_BROWSER_SIGNATURE_PASS",flush=True)
                return httpx.Response(data["status"],json=data["body"])
            with closing(_open_db(source,key)) as conn:
                cabinet,=conn.execute("SELECT id FROM cabinet_configs").fetchone()
                need(conn.execute("PRAGMA journal_mode").fetchone()==("wal",),"NATIVE_WAL")
            os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1",DC_R30B_DOCUMENT_CONTEXT_LAB="1",DC_R33_MOBILE_RESTORE_LAB="1")
            refs0,files0=references(source,media,key)
            need(refs0["b.mobile_devis"]==1 and refs0["b.mobile_signed"]==0,"UNSIGNED_ORACLE")
            transfer=transfer_root()
            target_root=None
            try:
                code=secrets.token_hex(32)
                os.environ.update(DC_R30C_RECOVERY_LAB="1",DC_R29_ENVELOPE_LAB="1",
                                  DC_R29_TRANSFER=str(transfer),DC_R29_RECOVERY_CODE=code,
                                  DC_R33_WAL_CAPTURE_LAB="1",DC_R33_EXTERNAL_PROOF="1",DC_R33_PUBLICATION_LAB="1")
                ready,release,committed,finish,entered=(threading.Event() for _ in range(5))
                observed={}
                sessions=[]
                def before_commit(session):
                    # Real product flush and commit, no dependency override or mocked writes.
                    session.flush()
                    signed=[d for d in session.identity_map.values()
                            if isinstance(d,models.DocumentArchive) and (d.clinical_data or {}).get("patient_signature_v1")]
                    if not signed:
                        return
                    need(not sessions and len(signed)==1 and session.get_bind() is not database.engine,"SIGN_SESSION")
                    sessions.append(session)
                    ready.set()
                    need(release.wait(60),"SIGN_RELEASE")
                def after_commit(session):
                    if sessions and session is sessions[0]:
                        committed.set()
                        need(finish.wait(60),"COMMIT_RELEASE")
                def capture():
                    entered.set()
                    need(committed.is_set() and finish.is_set(),"CAPTURE_AFTER_COMMIT")
                    need(req(adoc,tokens[0]).status_code==503,"CAPTURE_REJECT")
                    schema,rows_before=offline.inventory(source,key,check_scope=False)
                    refs,files_before=references(source,media,key)
                    need(refs["b.mobile_devis"]==2 and refs["b.mobile_signed"]==1,"CAPTURE_SIGNED")
                    with closing(_open_db(source,key)) as conn:
                        need(conn.execute("SELECT count(*) FROM audit_logs WHERE action='MOBILE_PATIENT_SIGNATURE_RECORDED' AND resource_id=?",(str(adoc),)).fetchone()==(1,),"CAPTURE_AUDIT")
                    # Main-file bytes may change when SQLite closes the final pooled
                    # handle and automatically checkpoints committed WAL. Compare logical
                    # state across that real product disposal, and bytes after it.
                    pre_hash=pair.archive._sha256(source)
                    wal_file=Path(str(source)+"-wal")
                    pending_wal=wal_file.is_file() and wal_file.stat().st_size>0
                    observed.update(schema=schema,rows=rows_before,refs=refs,files=files_before)
                    def after_dispose(engine):
                        need(engine is database.engine and "source_hash" not in observed,"DISPOSE_ONCE")
                        offline._sidecars(source)
                        post_hash=pair.archive._sha256(source)
                        need(post_hash==pre_hash or pending_wal,"UNEXPLAINED_MAIN_FILE_CHANGE")
                        with closing(_open_db(source,key)) as conn:
                            need(conn.execute("PRAGMA journal_mode").fetchone()==("wal",),"DISPOSE_WAL_MODE")
                        need(offline.inventory(source,key,check_scope=False)==(schema,rows_before)
                             and references(source,media,key)==(refs,files_before),"DISPOSE_LOGICAL_STATE")
                        offline._sidecars(source)
                        need(pair.archive._sha256(source)==post_hash,"DISPOSE_READBACK_BYTES")
                        observed["source_hash"]=post_hash
                        print("R33_ARCHIVE_MOBILE_NATIVE_DISPOSE_INTEGRITY_PASS",flush=True)
                    event.listen(database.engine,"engine_disposed",after_dispose)
                    try:
                        tick=time.monotonic()
                        outcome=backup_service.BackupService.backup_active_database()
                        print(f'R33_PHASE_TIMING phase=capture elapsed_ms={int((time.monotonic()-tick)*1000)}',flush=True)
                        need("source_hash" in observed,"DISPOSE_NOT_OBSERVED")
                        return outcome
                    finally:
                        event.remove(database.engine,"engine_disposed",after_dispose)
                boundary=create_rehearsal_backup_boundary(rt,capture,drain_timeout=90)
                event.listen(database.SessionLocal,"before_commit",before_commit)
                event.listen(database.SessionLocal,"after_commit",after_commit)
                try:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        writer=pool.submit(browser_writer)
                        backup=None
                        try:
                            need(ready.wait(90),"SIGN_READY")
                            # SQL not committed, files already staged by the real archive writer.
                            need(rows()==before and len(pair._inventory(media))==len(files0)+2,"PRECOMMIT_STATE")
                            backup=pool.submit(boundary.run_once)
                            with rt.gate._cv:
                                need(rt.gate._cv.wait_for(lambda:rt.gate._capture,timeout=15),"CAPTURE_DRAIN")
                                need(bool(rt.gate._leases) and not entered.is_set(),"CAPTURE_WAIT")
                            denied=req(adoc,tokens[0])
                            need(denied.status_code==503 and denied.json()["detail"]=="R33_HTTP_CAPTURE_BUSY","SECOND_SIGN_DRAIN")
                            need(rows()==before and not entered.is_set() and not any(transfer.iterdir()),"NO_EARLY_CAPTURE")
                            print("R33_ARCHIVE_MOBILE_PRECOMMIT_DRAIN_PASS",flush=True)
                            release.set()
                            need(committed.wait(45),"SIGN_COMMIT")
                            need(len(rows())==2 and not entered.is_set(),"POSTCOMMIT_DRAIN")
                            with closing(_open_db(source,key)) as conn:
                                need(conn.execute("SELECT count(*) FROM audit_logs WHERE action='MOBILE_PATIENT_SIGNATURE_RECORDED' AND resource_id=?",(str(adoc),)).fetchone()==(1,),"AUDIT_AT_COMMIT")
                            print("R33_ARCHIVE_MOBILE_ATOMIC_AUDIT_DRAIN_PASS",flush=True)
                            finish.set()
                            response=writer.result(timeout=130)
                            need(response.status_code==200 and response.json().get("signed") is True,"SIGN_RESPONSE")
                            result=backup.result(timeout=1200)
                        finally:
                            release.set()
                            finish.set()
                finally:
                    event.remove(database.SessionLocal,"before_commit",before_commit)
                    event.remove(database.SessionLocal,"after_commit",after_commit)
                need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["lab_envelope_verified"] is True
                     and all(result.get(k) is False for k in ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"REAL_CAPTURE")
                schema,rows_before,refs,files_before=(observed[k] for k in ("schema","rows","refs","files"))
                with closing(_open_db(source,key)) as conn:
                    need(conn.execute("PRAGMA journal_mode").fetchone()==("wal",),"WAL_MODE_PRESERVED")
                offline._sidecars(source)
                need(pair.archive._sha256(source)==observed["source_hash"],"WAL_BYTES_PRESERVED")
                print("R33_ARCHIVE_MOBILE_CONCURRENT_WAL_CAPTURE_PASS",flush=True)
                target_root=new_root("dc-j41-win-r22-r28-r30-c-final-target-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-target-")
                env=environment(target_root,False)
                if os.name!="nt":
                    for n in ("data","rehearsal-media","runtime","home"): (target_root/n).chmod(0o700)
                receipt={"cabinet_id":cabinet,"pair_id":result["pair"],"pair_sha256":result["checksum"],
                         "oracle":oracle_digest([schema,rows_before,refs,files_before])}
                tick=time.monotonic()
                p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_mobile_restore",str(transfer)],env=env,
                                 input=json.dumps({"receipt":receipt,"code":code}),capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
                print(f"R33_PHASE_TIMING phase=restore elapsed_ms={int((time.monotonic()-tick)*1000)}",flush=True)
                for line in p.stdout.splitlines():
                    if re.fullmatch(r"WINPAIR_ACL_TIMING entries=[0-9]{1,5} elapsed_ms=[0-9]{1,10}",line): print(line,flush=True)
                marker="R33_ARCHIVE_MOBILE_INDEPENDENT_RECOVERY_PASS"
                for line in p.stderr.splitlines():
                    if re.fullmatch(r"R33_ARCHIVE_SAFE_(?:ERROR [A-Za-z_][A-Za-z_0-9]*|FRAME [a-z_0-9]+\.py [0-9]+|REASON R33_MOBILE_[A-Z_]+)",line): print(line,file=sys.stderr,flush=True)
                need(p.returncode==0 and p.stdout.splitlines().count(marker)==1,"INDEPENDENT")
                print(marker,flush=True)
                snapshot=rows()
                need(req(adoc,tokens[0]).status_code==409 and req(response.json()["document_id"],tokens[0]).status_code==409
                     and rows()==snapshot,"REPLAY")
                database.engine.dispose()
                print("R33_ARCHIVE_MOBILE_POSTCAPTURE_REPLAY_REFUSED_PASS",flush=True)
            finally:
                for n in ("DC_R30C_RECOVERY_LAB","DC_R29_ENVELOPE_LAB","DC_R29_TRANSFER","DC_R29_RECOVERY_CODE","DC_R33_WAL_CAPTURE_LAB","DC_R33_EXTERNAL_PROOF","DC_R33_PUBLICATION_LAB"):
                    os.environ.pop(n,None)
                for directory in (target_root,transfer):
                    if directory is not None:
                        shutil.rmtree(directory)
                        need(not directory.exists(),"SECONDARY_CLEANUP")
            need(offline.inventory(source,key,check_scope=False)==(schema,rows_before)
                 and references(source,media,key)==(refs,files_before) and not attempts,"SOURCE_UNCHANGED")
            print("R33_ARCHIVE_MOBILE_SOURCE_UNCHANGED_KEEP_HOLD_PASS",flush=True)
            # Separate synthetic P3 fixture AFTER the backup oracle.
            from backend.services import devis_document_lifecycle as life
            from backend.services.document_signature_p3 import sign_document,verification_state_for_document
            from backend.services.archive_service import _require_unsigned_replacement,SignedArchiveReplacementDenied
            from fastapi import HTTPException
            need(not life.should_archive_financial_document("devis",False,False)
                 and not life.should_archive_financial_document("devis",True,True)
                 and life.should_archive_financial_document("devis",True,False)
                 and not life.should_learn_financial_document("devis",False,False)
                 and not life.should_offer_financial_rdv_suggestion("devis"),"P3_LIFECYCLE")
            print("R33_ARCHIVE_P3_LIFECYCLE_PASS",flush=True)
            with database.SessionLocal() as db:
                owner=db.get(models.User,aid)
                other=_make_user(db,"r33-p3-other@example.invalid",employer_id=aid)
                patient=db.get(models.DocumentArchive,adoc).patient_id
                fp=orig/"p3-distinct.pdf"
                fp.write_bytes(unsigned)
                doc=models.DocumentArchive(patient_id=patient,uploaded_by_id=aid,author_practitioner_id=aid,
                    document_type=models.DocumentType.DEVIS,filename=fp.name,original_filename=fp.name,
                    document_group_id=uuid.uuid4().hex,file_path="static/"+fp.relative_to(media).as_posix(),
                    file_hash=digest,file_size=len(unsigned),clinical_data={"items":[]})
                db.add(doc);db.commit();db.refresh(doc)
                need(verification_state_for_document(doc).is_valid and not verification_state_for_document(doc).is_signed,"P3_UNSIGNED")
                try:
                    sign_document(db,doc,other)
                except HTTPException as exc:
                    need(exc.status_code==403,"P3_WRONG_AUTHOR_REASON")
                    db.rollback()
                else:
                    need(False,"P3_WRONG_AUTHOR_ACCEPTED")
                signed=sign_document(db,doc,owner)
                saved_id=signed.id
                stamp=signed.signed_at
                need(stamp is not None and signed.signed_by_practitioner_id==aid
                     and verification_state_for_document(signed).is_signed,"P3_SIGNED")
                need(sign_document(db,signed,owner).signed_at==stamp,"P3_REPLAY")
                try:
                    _require_unsigned_replacement(signed,db)
                except SignedArchiveReplacementDenied:
                    pass
                else:
                    need(False,"P3_REPLACEMENT_ALLOWED")
            with database.SessionLocal() as db:
                saved=db.get(models.DocumentArchive,saved_id)
                need(saved.signed_at==stamp and saved.signed_by_practitioner_id==aid
                     and verification_state_for_document(saved).is_signed,"P3_PERSISTED")
                fp.write_bytes(unsigned+b"synthetic corruption")
                try:
                    state=verification_state_for_document(saved)
                    need(not state.is_valid and not state.is_signed,"P3_TAMPER")
                finally:
                    fp.write_bytes(unsigned)
                need(verification_state_for_document(saved).is_signed and fp.read_bytes()==unsigned,"P3_READBACK")
            print("R33_ARCHIVE_P3_PROVENANCE_NEGATIVES_PASS",flush=True)
    finally:
        os.environ.pop(HTTP_FLAG,None)
        os.environ.pop(FLAG,None)
        database.engine.dispose()

def launch():
    from lab.lot05_j44full_windows_envelope import environment
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    root=Path(tempfile.mkdtemp(prefix="dc-j41-win-r22-r28-r30-c-final-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-",dir=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))).resolve(strict=True)
    try:
        if os.name=="nt":
            from backend.services.windows_pair_acl_lab import protect_new_root
            protect_new_root(root)
        env=environment(root,True)
        if os.name!="nt":
            for name in ("data","rehearsal-media","runtime","home"): (root/name).chmod(0o700)
            build=Path(os.environ["DC_FUE_BUILD"]).resolve(strict=True)
            need(build.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) and build.name=="dc-r33-fue-build","BROWSER_BUILD_SCOPE")
            shutil.copytree(build,root/"fue-browser")
            for name in ("DC_FUE_NODE","DC_FUE_DRIVER","DC_FUE_PLAYWRIGHT","DC_FUE_CHROME"):
                env[name]=os.environ[name]
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r22_iam","baseline"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600)
        marker="FRESH_SQLCIPHER_BASELINE_PASS tables=130 revision=neo000000033 users=0 patients=0"
        need(p.returncode==0 and marker in p.stdout.splitlines(),"BASELINE")
        print(marker,flush=True)
        p=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),"worker"],env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1800)
        expected=["R33_ARCHIVE_MOBILE_PRECOMMIT_DRAIN_PASS","R33_ARCHIVE_MOBILE_ATOMIC_AUDIT_DRAIN_PASS","R33_ARCHIVE_MOBILE_NATIVE_DISPOSE_INTEGRITY_PASS","R33_ARCHIVE_MOBILE_CONCURRENT_WAL_CAPTURE_PASS","R33_ARCHIVE_MOBILE_INDEPENDENT_RECOVERY_PASS","R33_ARCHIVE_MOBILE_POSTCAPTURE_REPLAY_REFUSED_PASS","R33_ARCHIVE_MOBILE_SOURCE_UNCHANGED_KEEP_HOLD_PASS","R33_ARCHIVE_P3_LIFECYCLE_PASS","R33_ARCHIVE_P3_PROVENANCE_NEGATIVES_PASS","R33_ARCHIVE_HTTP_LOOP_CLEANUP_PASS"]
        expected[0:0]=["R33_ARCHIVE_FUE_REAL_PAIRED_CLAIM_PASS","R33_ARCHIVE_FUE_AUTH_NEGATIVES_PASS"]
        if os.name!="nt":
            expected.insert(expected.index("R33_ARCHIVE_MOBILE_ATOMIC_AUDIT_DRAIN_PASS")+1,"R33_ARCHIVE_FUE_BROWSER_SIGNATURE_PASS")
        observed=[x for x in p.stdout.splitlines() if x in expected]
        for x in observed: print(x,flush=True)
        for x in p.stdout.splitlines():
            if re.fullmatch(r'(?:WINPAIR_ACL_TIMING entries=[0-9]{1,5}|R33_PHASE_TIMING phase=(?:capture|restore)) elapsed_ms=[0-9]{1,10}',x): print(x,flush=True)
            if re.fullmatch(r"R33_FUE_AUTH_STATUS (?:LIST|SIGN)_(?:MISSING|INVALID) [1-5][0-9]{2}",x): print(x,flush=True)
        witness="R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS"
        for x in p.stdout.splitlines():
            if x==witness: print(x,flush=True)
        if p.returncode==0: need(p.stdout.splitlines().count(witness)==1,"EXTERNAL_WITNESS")
        for x in p.stderr.splitlines():
            if re.fullmatch(r"R33_FUE_BROWSER_[A-Z_]+",x): print(x,flush=True)
            if re.fullmatch(r"(?:R33_ARCHIVE|R27)_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py [0-9]+|REASON R33_(?:ARCHIVE|MOBILE)_[A-Z_]+)",x): print(x,flush=True)
        need(p.returncode==0 and observed==expected,"WORKER")
    finally:
        shutil.rmtree(root)
        need(not root.exists(),"CLEANUP")
        print("R33_ARCHIVE_CLEANUP_PASS",flush=True)
if __name__=="__main__":
    try:
        if sys.argv[1:]==["worker"]: worker()
        elif len(sys.argv)==1: launch()
        else: raise AssertionError("R33_ARCHIVE_ARGS")
    except BaseException as e:
        import traceback
        for f in traceback.extract_tb(e.__traceback__):
            n=Path(f.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",n): print("R33_ARCHIVE_SAFE_FRAME "+n+" "+str(f.lineno),file=sys.stderr,flush=True)
        print("R33_ARCHIVE_SAFE_ERROR "+type(e).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"R33_ARCHIVE_[A-Z_]+",str(e)): print("R33_ARCHIVE_SAFE_REASON "+str(e),file=sys.stderr,flush=True)
        sys.exit(1)
