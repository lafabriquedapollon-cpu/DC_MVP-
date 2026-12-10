"""R27 opt-in product-entry candidate: offline synthetic CI, never cabinet backup.
The proven LAB pair engine retains its own guards. No activation or release.
Only the existing eight-table scope is admissible in this pilot.
"""
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

FLAG="DC_R27_PAIR_LAB"
PRESERVE_FLAG="DC_R28_PRESERVATION_LAB"

def _preservation():
    return os.environ.get(PRESERVE_FLAG)=="1"

def _guard():
    from backend.core.paths import AppPaths
    from backend.core.runtime_safety import is_explicitly_isolated
    preserve=_preservation()
    if ((preserve and os.environ.get(FLAG)=="1") or (not preserve and os.environ.get(FLAG)!="1")
            or os.environ.get("GITHUB_ACTIONS")!="true"
            or os.environ.get("ENVIRONMENT")!="e2e_install_rehearsal"
            or getattr(sys,"frozen",False)):
        raise ValueError("R27_GUARD")
    root=Path(os.environ["DC_LAB_ROOT"])
    prefixes=("dc-j41-r22-r28-","dc-j41-win-r22-r28-") if preserve else ("dc-j41-r22-r27-","dc-j41-win-r22-r27-")
    if (root.resolve(strict=True)!=root or root.parent!=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            or not root.name.startswith(prefixes)):
        raise ValueError("R27_ROOT")
    db,media,data,runtime=root/"fresh-rehearsal.db",root/"rehearsal-media",root/"data",root/"runtime"
    if (os.environ.get("DATABASE_URL")!=f"sqlite:///{db}" or os.environ.get("MEDIA_ROOT")!=str(media)
            or os.environ.get("DIGITALCROWN_USER_DATA_DIR")!=str(data)
            or os.environ.get("DIGITALCROWN_RUNTIME_DIR")!=str(runtime)
            or AppPaths.get_user_data_dir()!=data or AppPaths.get_runtime_dir()!=runtime
            or not is_explicitly_isolated(os.environ["DATABASE_URL"])
            or os.environ.get("PATIENT_COMPANION_RELAY_URL")
            or os.environ.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET")):
        raise ValueError("R27_CONFIG")
    if os.name=="nt":
        from backend.services.windows_pair_acl_lab import assert_private_tree
        assert_private_tree(root)
    else:
        from backend.services.offline_backup_runtime_lab import guard
        if guard()!=(root,db,media):
            raise ValueError("R27_POSIX")
    return root,db,media,data,runtime

def _need(ok,reason):
    if not ok:
        raise ValueError(reason)

def _capture():
    if os.environ.get("DC_R33_BOUNDARY_LAB")=="1":
        from backend.services.backup_runtime_boundary_lab import require_capture_owner
        require_capture_owner()
    root,source,media,data,runtime=_guard()
    preserve=_preservation()
    wal_candidate=os.environ.get("DC_R33_WAL_CAPTURE_LAB")=="1"
    if wal_candidate:
        _need(preserve and os.environ.get("DC_R33_BOUNDARY_LAB")=="1","R33_WAL_SCOPE")
    extended=os.environ.get("DC_R30_REFERENCES_LAB")=="1"
    documents=os.environ.get("DC_R30B_DOCUMENT_CONTEXT_LAB")=="1"
    if documents:
        _need(extended,"R30B_CONTEXT")
    if extended:
        _need(preserve and root.name.startswith(("dc-j41-r22-r28-r30-","dc-j41-win-r22-r28-r30-")),"R30_CONTEXT")
    convergence=os.environ.get("DC_R30C_RECOVERY_LAB")=="1"
    envelope=os.environ.get("DC_R29_ENVELOPE_LAB")=="1"
    if convergence:
        _need(extended and documents and envelope and root.name.startswith(("dc-j41-r22-r28-r30-c-","dc-j41-win-r22-r28-r30-c-")),"R30C_CONTEXT")
    if envelope:
        # R29 is a strictly narrower opt-in inside R28's isolated CI root.
        _need(preserve and (convergence or root.name.startswith(("dc-j41-r22-r28-r29-","dc-j41-win-r22-r28-r29-"))),"R29_CONTEXT")
        from backend.services import backup_recovery_lab as recovery
        transfer=recovery._transfer(Path(os.environ["DC_R29_TRANSFER"]))
        code=recovery._hex(os.environ["DC_R29_RECOVERY_CODE"],"R29_CODE")
        _need(transfer!=root and not any(transfer.iterdir()),"R29_TRANSFER_NOT_EMPTY")
    from backend.core.key_material import sqlcipher_passphrase
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.core.media_paths import get_media_root
    from backend import database
    from backend.services import offline_backup_runtime_lab as offline,backup_pair_lab as pair
    # database.py normalizes the SQLCipher URL to forward slashes on Windows.
    # Compare native absolute paths, not separator-dependent strings. Keep
    # the exact attested target and reject aliases or a different file.
    engine_path=database.engine.url.database
    _need(isinstance(engine_path,str) and bool(engine_path),"R27_ACTIVE_DB_PATH")
    actual=Path(engine_path)
    _need(actual.is_absolute() and actual==source and actual.resolve(strict=True)==source,
          "R27_ACTIVE_DB_PATH")
    _need(get_media_root()==media,"R27_ACTIVE_MEDIA_PATH")
    _need(database.engine.dialect.name=="sqlite" and database.engine.dialect.driver=="pysqlcipher","R27_ENGINE")
    key=sqlcipher_passphrase()
    def reference_inventory(path, media_root):
        if extended:
            from lab.lot05_r30_reference_contract import references
            return references(path,media_root,key)
        return offline.references(path,media_root,key)
    # Scope exception is local to guarded evidence capture, not admission.
    def evidence_inventory(path):
        value=offline.inventory(path,key,check_scope=not preserve)
        if preserve:
            from lab.lot05_j44a2_schema import describe
            from lab.lot05_j44a3_r3_photos import check_schema
            from lab.lot05_j44full_families import FAMILIES
            with closing(offline._conn(path,key)) as conn:
                check_schema(describe(conn))
            _need(set(value[1])=={n for names in FAMILIES.values() for n in names}
                  and set(FAMILIES["A"])==offline.REVIEWED,"R28_REGISTRY")
        return value
    supervisor=RuntimeSupervisor(8765,runtime_dir=runtime)
    _need(not supervisor.lock_path.is_symlink(),"R27_LOCK_PATH")
    lease=supervisor.try_acquire_instance()
    _need(lease is not None,"R27_RUNTIME_BUSY")
    with lease:
        database.engine.dispose()
        offline._sidecars(source)
        pair._regular(source)
        stage,stage_media,backups=data/"cabinet.db",data/"media",data/"backups"
        _need(not any(os.path.lexists(x) for x in (stage,stage_media)),"R27_STAGE_EXISTS")
        if not backups.exists():
            backups.mkdir() if os.name=="nt" else backups.mkdir(mode=0o700)
        _need(backups.is_dir() and not backups.is_symlink(),"R27_BACKUPS")
        original=pair.archive._sha256(source)
        owned_db=owned_media=False
        with closing(pair._open_db(source,key)) as lock:
            mode=lock.execute("PRAGMA journal_mode").fetchone()
            _need(mode in (("delete",),("wal",)),"R33_JOURNAL_MODE")
            wal=wal_candidate and mode==("wal",)
            lock.execute("BEGIN IMMEDIATE")
            try:
                if os.environ.get("DC_R33_BOUNDARY_LAB")=="1" and os.environ.get("DC_R33_EXTERNAL_PROOF")=="1":
                    from lab.lot05_r33_external import probe_inside_native_locks
                    probe_inside_native_locks()
                if not wal:
                    offline._sidecars(source)
                # WAL sidecars are SQLite-owned under the native writer lock;
                # never copy, remove or checkpoint them manually. Logical
                # inventory and encrypted SQLCipher export include committed WAL.
                schema,rows=evidence_inventory(source)
                _need(len(rows)==130 and set(offline.REVIEWED)<=set(rows),"R27_BASELINE")
                # The pair identity is a canonical UUID, not the 16-character URL slug.
                owners=lock.execute("SELECT id FROM cabinet_configs").fetchall()
                _need(len(owners)==1,"R27_CABINET")
                cabinet=pair._identity(owners[0][0])
                refs,files=reference_inventory(source,media)
                if os.environ.get("DC_R33_BASE_ARCHIVE_LAB")=="1":
                    from backend.services.backup_base_archive_lab import validate_source
                    base_witness=validate_source(lock,media)
                    _need(bool(base_witness) and all(files.get(k)==v for k,v in base_witness.items()),"R33_BASE_ARCHIVE_SOURCE")
                if wal:
                    # Export in private owned scratch. A failed export must
                    # not leave untracked clinical staging at a reusable name.
                    from backend.services.backup_service import BackupService
                    with pair._scratch_directory(prefix=".r33-wal-export-",dir=data) as tmp:
                        exported=Path(tmp)/"snapshot.db"
                        BackupService._export_sqlcipher_snapshot(source,exported,key)
                        offline._sidecars(exported)
                        _need(evidence_inventory(exported)==(schema,rows),"R33_WAL_EXPORT_ROWS")
                        with closing(pair._open_db(exported,key)) as snapshot:
                            _need(snapshot.execute("PRAGMA journal_mode").fetchone()==("delete",),"R33_WAL_EXPORT_MODE")
                        with stage.open("xb") as out:
                            owned_db=True
                            with exported.open("rb") as src:
                                shutil.copyfileobj(src,out)
                    offline._sidecars(stage)
                else:
                    with stage.open("xb") as out:
                        owned_db=True
                        with source.open("rb") as src:
                            shutil.copyfileobj(src,out)
                stage_media.mkdir() if os.name=="nt" else stage_media.mkdir(mode=0o700)
                owned_media=True
                for name in files:
                    dst=stage_media/name
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    with dst.open("xb") as out,(media/name).open("rb") as src:
                        shutil.copyfileobj(src,out)
                _need((evidence_inventory(stage)==(schema,rows) if wal else pair.archive._sha256(stage)==original)
                      and pair._inventory(stage_media)==files,"R27_STAGE")
                point=str(uuid4())
                result=pair.build_pair(root,cabinet_id=cabinet,pair_id=point,passphrase=key)
                target=backups/("pair-"+point+".zip")
                manifest=pair.verify_pair(root,cabinet_id=cabinet,pair_id=point,passphrase=key)
                _need(result["sha256"]==pair.archive._sha256(target) and manifest["inventory"]==files
                      and not result["cabinet_backup_verified"],"R27_MANIFEST")
                with pair._scratch_directory(prefix=".r27-oracle-",dir=root) as tmp:
                    scratch=Path(tmp)
                    pair._unpack(target,scratch)
                    if preserve:
                        from lab.lot05_j44full_iam_persistent_lock import create_marker
                        quarantine=scratch/"dc-restore-quarantine"
                        quarantine.mkdir()
                        create_marker(quarantine)
                        restored=quarantine/"restored.db"
                    else:
                        restored=scratch/"restored.db"
                    restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
                    recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
                    _need(pair.archive._sha256(restored)==manifest["snapshot_sha256"]
                          and evidence_inventory(restored)==(schema,rows)
                          and reference_inventory(restored,recovered)==(refs,files),"R27_RESTORED")
                _need(pair.archive._sha256(source)==original and pair._inventory(media)==files
                      and evidence_inventory(source)==(schema,rows),"R27_SOURCE_CHANGED")
                if wal:
                    _need(lock.execute("PRAGMA journal_mode").fetchone()==("wal",),"R33_WAL_MODE_CHANGED")
                else:
                    offline._sidecars(source)
                if envelope:
                    # Existing recovery engine still sees the attested staging
                    # tree. The transfer is independent, private and empty.
                    copied=transfer/target.name
                    with copied.open("xb") as out,target.open("rb") as src:
                        shutil.copyfileobj(src,out)
                    if os.name!="nt":
                        copied.chmod(0o600)
                    args={"cabinet_id":cabinet,"pair_id":point,"pair_sha256":result["sha256"]}
                    receipt=recovery.create_envelope(root,transfer,**args,passphrase=key,recovery_code=code)
                    _need(receipt["status"]==("LAB_RECOVERY_WINDOWS_READBACK_VERIFIED" if os.name=="nt" else "LAB_RECOVERY_ENVELOPE_VERIFIED")
                          and receipt["pair_sha256"]==result["sha256"]
                          and receipt["cabinet_recovery_verified"] is False,"R29_ENVELOPE")
                if os.environ.get("DC_R33_BASE_ARCHIVE_LAB")=="1":
                    _need(validate_source(lock,media)==base_witness,"R33_BASE_ARCHIVE_CHANGED")
                if preserve:
                    # Derived report bound to verified archive hash, not a receipt.
                    report={"status":"LAB_PRESERVATION_VERIFIED","backup_scope":"LAB_EVIDENCE_ONLY",
                            "backup_filename":target.name,"checksum":result["sha256"],"pair":point,
                            "table_counts":{n:len(v) for n,v in sorted(rows.items())},
                            "blockers":[n for n,v in sorted(rows.items()) if v and n not in offline.REVIEWED],
                            "database_verified":True,"media_pair_verified":True,
                            "references_scope":("A_PLUS_BC_DOCUMENT_CONTEXT_BOUNDED" if documents else "A_PLUS_BC_BOUNDED") if extended else "A_ONLY","cabinet_backup_verified":False,
                            "lab_envelope_verified":envelope,
                            "apply_permitted":False,"boot_permitted":False,"identity_activation":False}
                else:
                    report={"status":"LAB_PAIR_ENTRY_VERIFIED","backup_scope":"LAB_DB_MEDIA_PAIR",
                        "backup_filename":target.name,"checksum":result["sha256"],"pair":point,
                        "database_verified":True,"media_pair_verified":True,"cabinet_backup_verified":False,
                        "apply_permitted":False,"boot_permitted":False}
            finally:
                lock.rollback()
                if owned_db:
                    stage.unlink()
                if owned_media:
                    shutil.rmtree(stage_media)
        if wal:
            # Last native handle closes its own sidecars; any remaining
            # handle/residue is a refusal, never permission to unlink.
            offline._sidecars(source)
            with closing(pair._open_db(source,key)) as mode_check:
                _need(mode_check.execute("PRAGMA journal_mode").fetchone()==("wal",),"R33_WAL_MODE_CHANGED")
            offline._sidecars(source)
            _need(pair.archive._sha256(source)==original and evidence_inventory(source)==(schema,rows)
                  and reference_inventory(source,media)==(refs,files),"R33_WAL_SOURCE_CHANGED")
        # The native instance lock is still held. Publication follows successful
        # readback, final source revalidation and removal of owned staging.
        if os.environ.get("DC_R33_PUBLICATION_LAB")=="1":
            from backend.services.backup_publication_lab import commit
            _need(preserve and os.environ.get("DC_R33_BOUNDARY_LAB")=="1","R33_PUBLICATION_SCOPE")
            if envelope:
                recovery.open_envelope(transfer,cabinet_id=cabinet,pair_id=point,
                                       pair_sha256=result["sha256"],recovery_code=code)
            record=commit(root,cabinet=cabinet,pair_id=point,pair_hash=result["sha256"],
                          envelope_path=(transfer/"recovery.json") if envelope else None)
            _need(record["pair_sha256"]==report["checksum"],"R33_PUBLICATION_BINDING")
        return report


def capture():
    # Bounded result: never expose a DB path, key or SQL from an exception.
    # No fallback to database-only success when a pair was requested.
    try:
        result=_capture()
    except Exception as exc:
        # Safe diagnostics only for an independently attested LAB root.
        # Never print exception text, paths, SQL or local values.
        try:
            _guard()
        except Exception:
            pass
        else:
            import re, traceback
            for frame in traceback.extract_tb(exc.__traceback__):
                name=Path(frame.filename).name
                if name in {"backup_entry_pair_lab.py","backup_pair_lab.py","offline_backup_runtime_lab.py","backup_service.py","windows_pair_acl_lab.py","backup_recovery_lab.py"}:
                    print("R27_SAFE_FRAME "+name+" "+str(frame.lineno),file=sys.stderr,flush=True)
            if type(exc) in (ValueError,RuntimeError,FileExistsError,FileNotFoundError,PermissionError,AssertionError):
                print("R27_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
            else:
                print("R27_SAFE_ERROR OtherError",file=sys.stderr,flush=True)
        return {"status":"FAILED","error_code":"R28_PRESERVATION_REFUSED" if _preservation() else "R27_PAIR_REFUSED",
                "backup_scope":"LAB_EVIDENCE_ONLY" if _preservation() else "LAB_DB_MEDIA_PAIR",
                "backup_filename":None,"database_verified":False,"media_pair_verified":False,
                "cabinet_backup_verified":False,"apply_permitted":False,"boot_permitted":False}
    return result
