"""DEC-E7: real API/SQLCipher receipt, rollback and restart qualification.
Uses existing isolated CI fixture and owner session; never exports credentials.
"""
import hashlib
import json
import os
import sys
import uuid
import urllib.request
import urllib.error
from pathlib import Path

from sqlalchemy import text
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from backend import database, models

assert os.environ["GITHUB_ACTIONS"] == "true"
assert os.environ["ENVIRONMENT"] == "e2e_install_rehearsal"
assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"] == "true"
root = Path(os.environ["DC_LAB_ROOT"])
assert os.environ["DATABASE_URL"] == "sqlite:///" + str(root / "fresh-rehearsal.db")
assert database.engine.dialect.driver == "pysqlcipher"
phase = sys.argv[1]
assert phase in {"before", "after"}
state_path = root / "cpv2-e7-receipt-session.json"
evidence = Path(os.environ["DC_EVIDENCE"])
rows = []
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(path, *, method="GET", headers=None, body=None, expected=200):
    h = dict(headers or {})
    data = None
    if body is not None:
        h["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    req = urllib.request.Request("http://127.0.0.1:8008" + path,
                                 data=data, headers=h, method=method)
    try:
        with opener.open(req, timeout=20) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    assert status == expected, f"HTTP {method} {path}: {status} != {expected}"
    if status >= 500:
        return None
    return json.loads(raw) if raw else None


def mark(label):
    rows.append({"label": label, "pass": True})
    (evidence / f"cpv2-02e-receipt-{phase}.json").write_text(json.dumps(rows))
    print("CPV2_E7_RECEIPT_CASE " + label, flush=True)


def state(tenant, aid):
    with database.SessionLocal() as db:
        a = db.query(models.Appointment).filter_by(id=aid, employer_id=tenant).one()
        count = db.query(models.AuditLog).filter_by(
            employer_id=tenant, action="MOBILE_APPOINTMENT_STATUS_COMMITTED",
            resource_type="Appointment", resource_id=str(aid)).count()
        return {"revision": a.clinical_revision, "status": a.status.name, "receipts": count}


def patch(auth, aid, action, revision, status, expected=200):
    return call(f"/api/mobile/appointments/{aid}/status", method="PATCH",
                headers={**auth, "X-Mobile-Action-Id": action},
                body={"status": status, "expected_revision": revision}, expected=expected)


def receipt_count(tenant, actor, device, action, aid, revision, status):
    key = hashlib.sha256(json.dumps(
        ["mobile-appointment-status-v1", tenant, actor, device, action],
        separators=(",", ":")).encode()).hexdigest()
    details = key + ":" + json.dumps([aid, revision, status], separators=(",", ":"))
    with database.SessionLocal() as db:
        return db.query(models.AuditLog).filter_by(
            employer_id=tenant, user_id=actor, action="MOBILE_APPOINTMENT_STATUS_COMMITTED",
            resource_type="Appointment", resource_id=str(aid), details=details).count()


