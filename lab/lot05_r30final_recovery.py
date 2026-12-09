"""R30 FINAL independent readback of the legacy and canonical reference-bearing pair.
No live apply, startup, IAM recovery or cabinet success.
"""
import hashlib,json,os,re,secrets,shutil,stat,subprocess,sys
from contextlib import closing
from pathlib import Path
from lab.lot05_r22_iam import network_guard,sha,uid
from lab.lot05_r29_convergence import new_root,transfer_root,native_hold
from lab.lot05_j44full_windows_envelope import environment,digest

TARGET_MARKS=("TARGET_EMPTY","WRONG_CODE","WRONG_IDENTITY","INDEPENDENT_READBACK","OPAQUE_INDEPENDENT_READBACK","PRIVATE_MEDIA","PRODUCT_ATTACHMENT","INDEPENDENT_LEGACY_PATH","TARGET_HOLD")

def need(ok,label):
    if not ok:
        raise AssertionError("R30FINAL_"+label)
def mark(label):
    print("R30FINAL_"+label+"_PASS",flush=True)

def target_case(transfer,receipt,code):
    root=Path(os.environ["DC_LAB_ROOT"])
    need(root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) and root.resolve(strict=True)==root
         and root.name.startswith(("dc-j41-r22-r28-r30-c-final-target-","dc-j41-win-r22-r28-r30-c-final-target-"))
         and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","TARGET_GUARD")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        need(root.stat().st_mode & 0o777==0o700,"TARGET_PRIVATE")
    attempts=network_guard()
    data=root/"data"
    need(not any(os.environ.get(k) for k in ("CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","SECRET_KEY","MOBILE_PAIRING_KEY_HEX"))
         and not any(data.iterdir()) and not (root/"fresh-rehearsal.db").exists(),"TARGET_EMPTY")
    mark("TARGET_EMPTY")
    from backend.services import backup_pair_lab as pair,backup_recovery_lab as recovery,offline_backup_runtime_lab as offline
    from lab.lot05_r30_reference_contract import references
    from backend.services import acte_attachment_storage as storage
    from lab.lot05_j44a2_schema import describe
    from lab.lot05_j44a3_r3_photos import check_schema
    from lab.lot05_j44full_iam_persistent_lock import probe,create_marker
    args={k:receipt[k] for k in ("cabinet_id","pair_id","pair_sha256")}
    def recover(**changes):
        return recovery.open_envelope(transfer,**{**args,"recovery_code":code,**changes})
    def refused(reason,**changes):
        try:
            recover(**changes)
        except ValueError as exc:
            need(str(exc)==reason,"RECOVERY_REASON")
        else:
            raise AssertionError("R30_RECOVERY_ALLOWED")
    refused("RECOVERY_AUTHENTICATION",recovery_code=secrets.token_hex(32))
    mark("WRONG_CODE")
    refused("RECOVERY_IDENTITY",cabinet_id=uid())
    mark("WRONG_IDENTITY")
    material=recover()
    (data/"media").mkdir()
    (data/"backups").mkdir()
    archive=transfer/("pair-"+args["pair_id"]+".zip")
    local=data/"backups"/archive.name
    shutil.copyfile(archive,local)
    with os.fdopen(os.open(data/"backup.key",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(material.backup_key)
        f.flush()
        os.fsync(f.fileno())
    os.environ["CABINET_MASTER_KEY_HEX"]=material.master_hex
    os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1",DC_R30B_DOCUMENT_CONTEXT_LAB="1",DC_R30FINAL_LEGACY_LAB="1")
    if receipt.get("base_archive") is True:
        os.environ["DC_R33_BASE_ARCHIVE_LAB"]="1"
    key=material.sqlcipher_passphrase
    manifest=pair.verify_pair(root,cabinet_id=args["cabinet_id"],pair_id=args["pair_id"],passphrase=key)
    with pair._scratch_directory(prefix=".r30-rehearsal-independent-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(local,scratch)
        quarantine=scratch/"dc-restore-quarantine"
        quarantine.mkdir()
        create_marker(quarantine)
        restored=quarantine/"restored.db"
        restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        if os.name=="nt":
            media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
        else:
            # Deliberately permissive process umask inside isolated target.
            # Restored files/directories must be private without repair.
            previous_umask=os.umask(0)
            try:
                media=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            finally:
                os.umask(previous_umask)
        schema,rows=offline.inventory(restored,key,check_scope=False)
        refs,files=references(restored,media,key)
        with closing(offline._conn(restored,key)) as c:
            check_schema(describe(c))
        need(sha(restored)==manifest["snapshot_sha256"] and sha(local)==args["pair_sha256"]
             and digest([schema,rows,refs,files])==receipt["oracle"],"INDEPENDENT")
        mark("INDEPENDENT_READBACK")
        from lab.lot05_r30final_registry import opaque_witness
        with closing(offline._conn(restored,key)) as c:
            need(digest(opaque_witness(c))==receipt["opaque_oracle"],"OPAQUE_INDEPENDENT")
        mark("OPAQUE_INDEPENDENT_READBACK")
        if os.name=="nt":
            assert_private_tree(root)
        else:
            for p in [media,*media.rglob("*")]:
                mode=p.lstat().st_mode
                need((stat.S_ISDIR(mode) and stat.S_IMODE(mode)==0o700) or
                     (stat.S_ISREG(mode) and stat.S_IMODE(mode)==0o600 and p.stat().st_nlink==1),
                     "PRIVATE_MEDIA")
        mark("PRIVATE_MEDIA")
        previous=os.environ["MEDIA_ROOT"]
        try:
            os.environ["MEDIA_ROOT"]=str(media)
            plain,_=storage.read_attachment(tuple(receipt["binding"]),receipt["name"])
            need(hashlib.sha256(plain).hexdigest()==receipt["plain_sha256"],"PRODUCT_ATTACHMENT")
        finally:
            os.environ["MEDIA_ROOT"]=previous
        need(pair._inventory(media)==files,"MEDIA_UNCHANGED")
        mark("PRODUCT_ATTACHMENT")
        from backend.services.acte_attachment_access import legacy_attachment_path
        prefix="legacy-actes-v1/actes/"
        need(len(receipt["legacy"])==2 and all(k.startswith(prefix) and files.get(k)==v for k,v in receipt["legacy"].items()),"LEGACY_RECEIPT")
        for rel,expected in receipt["legacy"].items():
            historical=legacy_attachment_path(str(media/"legacy-actes-v1"),rel[len(prefix):])
            need([historical.stat().st_size,sha(historical)]==expected,"LEGACY_PRODUCT")
        mark("INDEPENDENT_LEGACY_PATH")
        if receipt.get("base_archive") is True:
            from backend.services.archive_service import ArchiveService
            from types import SimpleNamespace
            with closing(offline._conn(restored,key)) as c:
                row=c.execute("SELECT file_path,file_size,file_hash FROM document_archives WHERE file_path LIKE 'legacy-archives/%'").fetchall()
            need(len(row)==1,"BASE_TARGET_ROW")
            value,size,document_hash=row[0]
            need(value=="legacy-archives/fake.pdf","BASE_TARGET_REFERENCE")
            previous=os.environ["MEDIA_ROOT"]
            try:
                os.environ["MEDIA_ROOT"]=str(media)
                path=ArchiveService._resolve_archive_storage_path(None,SimpleNamespace(file_path=value,file_size=size,file_hash=document_hash))
                need(path==media/"legacy-base-v1"/value and hashlib.sha256(path.read_bytes()).hexdigest()==document_hash
                     and path.stat().st_size==size and not (root/"legacy-base-fixture").exists(),"BASE_TARGET_READ")
            finally:
                os.environ["MEDIA_ROOT"]=previous
            print("R33_BASE_TARGET_READBACK_PASS",flush=True)
        native_hold(restored,key,receipt["blocker"])
        probe(restored)
        probe(restored)
        need(sha(restored)==manifest["snapshot_sha256"] and not attempts,"TARGET_HOLD")
        mark("TARGET_HOLD")
    if os.name=="nt":
        assert_private_tree(root)


def convergence(root,source,media,key,cabinet,blockers,schema,rows,refs,files,binding,name,plain,old,legacy,*,backup_callback=None):
    from backend.services import backup_pair_lab as pair
    from backend.services.backup_service import BackupService
    transfer=transfer_root()
    target=None
    try:
        code=secrets.token_hex(32)
        os.environ.update(DC_R30C_RECOVERY_LAB="1",DC_R29_ENVELOPE_LAB="1",
                          DC_R29_TRANSFER=str(transfer),DC_R29_RECOVERY_CODE=code)
        capture=backup_callback if backup_callback is not None else BackupService.backup_active_database
        result=capture()
        need(result["status"]=="LAB_PRESERVATION_VERIFIED" and result["lab_envelope_verified"] is True
             and result["references_scope"]=="A_PLUS_BC_DOCUMENT_CONTEXT_BOUNDED"
             and result["blockers"]==blockers and result["table_counts"]=={n:len(v) for n,v in rows.items()}
             and all(result.get(n) is False for n in ("cabinet_backup_verified","apply_permitted","boot_permitted","identity_activation")),"ENVELOPE_ENTRY")
        mark("ENVELOPE_ENTRY")
        backups=root/"data"/"backups"
        archive=backups/result["backup_filename"]
        args={"cabinet_id":cabinet,"pair_id":result["pair"],"pair_sha256":result["checksum"]}
        need(sha(archive)==sha(transfer/archive.name)==args["pair_sha256"]
             and {p.name for p in transfer.iterdir()}=={archive.name,"recovery.json"},"TRANSFER_BOUND")
        mark("TRANSFER_BOUND")
        target=new_root("dc-j41-win-r22-r28-r30-c-final-target-" if os.name=="nt" else "dc-j41-r22-r28-r30-c-final-target-")
        env=environment(target,False)
        if os.name!="nt":
            for n in ("data","rehearsal-media","runtime","home"):
                (target/n).chmod(0o700)
        from lab.lot05_r30final_registry import opaque_witness
        from backend.services import offline_backup_runtime_lab as offline
        with closing(offline._conn(source,key)) as c:
            opaque_oracle=digest(opaque_witness(c))
        receipt={**args,"oracle":digest([schema,rows,refs,files]),"opaque_oracle":opaque_oracle,"blocker":blockers[0],
                 "binding":binding,"name":name,"plain_sha256":hashlib.sha256(plain).hexdigest(),"legacy":legacy,
                  "base_archive":os.environ.get("DC_R33_BASE_ARCHIVE_LAB")=="1"}
        p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r30final_recovery","target",str(transfer)],
            env=env,input=json.dumps({"receipt":receipt,"code":code}),capture_output=True,text=True,
            encoding="utf-8",errors="replace",timeout=1800)
        expected=["R30FINAL_"+n+"_PASS" for n in TARGET_MARKS]
        if receipt["base_archive"]:
            expected.insert(expected.index("R30FINAL_TARGET_HOLD_PASS"),"R33_BASE_TARGET_READBACK_PASS")
        observed=[l for l in p.stdout.splitlines() if l in expected]
        for l in observed:
            print(l,flush=True)
        for l in p.stderr.splitlines():
            if re.fullmatch(r"R30FINAL_SAFE_(?:ERROR [A-Za-z_][A-Za-z0-9_]*|FRAME [a-z_0-9]+\.py \d+|REASON R30FINAL_[A-Z_]+)",l):
                print(l,file=sys.stderr,flush=True)
        need(p.returncode==0 and observed==expected,"TARGET")
        need(all((backups/n).is_file() and sha(backups/n)==h for n,h in old.items()),"OLD")
        mark("OLD_ARCHIVES")
    finally:
        for n in ("DC_R30C_RECOVERY_LAB","DC_R29_ENVELOPE_LAB","DC_R29_TRANSFER","DC_R29_RECOVERY_CODE"):
            os.environ.pop(n,None)
        for p in (target,transfer):
            if p is not None:
                shutil.rmtree(p)
                need(not p.exists(),"SECONDARY_CLEANUP")

if __name__=="__main__":
    try:
        need(len(sys.argv)==3 and sys.argv[1]=="target","ARGS")
        request=json.loads(sys.stdin.read())
        target_case(Path(sys.argv[2]),request["receipt"],request["code"])
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            n=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",n):
                print("R30FINAL_SAFE_FRAME "+n+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R30FINAL_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if isinstance(exc,AssertionError) and re.fullmatch(r"R30FINAL_[A-Z_]+",str(exc)):
            print("R30FINAL_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
