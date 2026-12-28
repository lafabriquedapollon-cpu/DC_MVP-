"""Full R12 entry: positive platform first-start after independently admitted installation.
Clinical startup remains separate and denied until its genuine policy is integrated.
"""
import base64,json,os,sys
from functools import partial
from pathlib import Path
from local_owner_admission_common import (
    parse_pending_reference,verify_installed,fixed_pending_roots,unseal,RECORD,MAX_REF,require,Refused,_ordinary,verify_private_acl
)

def main():
    require(os.name=="nt" and getattr(sys,"frozen",False),"WINDOWS_FROZEN_ONLY")
    install,store=fixed_pending_roots()
    require(Path(sys.executable).parent.resolve(strict=True)==install and
            store.is_dir() and store.resolve(strict=True)==store and _ordinary(store),"ADMITTED_ROOT")
    record_path=store/RECORD
    require(record_path.is_file() and _ordinary(record_path) and record_path.stat().st_size<=MAX_REF*2,
            "ADMISSION_RECORD_REQUIRED")
    verify_private_acl([store,record_path])
    rec=json.loads(unseal(record_path.read_bytes()).decode("utf-8"))
    require(type(rec) is dict and set(rec)=={"reference_b64","reference_sha256","installation_root","key_hex"} and
            rec["installation_root"]==str(install),"ADMISSION_RECORD_SCOPE")
    ref=parse_pending_reference(base64.b64decode(rec["reference_b64"],validate=True),rec["reference_sha256"])
    verify_installed(install,ref)
    # Only after independent admission + installed exact inventory are rechecked.
    from platform_first_start_controller_candidate import Config
    from platform_first_start_store_candidate import initialize,open_store
    from platform_pending_first_start_ui_candidate import serve_pending_admitted
    cfg=Config(ref["installation_id"],ref["audience"],ref["expected_email"],ref["redirect_uri"])
    db=store/"platform_owner.db"
    if not db.exists():initialize(store,rec["key_hex"])
    verify_private_acl([store,db])
    print("Digital Crown first-start: "+cfg.redirect_uri.rsplit("/google/callback",1)[0]+"/")
    # No clinical mode, clinical DB, legacy User or backend import.
    serve_pending_admitted(cfg,partial(open_store,store,rec["key_hex"]),rec["reference_sha256"])

if __name__=="__main__":
    try:main()
    except (Refused,OSError,ValueError):raise SystemExit("LOCAL PLATFORM START REFUSED")