if phase == "before":
    sessions_path = root / "photo-restart-sessions.json"
    assert sessions_path.stat().st_mode & 0o077 == 0
    owner = json.loads(sessions_path.read_text())["C"]
    with database.SessionLocal() as db:
        u = db.query(models.User).filter_by(email="ci-other@example.com").one()
        p = db.query(models.Patient).filter_by(employer_id=u.id, nom="CPV2-SYNTHETIC").one()
        a = db.query(models.Appointment).filter_by(employer_id=u.id, patient_id=p.id).one()
        tenant, aid = u.id, a.id
    initial = state(tenant, aid)
    assert initial["status"] == "PREVU"
    bridge = call("/api/mobile/bridge-pairing", method="POST", headers=owner,
                  body={"target_user_id": tenant, "destination": "agenda"})
    assert bridge["target_user_id"] == tenant
    pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
    claim = call("/api/mobile/claim-token", method="POST",
                 body={"token": bridge["token_code"], "client_public_key_hex": pub})
    assert claim["tenant_id"] == tenant == claim["user_id"]
    auth = {"Authorization": "Bearer " + claim["access_token"]}
    call("/api/mobile/capabilities", headers=auth)
    mark("restart witness uses fresh actual paired synthetic device")

    intent = str(uuid.uuid4())
    rev = initial["revision"]
    assert patch(auth, aid, intent, rev, "EN_ATTENTE") == {"id": aid, "status": "EN_ATTENTE"}
    committed = state(tenant, aid)
    assert committed == {"revision": rev + 1, "status": "EN_SALLE_ATTENTE",
                         "receipts": initial["receipts"] + 1}
    assert receipt_count(tenant, tenant, claim["device_id"], intent, aid, rev, "EN_ATTENTE") == 1
    mark("actual status and scoped receipt commit together")

    # Fault injection only in the fresh disposable encrypted rehearsal DB.
    # The real route executes the UPDATE first, then the receipt INSERT fails.
    with database.engine.begin() as conn:
        conn.execute(text("""
            CREATE TRIGGER dc_e7_test_abort_receipt BEFORE INSERT ON audit_logs
            WHEN NEW.action = 'MOBILE_APPOINTMENT_STATUS_COMMITTED'
            BEGIN SELECT RAISE(ABORT, 'DC_E7_TEST_RECEIPT_ABORT'); END
        """))
    fault_action = str(uuid.uuid4())
    try:
        patch(auth, aid, fault_action, committed["revision"], "EN_COURS", expected=500)
        assert state(tenant, aid) == committed
        assert receipt_count(tenant, tenant, claim["device_id"], fault_action,
                             aid, committed["revision"], "EN_COURS") == 0
        mark("receipt insert failure rolls back actual appointment revision and status")
    finally:
        with database.engine.begin() as conn:
            conn.execute(text("DROP TRIGGER IF EXISTS dc_e7_test_abort_receipt"))

    patch(auth, aid, fault_action, committed["revision"], "EN_COURS")
    retried = state(tenant, aid)
    assert retried == {"revision": committed["revision"] + 1, "status": "EN_FAUTEUIL",
                       "receipts": committed["receipts"] + 1}
    mark("same failed intent succeeds once after fault removal")
    patch(auth, aid, str(uuid.uuid4()), retried["revision"], "TERMINE")
    newer = state(tenant, aid)
    assert newer["revision"] == retried["revision"] + 1 and newer["status"] == "TERMINE"
    data = {"tenant": tenant, "aid": aid, "device": claim["device_id"],
            "auth": auth, "refresh": claim["refresh_token"],
            "intent": intent, "revision": rev, "newer": newer}
    # Runtime-only synthetic credential file, same isolation/permissions as the
    # existing photo restart fixture. Never within DC_EVIDENCE.
    fd = os.open(state_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    assert state_path.stat().st_mode & 0o077 == 0
    mark("newer committed status and private restart witness established")
else:
    assert state_path.stat().st_mode & 0o077 == 0
    data = json.loads(state_path.read_text())
    tenant, aid, auth = data["tenant"], data["aid"], data["auth"]
    newer = data["newer"]
    try:
        assert state(tenant, aid) == newer
        assert receipt_count(tenant, tenant, data["device"], data["intent"],
                             aid, data["revision"], "EN_ATTENTE") == 1
        mark("committed receipt and authoritative revision survive real backend restart")
        assert patch(auth, aid, data["intent"], data["revision"], "EN_ATTENTE") == {
            "id": aid, "status": "EN_ATTENTE"}
        assert state(tenant, aid) == newer
        mark("old receipt after restart returns original result without stale write")
        conflict = patch(auth, aid, data["intent"], newer["revision"], "PLANIFIE", expected=409)
        assert conflict["detail"] == "MOBILE_STATUS_INTENT_CONFLICT"
        assert state(tenant, aid) == newer
        mark("changed same-ID intent refused after restart")
        stale = patch(auth, aid, str(uuid.uuid4()), data["revision"], "EN_ATTENTE", expected=409)
        assert stale["detail"] == "MOBILE_STATUS_STALE_REVISION"
        assert state(tenant, aid) == newer
        mark("unseen stale intent refused after restart")
        patch(auth, aid, str(uuid.uuid4()), newer["revision"], "PLANIFIE")
        restored = state(tenant, aid)
        assert restored["status"] == "PREVU" and restored["revision"] == newer["revision"] + 1
        assert call("/api/mobile/revoke-device", method="POST", headers=auth)["revoked"] is True
        patch(auth, aid, data["intent"], data["revision"], "EN_ATTENTE", expected=401)
        call("/api/mobile/refresh-token", method="POST",
             body={"refresh_token": data["refresh"]}, expected=401)
        assert state(tenant, aid) == restored
        mark("revoked device cannot access even a committed receipt; fixture restored")
    finally:
        state_path.unlink(missing_ok=True)
