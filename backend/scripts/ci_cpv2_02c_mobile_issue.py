"""Real HTTP qualification of candidate mobile LOT04 validation; no UI or issuance claim."""
from hashlib import sha256
from uuid import uuid4
import base64
import sqlalchemy as sa
from backend import database, models
from backend.routers.mobile_documents_v15 import make_router, PREFIX
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts import ci_v15_lot04_j5b_pocket as j5
from backend.scripts.j4_http_lab_router import make_router as desktop_router
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_draft_store_v15 as drafts
from backend.services import document_validation_v15 as validation

def mark(name):
    print("CPV2_02C_" + name + "_PASS", flush=True)

def state():
    with database.SessionLocal() as db:
        return tuple(db.execute(sa.select(sa.func.count()).select_from(ledger._table(db, name))).scalar_one()
            for name in (drafts.TABLE_NAME, validation.TABLE_NAME, ledger.TABLE_NAME, ledger.KEY_TABLE_NAME)) + (
            db.query(models.DocumentArchive).count(),)

def response(r, code):
    if r.status_code != code:
        # Only explicit server rejection categories; never dump a request or PDF.
        detail = r.json().get("detail") if r.headers.get("content-type","").startswith("application/json") else None
        allowed = {"Current D4 evidence rejected","Current D4 evidence missing or stale",
            "Receipt changed","PDF binding mismatch","Conflit d'intention documentaire",
            "Version documentaire deja reservee","Conflit de reservation documentaire",
            "Preuve D4 non confirmee, expiree ou incompatible","Version du brouillon incompatible avec la preuve D4"}
        print("CPV2_02C_UNEXPECTED_STATUS",r.request.method,r.status_code,code,
              detail if isinstance(detail,str) and detail in allowed else "OTHER_REJECTION",flush=True)
    assert r.status_code == code, (r.request.method, r.status_code, code)
    if code == 200:
        assert "no-store" in r.headers.get("cache-control", "")
        return r.json()

