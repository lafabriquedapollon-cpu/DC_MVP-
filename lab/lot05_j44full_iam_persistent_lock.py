"""R18 native pre-import quarantine for reserved restoration workspaces.

The R17 unmarked historical oracle remains offline. R18 copies it only after
creating a deny-only provenance workspace, never starts the API, never modifies
the encrypted evidence or grants runtime authority. Product active-path apply
integration and unrestricted copies outside reserved roots remain HOLD.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from backend.core.restore_provenance import MARKER,DENIAL
from backend.services import offline_backup_runtime_lab as offline

MARKS=("PERSISTED_MARKER","PRE_DB_DENIAL","RESTART_REATTESTATION",
       "MISSING_MARKER","ALTERED_MARKER","RENAMED_MARKED_ROOT",
       "PATH_ALIAS","GUIDED_RESTORE_NAMESPACE","NORMAL_POLICY_UNCHANGED","EVIDENCE_UNCHANGED")
TERMINAL="J44LOCK_10_CHECKS_COMPLETE_STAGING_ONLY"

def need(ok,label):
    if not ok:
        raise ValueError("LOCK_"+label)

def mark(label):
    print("J44LOCK_"+label+"_PASS",flush=True)

CHILD=r"""
import os,sys
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed,REHEARSAL_MIGRATION_ONLY
from backend.core.restore_provenance import DENIAL
assert settings.DATABASE_URL==os.environ["DATABASE_URL"]
assert "backend.database" not in sys.modules
if sys.argv[1]=="normal":
    assert assert_runtime_startup_allowed(settings)==REHEARSAL_MIGRATION_ONLY
    assert "backend.database" not in sys.modules
    print("LOCK_CHILD_NORMAL_POLICY")
else:
    try:
        assert_runtime_startup_allowed(settings)
    except RuntimeError as exc:
        assert str(exc)==DENIAL
    else:
        raise AssertionError("LOCK_POLICY_ALLOWED")
    try:
        import backend.main
    except RuntimeError as exc:
        assert str(exc)==DENIAL
        assert "backend.database" not in sys.modules
        assert "backend.main" not in sys.modules
        print("LOCK_CHILD_PRE_DB_DENIED")
    else:
        raise AssertionError("LOCK_MAIN_ALLOWED")
"""

def probe(path, normal=False):
    from backend.core.runtime_safety import database_target_fingerprint
    env=os.environ.copy()
    target=f"sqlite:///{path}"
    env["DATABASE_URL"]=target
    env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(target)
    need(env.get("DIGITALCROWN_ISOLATED_RUNTIME")=="true"
         and env.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and not env.get("PATIENT_COMPANION_RELAY_URL")
         and not env.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET"),"CHILD_CONFIG")
    p=subprocess.run([sys.executable,"-B","-c",CHILD,"normal" if normal else "denied"],
        env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120)
    marker="LOCK_CHILD_NORMAL_POLICY" if normal else "LOCK_CHILD_PRE_DB_DENIED"
    need(p.returncode==0 and p.stdout.splitlines().count(marker)==1,"CHILD_"+("NORMAL" if normal else "DENIED"))

def create_marker(directory):
    with (directory/MARKER).open("xb") as f:
        f.write(b"RESTORED_EVIDENCE_ONLY_V1\n")
        f.flush()
        os.fsync(f.fileno())
    if os.name=="posix":
        fd=os.open(directory,os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

def campaign(root,restored,media,key,rows):
    from backend.services import backup_pair_lab as pair
    need(os.environ.get("GITHUB_ACTIONS")=="true" and root==Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True),"LAB")
    need(restored.name=="restored.db" and restored.is_file() and not restored.is_symlink()
         and root in restored.resolve().parents and root in media.resolve().parents,"PATH")
    if os.name=="nt":
        from backend.services import windows_pair_acl_lab as acl
        acl.assert_private_tree(root)
    else:
        need(offline.guard()[0]==root,"GUARD")
    initial=pair.archive._sha256(restored)
    files=pair._inventory(media)
    with pair._scratch_directory(prefix=".r18-lock-",dir=root) as tmp:
        scratch=Path(tmp)
        directory=scratch/"dc-restore-quarantine"
        directory.mkdir(mode=0o700)
        create_marker(directory)
        copy=directory/"restored.db"
        shutil.copyfile(restored,copy)
        need((directory/MARKER).read_bytes()==b"RESTORED_EVIDENCE_ONLY_V1\n"
             and pair.archive._sha256(copy)==initial,"PERSISTED")
        mark("PERSISTED_MARKER")
        probe(copy)
        mark("PRE_DB_DENIAL")
        probe(copy)  # independent process, fresh exact target attestation
        mark("RESTART_REATTESTATION")
        (directory/MARKER).unlink()
        probe(copy)
        mark("MISSING_MARKER")
        (directory/MARKER).write_bytes(b"invalid")
        probe(copy)
        mark("ALTERED_MARKER")
        renamed=scratch/"renamed-evidence"
        directory.rename(renamed)
        copy=renamed/"restored.db"
        probe(copy)
        mark("RENAMED_MARKED_ROOT")
        child=renamed/"child"
        child.mkdir()
        probe(child/".."/"restored.db")
        if os.name=="posix":
            alias=scratch/"alias"
            alias.symlink_to(renamed,target_is_directory=True)
            probe(alias/"restored.db")
            alias.unlink()
        mark("PATH_ALIAS")
        guided=scratch/"guided-restore"
        renamed.rename(guided)
        copy=guided/"restored.db"
        (guided/MARKER).unlink()
        probe(copy)
        mark("GUIDED_RESTORE_NAMESPACE")
        probe(root/"fresh-rehearsal.db",normal=True)
        mark("NORMAL_POLICY_UNCHANGED")
        offline._sidecars(copy)
        need(pair.archive._sha256(copy)==initial and offline.inventory(copy,key,check_scope=False)[1]==rows,"COPY_CHANGED")
        offline._sidecars(copy)
    offline._sidecars(restored)
    need(pair.archive._sha256(restored)==initial and pair._inventory(media)==files
         and offline.inventory(restored,key,check_scope=False)[1]==rows,"SOURCE_CHANGED")
    offline._sidecars(restored)
    if os.name=="nt":
        acl.assert_private_tree(root)
    mark("EVIDENCE_UNCHANGED")
    print(TERMINAL,flush=True)
