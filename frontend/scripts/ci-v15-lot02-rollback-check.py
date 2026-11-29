"""Real HTTP rollback on second storage write; isolated synthetic CI only."""
import hashlib
import io
import json
import os
import urllib.request
import urllib.error
from pathlib import Path

from PIL import Image
from backend import database, models
from backend.models_media_core import ClinicalAsset
from backend.services.clinical_photo_normalization import normalize_clinical_photo
from backend.services.clinical_asset_ingestion import validate_clinical_import_payload
from backend.services.clinical_asset_storage import _storage_key, _decrypt_payload

assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
lab = Path(os.environ["DC_LAB_ROOT"]).resolve()
runner = Path(os.environ["RUNNER_TEMP"]).resolve()
root = Path(os.environ["MEDIA_ROOT"]).resolve()
assert lab.is_relative_to(runner) and root == lab / "rehearsal-media"
assert os.environ["DATABASE_URL"] == f"sqlite:///{lab}/fresh-rehearsal.db"
assert database.engine.dialect.driver == "pysqlcipher"
session_path = lab / "photo-restart-sessions.json"
assert session_path.stat().st_mode & 0o077 == 0
sessions = json.loads(session_path.read_text())
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
rows = []

def check(label, ok, **extra):
    row = {"label": label, "pass": bool(ok), **extra}
    rows.append(row)
    print("LOT02_ROLLBACK_CASE " + json.dumps(row), flush=True)
    assert ok, label

def request(pid, owner, method="GET", body=None, content_type=None):
    headers = dict(sessions[owner])
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"http://127.0.0.1:8008/api/patients/{pid}/photo",
                                 data=body, headers=headers, method=method)
    try:
        with opener.open(req, timeout=20) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()

def snapshot():
    with database.SessionLocal() as db:
        patients = db.query(models.Patient).filter(models.Patient.nom == "CI-SYNTHETIC").all()
        assert {p.prenom for p in patients} == {"Fixturea", "Fixtureb", "Fixturec"}
        bindings = sorted((p.id, p.employer_id, p.photo_url) for p in patients)
        assets = db.query(ClinicalAsset).order_by(ClinicalAsset.id).all()
        metadata = [(a.id, a.patient_id, a.employer_id, a.source_ref, a.parent_asset_id,
                     a.storage_key, a.storage_format, a.sha256, a.byte_size) for a in assets]
        audit = db.query(models.AuditLog).filter(
            models.AuditLog.action == "PATIENT_PROFILE_PHOTO_REPLACED").count()
        return bindings, metadata, audit

try:
    with database.SessionLocal() as db:
        patients = {p.prenom: (p.id, p.employer_id) for p in db.query(models.Patient).filter(models.Patient.nom == "CI-SYNTHETIC")}
    assert set(patients) == {"Fixturea", "Fixtureb", "Fixturec"}
    initial = snapshot()
    b_status, b_bytes = request(patients["Fixtureb"][0], "A")
    c_status, c_bytes = request(patients["Fixturec"][0], "C")
    check("rollback baseline retained B/C exact JPEG and A absent",
          b_status == c_status == 200 and b_bytes.startswith(b"\xff\xd8") and c_bytes.startswith(b"\xff\xd8")
          and request(patients["Fixturea"][0], "A")[0] == 404)
    for name, rgb, size in [("Fixtureb", (73, 127, 191), (137, 113)),
                             ("Fixturea", (173, 89, 47), (149, 119))]:
        pid, tenant = patients[name]
        stream = io.BytesIO()
        Image.new("RGB", size, rgb).save(stream, format="PNG")
        raw = stream.getvalue()
        normalized = normalize_clinical_photo(raw)
        thumb = validate_clinical_import_payload(normalized, claimed_mime_type="image/jpeg",
                                                  original_filename="patient-profile.jpg").thumbnail_jpeg
        assert thumb and normalized != thumb
        digest = hashlib.sha256(normalized).hexdigest()
        original = root / _storage_key(tenant, digest)
        blocked = root / _storage_key(tenant, hashlib.sha256(thumb).hexdigest())
        assert original.is_relative_to(root) and blocked.is_relative_to(root)
        assert original != blocked and not original.exists() and not blocked.exists()
        # Directory at the thumbnail's expected blob path makes the real storage read fail,
        # after the first original has been encrypted, verified and flushed.
        blocked.mkdir(parents=True, exist_ok=False)
        try:
            boundary = "DC-SYNTH-ROLLBACK-BOUNDARY"
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"synthetic.png\"\r\n"
                    "Content-Type: image/png\r\n\r\n").encode() + raw + f"\r\n--{boundary}--\r\n".encode()
            status, _ = request(pid, "A", "POST", body, f"multipart/form-data; boundary={boundary}")
            check(name + " storage failure returns 503", status == 503, status=status)
            check(name + " first physical write encrypted and authenticated",
                  original.is_file() and original.read_bytes().startswith(b"DCM1")
                  and original.read_bytes() != normalized
                  and _decrypt_payload(original.read_bytes(), tenant, digest) == normalized)
            after = snapshot()
            check(name + " rollback preserves all bindings, assets and success audit", after == initial)
            check(name + " orphan encrypted and unreferenced",
                  all(a[5] != original.relative_to(root).as_posix() for a in after[1]))
            check(name + " B previous bytes survive and A remains absent",
                  request(patients["Fixtureb"][0], "A") == (200, b_bytes)
                  and request(patients["Fixturea"][0], "A")[0] == 404)
            check(name + " C exact bytes and cabinet denial preserved",
                  request(patients["Fixturec"][0], "C") == (200, c_bytes)
                  and request(patients["Fixturec"][0], "A")[0] == 403)
        finally:
            blocked.rmdir()
        # Leave the documented encrypted orphan to normal isolated LAB teardown.
    check("no persistent database delta after both storage failures", snapshot() == initial)
finally:
    Path(os.environ["DC_EVIDENCE"], "lot02-rollback-results.json").write_text(json.dumps(rows))