def main():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from backend.scripts import cpv2_02c_receipt_schema
    for name in ("neo000000034_document_drafts_v15", "neo000000035_document_validation_v15"):
        j4.fixture._apply_migration(name)
    with database.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            cpv2_02c_receipt_schema.upgrade()
    j4.d4.prepare_fonts()
    assert not any(str(getattr(r, "path", "")).startswith(PREFIX) for r in j4.app.routes)
    mark("PRODUCT_ROUTE_ABSENT")
    j4.app.include_router(make_router())
    j4.app.include_router(desktop_router())
    ids = j4.seed()
    with j4.server() as client:
        phone = j5.pair(client, ids["actor"])
        other_phone = j5.pair(client, ids["actor"])
        denied = j5.pair(client, ids["denied"])
        auth = j5.bearer(phone["access_token"])
        other = j5.bearer(other_phone["access_token"])
        restricted = j5.bearer(denied["access_token"])
        desktop = j4.headers(ids["tok"], ids["raw"])
        mark("PAIRED_DEVICES")
        def path(kind="libre", patient=None):
            return f"{PREFIX}/{patient or ids['patient']}/{kind}"
        initial = state()
        cases = {}
        for kind in ("libre", "certificat", "ordonnance", "devis", "honoraires"):
            p = path(kind)
            body = {"expected_revision": 0, "payload": {"data": j4.d4.editor(kind)}}
            result = response(client.put(p+"/draft", headers=auth, json=body), 200)["draft"]
            assert result["revision"] == 1
            assert response(client.get(p+"/draft", headers=auth), 200)["draft"] == result
            response(client.put(p+"/draft", headers=auth, json=body), 409)
            mark("DRAFT_" + kind.upper())
            if kind == "certificat":
                # Keep the real clinical signer policy. The existing J4 seed
                # intentionally omits the name because it used fixture PDFs.
                before_signer = state()
                with database.SessionLocal() as db:
                    actor = db.get(models.User, ids["actor"])
                    assert not (actor.nom_complet or "").strip()
                response(client.post(p+"/preview", headers=auth, json={"expected_revision": 1}), 422)
                assert state() == before_signer
                with database.SessionLocal() as db:
                    db.get(models.User, ids["actor"]).nom_complet = "SYNTHETIC MOBILE PRACTITIONER"
                    db.commit()
                mark("MISSING_SIGNER_REFUSED")
            proof = response(client.post(p+"/preview", headers=auth, json={"expected_revision": 1}), 200)
            assert proof["issuance_authorized"] is False and "pdf_url" not in proof
            assert proof["revision"] == 1 and proof["preview_size"] > 100
            review_url = p+"/review/"+proof["proof_id"]
            review = response(client.get(review_url, headers=auth), 200)
            assert review["preview_sha256"] == proof["preview_sha256"] and review["pages"]
            for page in review["pages"]:
                png = base64.b64decode(page["png"], validate=True)
                assert png.startswith(b"\x89PNG\r\n\x1a\n") and sha256(png).hexdigest() == page["sha256"]
            if kind == "certificat":
                text = " ".join(" ".join(page["text"].split()) for page in review["pages"]).upper()
                assert "SYNTHETIC MOBILE PRACTITIONER" in text
            mark("ACTUAL_PDF_" + kind.upper())
            payload = dict(proof_id=proof["proof_id"], expected_revision=1,
                           preview_sha256=proof["preview_sha256"], confirm=True)
            response(client.get(review_url, headers=other), 409)
            response(client.post(p+"/confirm", headers=other, json=payload), 409)
            response(client.post(p+"/confirm", headers=auth, json={**payload, "confirm": False}), 422)
            response(client.post(p+"/confirm", headers=auth, json={**payload, "preview_sha256": "0"*64}), 409)
            confirmed = response(client.post(p+"/confirm", headers=auth, json=payload), 200)
            assert confirmed["issuance_authorized"] is False
            response(client.post(p+"/confirm", headers=auth, json=payload), 409)
            mark("CONFIRM_BOUND_" + kind.upper())
            cases[kind] = proof
        assert state() == (initial[0]+5, initial[1]+5, *initial[2:])
        mark("NO_ISSUANCE_OR_ARCHIVE")
        p = path()
        before = state()
        response(client.get(p+"/draft"), 401)
        response(client.get(p+"/draft", headers=desktop), 401)
        response(client.get(p+"/draft", headers=j5.bearer(phone["refresh_token"])), 401)
        response(client.get(p+"/draft", headers={**auth, "Cookie":desktop["Cookie"]}), 401)
        response(client.get(p+"/draft", headers={**auth, "Origin":"https://invalid.example"}), 403)
        response(client.get(path(patient=ids["foreign"])+"/draft", headers=auth), 404)
        response(client.put(p+"/draft", headers=restricted,
            json={"expected_revision":0,"payload":{"data":j4.d4.editor("libre")}}), 403)
        response(client.post(p+"/issue", headers=auth, json={}), 422)
        assert state() == before
        mark("BOUNDARY_AND_NEGATIVES")
        # The certificate fixture changed the actor's signer identity after the
        # initial Libre proof. D4 must refuse that old context even on its own
        # device, before reservation. Obtain a new real preview and confirmation.
        p = path("libre")
        stale = cases["libre"]
        prior = state()
        old_issue = dict(proof_id=stale["proof_id"], revision=1, intent_id=str(uuid4()), confirm=True)
        response(client.post(p+"/issue",headers={**auth,"Idempotency-Key":str(uuid4())},json=old_issue),409)
        assert state() == prior
        fresh = response(client.post(p+"/preview",headers=auth,json={"expected_revision":1}),200)
        assert fresh["proof_id"] != stale["proof_id"]
        reviewed = response(client.get(p+"/review/"+fresh["proof_id"],headers=auth),200)
        assert reviewed["preview_sha256"] == fresh["preview_sha256"] and reviewed["pages"]
        response(client.post(p+"/confirm",headers=auth,json=dict(proof_id=fresh["proof_id"],
            expected_revision=1,preview_sha256=fresh["preview_sha256"],confirm=True)),200)
        assert state() == (prior[0],prior[1]+1,*prior[2:])
        cases["libre"] = fresh
        mark("STALE_SIGNER_CONTEXT_REFUSED_AND_REVIEWED")
        for kind, proof in cases.items():
            p = path(kind)
            key = str(uuid4())
            issue = dict(proof_id=proof["proof_id"], revision=1, intent_id=str(uuid4()), confirm=True)
            h = {**auth, "Idempotency-Key":key}
            before_issue = state()
            response(client.post(p+"/issue",headers={**other,"Idempotency-Key":key},json=issue),409)
            assert state() == before_issue
            result = response(client.post(p+"/issue",headers=h,json=issue),200)
            assert result["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
            rid = result["receipt_id"]
            assert state() == (*before_issue[:2],before_issue[2]+1,before_issue[3]+1,before_issue[4]+1)
            completed = state()
            assert response(client.post(p+"/issue",headers=h,json=issue),200) == result
            response(client.post(p+"/issue",headers={**auth,"Idempotency-Key":str(uuid4())},
                json={**issue,"intent_id":str(uuid4())}),409)
            assert state() == completed
            refs = response(client.get(p+"/receipts",headers=auth),200)["receipts"]
            assert any(row["receipt_id"] == rid for row in refs)
            url = p+"/receipts/"+rid+"/pdf"
            pdf = client.get(url,headers=auth)
            assert pdf.status_code == 200 and sha256(pdf.content).hexdigest() == proof["preview_sha256"]
            response(client.get(url,headers=other),404)
            with database.SessionLocal() as db:
                tab = ledger._table(db,ledger.TABLE_NAME)
                row = db.execute(sa.select(tab).where(tab.c.id==rid)).mappings().one()
                assert row["workstation_id"] is None and row["mobile_device_id"] == phone["device_id"]
            mark("ISSUE_REPLAY_EXACT_" + kind.upper())
        p = path()
        # Reuse LOT04's existing desktop issuance fixture only on another
        # synthetic patient; verify the mobile adapter delivers exact bytes.
        body, content = j4.make_proof(client, ids, ids["second"], "libre")
        issued = j4.check(client.post(j4.issue_url(ids["second"], "libre"),
            headers=j4.headers(ids["tok"],ids["raw"],str(uuid4())),json=body),200)
        assert issued["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
        rid = issued["receipt_id"]
        p2 = path(patient=ids["second"])
        refs = response(client.get(p2+"/receipts",headers=auth),200)["receipts"]
        assert any(row["receipt_id"] == rid for row in refs)
        url = p2+"/receipts/"+rid+"/pdf"
        prior = state()
        pdf = client.get(url, headers=auth)
        assert pdf.status_code == 200 and pdf.content == content
        assert "no-store" in pdf.headers["cache-control"]
        response(client.get(p+"/receipts/"+rid+"/pdf", headers=auth),404)
        response(client.get(url, headers=restricted),403)
        assert state() == prior
        mark("EXISTING_DESKTOP_RECEIPT_EXACT")
        j4.check(client.post("/api/mobile/revoke-device",headers=auth),200)
        response(client.get(p+"/draft",headers=auth),401)
        response(client.get(url,headers=auth),401)
        assert client.get(url,headers=other).content == content
        mark("INDIVIDUAL_REVOCATION")
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("SQLCIPHER_INTEGRITY")

if __name__ == "__main__":
    main()
