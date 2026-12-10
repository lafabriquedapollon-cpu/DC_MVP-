"""R17: offline restoration quarantine evidence, not a product runtime gate.

Family D map groups the effect surfaces; it does not certify every state of
the 23 tables. No product server, Firebase, token issuance or relay is run.
A correctly reattested restored target is still a known product guard gap.
"""
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sys

from backend.services import offline_backup_runtime_lab as offline

# Source audit: auth.py / mobile.py, workstation_mode.py /
# station_patient_session.py, patient_companion_common.py / activation.py /
# pairing.py / shares.py, patient_companion_remote_worker.py /
# patient_companion_relay_worker.py, main.py lifespan.
SURFACES = {
    "staff_mobile": ("device_tokens","mobile_bridge_contexts",
        "mobile_paired_devices","mobile_passkey_credentials",
        "mobile_push_subscriptions","mobile_webauthn_challenges",
        "revoked_tokens","zka_pairing_tokens"),
    "station": ("workstation_modes","workstation_pairing_codes",
        "workstation_patient_sessions","workstation_security_policies"),
    "pocket": ("patient_companion_accesses","patient_companion_identities",
        "patient_companion_invitations","patient_companion_notification_receipts"),
    "remote": ("patient_companion_cabinet_remote_keys",
        "patient_companion_relay_bindings","patient_companion_relay_outbox",
        "patient_companion_remote_keysets","patient_companion_remote_receipts",
        "patient_companion_teleconsult_sessions","patient_companion_teleconsult_signals"),
}
MARKS=("FAMILY_D_REGISTRY","ACTIVE_ROWS_PRESERVED","CANDIDATE_BOOT_DENIED",
       "STALE_ATTESTATION_DENIED","MISSING_ATTESTATION_DENIED",
       "PRODUCT_REATTESTATION_GAP","REATTESTED_CANDIDATE_DENIED","EVIDENCE_UNCHANGED")
TERMINAL="J44IAM_8_CHECKS_COMPLETE_OFFLINE_HOLD"

def need(ok,reason):
    if not ok:
        raise ValueError("IAM_"+reason)

def mark(label):
    print("J44IAM_"+label+"_PASS",flush=True)

def quarantine_intent(intent):
    # Explicit LAB-only policy: the restored evidence has no runtime authority.
    # No caller-controlled release switch; unknown effects fail closed as well.
    if intent != "offline_inventory":
        raise PermissionError("IAM_RESTORED_EVIDENCE_QUARANTINED")

def deny(intent):
    try:
        quarantine_intent(intent)
    except PermissionError as exc:
        need(str(exc)=="IAM_RESTORED_EVIDENCE_QUARANTINED","WRONG_DENIAL")
    else:
        raise AssertionError("IAM_EFFECT_ALLOWED")

# This child calls the actual product pre-DB startup policy. On rejected
# attestation it also exercises the actual backend.main import barrier.
# The correctly attested case deliberately NEVER imports backend.main.
CHILD = r"""
import os,sys
from backend.core.runtime_safety import assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
from backend.config import settings
assert settings.DATABASE_URL==os.environ["DATABASE_URL"]
assert settings.ENVIRONMENT=="e2e_install_rehearsal"
assert "backend.database" not in sys.modules
mode=sys.argv[1]
try:
    policy=assert_runtime_startup_allowed(settings)
except RuntimeError as exc:
    assert mode in ("stale","missing")
    assert str(exc)=="SECURITE : rehearsal refusé sans attestation explicite de DB isolée."
    try:
        import backend.main
    except RuntimeError as actual:
        assert str(actual)==str(exc)
        assert "backend.database" not in sys.modules
        assert "backend.main" not in sys.modules
        print("IAM_CHILD_PRE_DB_REFUSED")
    else:
        raise AssertionError("IAM_MAIN_IMPORT_ALLOWED")
else:
    assert mode=="reattested" and policy==REHEARSAL_MIGRATION_ONLY
    assert "backend.database" not in sys.modules and "backend.main" not in sys.modules
    print("IAM_CHILD_GENERIC_POLICY_ALLOWS_NOT_BOOTED")
"""

