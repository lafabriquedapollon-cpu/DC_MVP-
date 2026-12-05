"""J5-B2: real Station QR claim and personal Companion document routes, isolated LAB."""
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import fitz
from backend import database, models
from backend.models_patient_companion import PatientCompanionIdentity, PatientCompanionAccess
from backend.routers.patient_companion_common import LOCAL_BRIDGE_PROVIDER, create_patient_device_token
from backend.services.station_care_sheet import record_trusted_finalization, WITHDRAW_ACTION
from backend.services.insurance_submission import INSURANCE_ARCHIVE_KIND
from backend.services.station_presence_receipt import STAFF_PRESENCE_ACTION, presence_proof_details
from backend.scripts import ci_v15_lot04_j4_http as j4

STATION = "/api/workstation/patient-session"
PHONE = "/api/patient-companion/station-session"


def mark(name):
    print("J5B2_" + name + "_PASS", flush=True)


def check_security_headers(response):
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-xss-protection"] == "1; mode=block"
    assert response.headers["permissions-policy"] == "camera=(self), microphone=(), geolocation=()"


def check_pdf(response):
    assert response.status_code == 200, response.status_code
    assert response.headers["cache-control"] == "no-store, private"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    check_security_headers(response)
    assert response.headers["content-type"] == "application/pdf"
    with fitz.open(stream=response.content, filetype="pdf") as document:
        assert document.page_count >= 1
        assert not document.needs_pass
    return response.content


def deny(response, status):
    assert response.status_code == status, (response.status_code, status)
    assert not response.content.startswith(b"%PDF")


