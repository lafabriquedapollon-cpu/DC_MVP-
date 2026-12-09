"""R33-G native cross-process exclusion witness in the isolated rehearsal only."""
import os
from pathlib import Path
import subprocess
import sys
from contextlib import closing


def need(ok,reason):
    if not ok:
        raise AssertionError("R33_"+reason)


def child():
    # The child inherits only the existing synthetic rehearsal environment.
    # Never put keys, SQL, or paths in the command line or diagnostic output.
    from lab.lot05_r22_iam import guard,network_guard
    root=guard()
    attempts=network_guard()
    from backend.core.runtime_supervisor import RuntimeSupervisor
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services.backup_pair_lab import _open_db
    from sqlcipher3 import dbapi2
    lease=RuntimeSupervisor(8765,runtime_dir=root/"runtime").try_acquire_instance()
    if lease is not None:
        lease.release()
        raise AssertionError("R33_EXTERNAL_INSTANCE_ADMITTED")
    with closing(_open_db(root/"fresh-rehearsal.db",sqlcipher_passphrase())) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except dbapi2.OperationalError as exc:
            # Distinguish actual lock contention from a corrupt DB or wrong key.
            need(str(exc).lower() in ("database is locked","database table is locked"),"EXTERNAL_DB_REASON")
        else:
            db.rollback()
            raise AssertionError("R33_EXTERNAL_DB_ADMITTED")
    need(not attempts,"EXTERNAL_NETWORK")
    print("R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS",flush=True)


def probe_inside_native_locks():
    from backend.services.backup_runtime_boundary_lab import require_capture_owner
    require_capture_owner()
    p=subprocess.run([sys.executable,"-B","-m","lab.lot05_r33_external"],
                     stdin=subprocess.DEVNULL,capture_output=True,text=True,
                     encoding="utf-8",errors="replace",timeout=180)
    need(p.returncode==0 and p.stdout.splitlines().count(
        "R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS")==1,"EXTERNAL_CHILD")
    print("R33_EXTERNAL_INSTANCE_AND_DB_REFUSED_PASS",flush=True)


if __name__=="__main__":
    try:
        child()
    except BaseException as exc:
        print("R33_EXTERNAL_CHILD_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        sys.exit(1)