def probe(path,mode):
    from backend.core.runtime_safety import database_target_fingerprint
    env=os.environ.copy()
    source=env["DATABASE_URL"]
    target=f"sqlite:///{path}"
    need(source!=target and env.get("ENVIRONMENT")=="e2e_install_rehearsal","TARGET")
    need(not env.get("PATIENT_COMPANION_RELAY_URL") and not env.get("PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET"),"RELAY_CONFIG")
    env["DATABASE_URL"]=target
    env["DIGITALCROWN_ISOLATED_RUNTIME"]="true"
    if mode=="missing":
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=""
    elif mode=="reattested":
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(target)
    else:
        need(mode=="stale","MODE")
        env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]=database_target_fingerprint(source)
        need(env["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"]!=database_target_fingerprint(target),"FINGERPRINT")
    p=subprocess.run([sys.executable,"-B","-c",CHILD,mode],env=env,
                     capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120)
    expected="IAM_CHILD_GENERIC_POLICY_ALLOWS_NOT_BOOTED" if mode=="reattested" else "IAM_CHILD_PRE_DB_REFUSED"
    # Do not print stdout/stderr: they may contain runtime details.
    need(p.returncode==0 and p.stdout.splitlines().count(expected)==1,"CHILD_"+mode.upper())

def campaign(root,path,media,key,expected_rows):
    from backend.services import backup_pair_lab as pair
    from lab.lot05_j44full_families import FAMILIES
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","LAB")
    need(root==Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True),"ROOT")
    need(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1
         and path.name=="restored.db" and root in path.resolve().parents,"RESTORED_PATH")
    need(root in media.resolve().parents,"MEDIA_PATH")
    if os.name=="nt":
        from backend.services import windows_pair_acl_lab as acl
        acl.assert_private_tree(root)
    else:
        need(offline.guard()[0]==root,"POSIX_GUARD")
    offline._sidecars(path)
    before=pair.archive._sha256(path)
    files=pair._inventory(media)
    _,rows=offline.inventory(path,key,check_scope=False)
    need(rows==expected_rows,"RESTORED_ROWS")
    registered=[n for names in SURFACES.values() for n in names]
    need(len(registered)==len(set(registered))==23 and set(registered)==set(FAMILIES["D"])
         and set(registered)<=set(rows),"REGISTRY")
    mark("FAMILY_D_REGISTRY")
    populated={n for n in registered if rows[n]}
    need(populated=={"patient_companion_accesses","patient_companion_identities"},"POPULATED_SCOPE")
    with closing(offline._conn(path,key)) as c:
        need(c.execute("SELECT count(*) FROM patient_companion_identities WHERE revoked_at IS NULL").fetchone()==(1,)
             and c.execute("SELECT count(*) FROM patient_companion_accesses WHERE revoked_at IS NULL").fetchone()==(1,),"ACTIVE_FIXTURE")
    mark("ACTIVE_ROWS_PRESERVED")
    quarantine_intent("offline_inventory")
    for intent in ("boot","staff_mobile","station","pocket","remote","unknown"):
        deny(intent)
    mark("CANDIDATE_BOOT_DENIED")
    probe(path,"stale")
    mark("STALE_ATTESTATION_DENIED")
    probe(path,"missing")
    mark("MISSING_ATTESTATION_DENIED")
    probe(path,"reattested")
    mark("PRODUCT_REATTESTATION_GAP")
    deny("boot")
    mark("REATTESTED_CANDIDATE_DENIED")
    offline._sidecars(path)
    need(pair.archive._sha256(path)==before and pair._inventory(media)==files
         and offline.inventory(path,key,check_scope=False)[1]==expected_rows,"EVIDENCE_CHANGED")
    offline._sidecars(path)
    mark("EVIDENCE_UNCHANGED")
    print(TERMINAL,flush=True)