def seed(ids):
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        owner = actor.get_employer_id()
        def phone(patient):
            identity = PatientCompanionIdentity(provider=LOCAL_BRIDGE_PROVIDER, subject=str(uuid4()))
            db.add(identity)
            db.flush()
            access = PatientCompanionAccess(identity_id=identity.id,
                employer_id=db.get(models.Patient, patient).employer_id, patient_id=patient)
            db.add(access)
            db.flush()
            return access.public_id, {"Authorization":"Bearer "+create_patient_device_token(identity,access)}
        personal, auth = phone(ids["patient"])
        second, second_auth = phone(ids["second"])
        foreign, foreign_auth = phone(ids["foreign"])
        with fitz.open() as pdf:
            pdf.new_page().insert_text((50, 70), "SYNTHETIC CARE SHEET LAB ONLY")
            content = pdf.tobytes()
        def archive(kind, finalized):
            name = str(uuid4())+".pdf"
            path = j4.ROOT/"archives"/str(ids["patient"])/kind.value/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            digest = sha256(content).hexdigest()
            data = {"kind":INSURANCE_ARCHIVE_KIND, "draft":{"status":"VALIDATED"},
                    "validated_at":"2026-12-03T00:00:00", "validated_by_practitioner_id":actor.id,
                    "render_evidence":{"renderer":"PDF_OVERLAY_V1","rendered_pdf_sha256":digest}} if finalized else {}
            doc = models.DocumentArchive(patient_id=ids["patient"],uploaded_by_id=actor.id,
                document_type=kind,filename=name,original_filename=name,document_group_id=str(uuid4()),
                version_number=1,is_latest_version=True,file_hash=digest,file_size=len(content),
                file_path="static/"+path.relative_to(j4.ROOT).as_posix(),clinical_data=data,
                is_accounted=False,is_collected=False,status=models.DocumentStatus.ACTIF)
            db.add(doc)
            db.flush()
            return doc,path
        care,path = archive(models.DocumentType.AUTRE,True)
        unsigned,_ = archive(models.DocumentType.AUTRE,False)
        libre,_ = archive(models.DocumentType.DOCUMENT_LIBRE,False)
        # Synthetic attendance facts: real production renderer and verifier, no actual appointment.
        start = datetime.now().replace(microsecond=0)
        appointment = models.Appointment(patient_id=ids["patient"], employer_id=owner,
            datetime_start=start,status=models.AppointmentStatus.EN_SALLE_ATTENTE)
        unproven = models.Appointment(patient_id=ids["patient"], employer_id=owner,
            datetime_start=start+timedelta(seconds=1),status=models.AppointmentStatus.EN_SALLE_ATTENTE)
        db.add_all([appointment,unproven])
        db.flush()
        db.add(models.AuditLog(employer_id=owner,user_id=actor.id,action=STAFF_PRESENCE_ACTION,
            resource_type="Appointment",resource_id=str(appointment.id),details=presence_proof_details(start)))
        values=dict(access=personal,auth=auth,second=second,second_auth=second_auth,
            foreign=foreign,foreign_auth=foreign_auth,care=care.id,unsigned=unsigned.id,
            libre=libre.id,appointment=appointment.id,unproven=unproven.id,path=path,content=content)
        db.commit()
        record_trusted_finalization(db,care,employer_id=owner,practitioner_id=actor.id,
            expected_patient_id=ids["patient"])
        return values


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    ids=j4.seed()
    f=seed(ids)
    station=j4.headers(ids["tok"],ids["locked"])
    staff=j4.headers(ids["tok"],ids["raw"])
    with j4.server() as client:
        ordinary = client.get("/health")
        assert ordinary.status_code == 200, ordinary.status_code
        assert ordinary.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        check_security_headers(ordinary)
        mark("MIDDLEWARE_DEFAULT_SECURITY_HEADERS")
        def claim():
            result=client.post(STATION,headers=station)
            created=j4.check(result,201)
            assert result.headers["cache-control"]=="no-store"
            assert created["qrDataUrl"].startswith("data:image/png;base64,")
            token=parse_qs(urlsplit(created["handoffUrl"]).query)["stationSession"][0]
            body={"token":token,"accessId":f["access"]}
            wrong=dict(body,accessId=f["foreign"])
            deny(client.post(STATION+"/claim",headers=f["foreign_auth"],json=wrong),404)
            assert j4.check(client.post(STATION+"/claim",headers=f["auth"],json=body),200)["sessionId"]==created["sessionId"]
            deny(client.post(STATION+"/claim",headers=f["auth"],json=body),409)
            return created["sessionId"]
        sid=claim()
        mark("QR_CLAIM_ONCE_TENANT")
        def phone(sid, suffix="", auth=f["auth"], access=f["access"]):
            return client.get(PHONE+"/"+sid+"/documents"+suffix,headers=auth,params={"accessId":access})
        def inventory(sid):
            response=phone(sid)
            assert response.headers["cache-control"]=="no-store"
            return {(x["kind"],x["documentId"]) for x in j4.check(response,200)["documents"]}
        assert inventory(sid)=={("presence_receipt",f["appointment"])}
        care_route="/care-sheet/"+str(f["care"])
        presence_route="/presence-receipt/"+str(f["appointment"])
        deny(phone(sid,care_route),409)
        deny(phone(sid,"/presence-receipt/"+str(f["unproven"])),409)
        mark("FINALIZATION_WITHDRAWAL_PRESENCE_REQUIRED")
        route="/api/workstation/documents/care-sheet/"+str(f["care"])+"/authorize-withdrawal"
        assert j4.check(client.post(route,headers=staff),200)["status"]=="AUTHORIZED"
        expected={("care_sheet",f["care"]),("presence_receipt",f["appointment"])}
        assert inventory(sid)==expected
        response=client.get(STATION+"/"+sid+"/documents",headers=station)
        assert response.headers["cache-control"]=="no-store"
        assert {(x["kind"],x["documentId"]) for x in j4.check(response,200)["documents"]}==expected
        for suffix in (care_route,presence_route):
            deny(client.get(STATION+"/"+sid+"/documents"+suffix,headers=station),423)
        mark("WHITELIST_STATION_423")
        assert check_pdf(phone(sid,care_route))==f["content"]
        mark("CARE_SHEET_EXACT_BYTES")
        response=phone(sid,presence_route)
        content=check_pdf(response)
        code=response.headers["x-digital-crown-verification"]
        assert len(code)==24 and all(c in "0123456789ABCDEF" for c in code)
        again=phone(sid,presence_route)
        assert check_pdf(again)==content and again.headers["x-digital-crown-verification"]==code
        mark("PRESENCE_PROOF_STABLE")
        deny(phone(sid,care_route,auth={},access=f["access"]),401)
        deny(phone(sid,care_route,auth={"Authorization":"Bearer "+ids["tok"]}),401)
        deny(phone(sid,care_route,auth=f["second_auth"],access=f["second"]),404)
        deny(phone(sid,care_route,auth=f["foreign_auth"],access=f["foreign"]),404)
        deny(phone(sid,care_route,auth=f["auth"],access=f["second"]),404)
        deny(phone(sid,"/care-sheet/"+str(f["libre"])),409)
        deny(phone(sid,"/care-sheet/"+str(f["unsigned"])),409)
        mark("AUDIENCE_PATIENT_TENANT_KIND_DENIED")
        with database.SessionLocal() as db:
            n=db.query(models.AuditLog).filter_by(action=WITHDRAW_ACTION,resource_id=str(f["care"])).count()
        f["path"].write_bytes(b"SYNTHETIC TAMPER")
        deny(phone(sid,care_route),409)
        assert f["path"].read_bytes()==b"SYNTHETIC TAMPER"
        with database.SessionLocal() as db:
            assert db.query(models.AuditLog).filter_by(action=WITHDRAW_ACTION,resource_id=str(f["care"])).count()==n
        mark("TAMPER_NO_WITHDRAWAL")
        purge=PHONE+"/"+sid+"/purge"
        deny(client.post(purge,headers=f["second_auth"],params={"accessId":f["second"]}),404)
        assert client.post(purge,headers=f["auth"],params={"accessId":f["access"]}).status_code==204
        deny(phone(sid,presence_route),404)
        with database.SessionLocal() as db:
            row=db.get(models.WorkstationPatientSession,sid)
            assert row.patient_id is None and row.patient_access_id is None and row.purged_at is not None
        mark("PURGE_CLEARS_BINDING")
        sid=claim()
        with database.SessionLocal() as db:
            row=db.get(models.WorkstationPatientSession,sid)
            row.expires_at=datetime.utcnow()-timedelta(seconds=1)
            db.commit()
        deny(phone(sid,presence_route),404)
        with database.SessionLocal() as db:
            row=db.get(models.WorkstationPatientSession,sid)
            assert row.patient_id is None and row.patient_access_id is None and row.purged_at is not None
        mark("TTL_CLEARS_BINDING")
        sid=claim()
        with database.SessionLocal() as db:
            row=db.query(models.WorkstationMode).filter_by(default_experience="station",employer_id=db.get(models.User,ids["actor"]).get_employer_id()).one()
            row.revoked_at=datetime.utcnow()
            db.commit()
        deny(phone(sid,presence_route),404)
        mark("REVOKED_STATION_DENIED")
    database.engine.dispose()
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    assert j4.snapshot()[:3]==(0,0,3)
    mark("SQLCIPHER_NO_NEW_ARCHIVE")


if __name__=="__main__":
    main()
