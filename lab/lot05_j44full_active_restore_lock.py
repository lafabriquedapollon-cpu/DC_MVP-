"""R19 candidate active-target swap and rollback, no runtime launch."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from backend.core.restore_provenance import active_lock_paths,arm_active_restore,DENIAL
from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44full_iam_persistent_lock import probe

MARKS=("UNARMED_NOMINAL","RESCUE_VERIFIED","INTERRUPTED_BEFORE_SWAP",
       "NATIVE_SWAP_INTERRUPTED","POST_SWAP_BOOT_DENIED","DUPLICATE_ARM_DENIED",
       "HOLD_ONLY_DENIED","RECEIPT_ONLY_DENIED","CORRUPT_RECEIPT_DENIED",
       "ROLLBACK_EXACT","ROLLBACK_REMAINS_DENIED","EVIDENCE_UNCHANGED")
TERMINAL="J44ACTIVE_12_CHECKS_COMPLETE_NO_RELEASE"

def need(ok,label):
    if not ok:
        raise ValueError("ACTIVE_"+label)

def mark(label):
    print("J44ACTIVE_"+label+"_PASS",flush=True)

CHILD=r"""
import os,sys
from pathlib import Path
from backend.core.restore_provenance import arm_active_restore
from backend.services.guided_restore_worker import GuidedRestoreWorker
root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
target=Path(sys.argv[2]).resolve(strict=True)
source=Path(sys.argv[3]).resolve(strict=True)
assert os.environ["GITHUB_ACTIONS"]=="true"
assert os.environ["ENVIRONMENT"]=="e2e_install_rehearsal"
assert root in target.parents and root in source.parents
assert target.name=="active.db" and source.name=="database.enc"
assert target.parent.name in ("before","after")
if sys.argv[1]=="before":
    arm_active_restore(target)
    os._exit(71)
assert sys.argv[1]=="after"
GuidedRestoreWorker.apply_database_quarantined(source,target,"pysqlcipher")
os._exit(72)
"""

def interrupt(mode,target,source):
    env=os.environ.copy()
    p=subprocess.run([sys.executable,"-B","-c",CHILD,mode,str(target),str(source)],
        env=env,capture_output=True,timeout=120)
    need(p.returncode=={"before":71,"after":72}[mode],"CHILD_"+mode.upper())

def campaign(root,original,restored,source,media,key,rows):
    from backend.services import backup_pair_lab as pair
    from backend.services.guided_restore_worker import GuidedRestoreWorker as worker
    need(os.environ.get("GITHUB_ACTIONS")=="true" and root==Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True),"LAB")
    need(original==root/"fresh-rehearsal.db" and restored.name=="restored.db"
         and source.name=="database.enc" and root in source.resolve().parents
         and root in restored.resolve().parents and root in media.resolve().parents,"PATH")
    if os.name=="nt":
        from backend.services import windows_pair_acl_lab as acl
        acl.assert_private_tree(root)
    else:
        need(offline.guard()[0]==root,"GUARD")
    old_hash=pair.archive._sha256(original)
    new_hash=pair.archive._sha256(restored)
    enc_hash=pair.archive._sha256(source)
    old_rows=offline.inventory(original,key,check_scope=False)
    files=pair._inventory(media)
    need(old_hash!=new_hash,"DISTINCT_FIXTURE")
    with pair._scratch_directory(prefix=".r19-active-",dir=root) as tmp:
        scratch=Path(tmp)
        before=scratch/"before"
        after=scratch/"after"
        before.mkdir(mode=0o700)
        after.mkdir(mode=0o700)
        a=before/"active.db"
        b=after/"active.db"
        for target in (a,b):
            shutil.copyfile(original,target)
            need(pair.archive._sha256(target)==old_hash,"COPY")
        probe(b,normal=True)
        mark("UNARMED_NOMINAL")
        rescue=scratch/"rescue"
        need(worker._rescue_database(b,rescue)==["clinical_vault.db"],"RESCUE_FILES")
        worker._verify_database_rescue(rescue,"pysqlcipher")
        need(pair.archive._sha256(rescue/"clinical_vault.db")==old_hash,"RESCUE_HASH")
        mark("RESCUE_VERIFIED")
        interrupt("before",a,source)
        need(pair.archive._sha256(a)==old_hash and all(p.exists() for p in active_lock_paths(a)),"PRE_SWAP")
        probe(a)
        mark("INTERRUPTED_BEFORE_SWAP")
        interrupt("after",b,source)
        need(pair.archive._sha256(b)==new_hash and all(p.exists() for p in active_lock_paths(b))
             and offline.inventory(b,key,check_scope=False)[1]==rows,"POST_SWAP")
        mark("NATIVE_SWAP_INTERRUPTED")
        probe(b)
        mark("POST_SWAP_BOOT_DENIED")
        try:
            arm_active_restore(b)
        except RuntimeError as exc:
            need(str(exc)==DENIAL,"DUPLICATE_REASON")
        else:
            raise AssertionError("ACTIVE_DUPLICATE_ALLOWED")
        mark("DUPLICATE_ARM_DENIED")
        hold,receipt=active_lock_paths(b)
        receipt.unlink()
        probe(b)
        mark("HOLD_ONLY_DENIED")
        receipt.write_bytes(b"RESTORE_ACTIVE_HOLD_V1\n")
        hold.rmdir()
        probe(b)
        mark("RECEIPT_ONLY_DENIED")
        receipt.write_bytes(b"corrupt")
        probe(b)
        mark("CORRUPT_RECEIPT_DENIED")
        hold.mkdir(mode=0o700)
        worker._restore_database_from_rescue(b,rescue)
        need(pair.archive._sha256(b)==old_hash and offline.inventory(b,key,check_scope=False)==old_rows,"ROLLBACK")
        offline._sidecars(b)
        mark("ROLLBACK_EXACT")
        probe(b)
        mark("ROLLBACK_REMAINS_DENIED")
    need(pair.archive._sha256(original)==old_hash and pair.archive._sha256(restored)==new_hash
         and pair.archive._sha256(source)==enc_hash and pair._inventory(media)==files
         and offline.inventory(restored,key,check_scope=False)[1]==rows,"EVIDENCE")
    offline._sidecars(original)
    offline._sidecars(restored)
    if os.name=="nt":
        acl.assert_private_tree(root)
    mark("EVIDENCE_UNCHANGED")
    print(TERMINAL,flush=True)
