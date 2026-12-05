"""D4-C HTTP reconciliation: disposable SQLCipher LAB, no issuance router."""
from hashlib import sha256
from uuid import uuid4

import fitz
import sqlalchemy as sa
from jose import jwt

from backend import database, models
from backend.security import SECRET_KEY, ALGORITHM
from backend.services import document_validation_v15 as v
from backend.services.document_preview_token import create_document_preview_token
from backend.scripts import ci_v15_lot04_j4_http as j4


def mark(name):
    print("J3HTTP_" + name + "_PASS", flush=True)


def proof(client, ids, patient, kind, content, create_draft=True):
    auth = j4.headers(ids["tok"], ids["raw"])
    if create_draft:
        j4.check(client.put(f"/api/documents/drafts-v15/{patient}/{kind}", headers=auth,
            json={"expected_revision": 0, "payload": {"data": j4.d4.editor(kind)}}), 200)
    relative = "cycle-previews-v1/preview-j3http/2026/12/" + str(uuid4()) + ".pdf"
    docs = j4.ROOT / "documents"
    path = docs / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    jti = jwt.decode(ids["tok"], SECRET_KEY, algorithms=[ALGORITHM])["jti"]
    with database.SessionLocal() as db:
        actor = db.get(models.User, ids["actor"])
        row, req, context = v.current(db, actor, patient, kind, actor.id, jti)
        result = v.register_preview(db, actor, patient, kind, actor.id,
            (row["id"], row["revision"], row["payload_sha256"], context),
            "static/documents/" + relative + "?preview_token=" +
            create_document_preview_token(actor.get_employer_id(), relative), docs, jti)
        assert result["preview_sha256"] == sha256(content).hexdigest()
        assert result["preview_size"] == len(content)
        assert v.pdf_bytes(docs, relative) == (result["preview_sha256"], len(content))
    return dict(proof_id=result["proof_id"], expected_revision=result["revision"],
                preview_sha256=result["preview_sha256"], confirm=True)


def persisted(proof_id):
    with database.SessionLocal() as db:
        t = v.table(db)
        return db.execute(sa.select(t.c.confirmed_at).where(t.c.id == proof_id)).scalar_one()


def confirm(client, ids, patient, kind, payload, auth=None):
    return client.post(f"/api/documents/validation-v15/{patient}/{kind}/confirm",
        headers=auth if auth is not None else j4.headers(ids["tok"], ids["raw"]), json=payload)


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    assert not any(str(getattr(r, "path", "")).startswith(j4.PREFIX) for r in j4.app.routes)
    ids = j4.seed()
    with fitz.open() as doc:
        doc.new_page().insert_text((40, 70), "SYNTHETIC LAB ONLY")
        plain = doc.tobytes()
        encrypted = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256,
            owner_pw="synthetic-fixture", user_pw="")
    good = []
    with j4.server() as client:
        for kind in ("libre", "certificat", "ordonnance", "devis", "honoraires"):
            payload = proof(client, ids, ids["patient"], kind, plain)
            before = j4.snapshot()
            result = j4.check(confirm(client, ids, ids["patient"], kind, payload), 200)
            assert result["issuance_authorized"] is False
            assert persisted(payload["proof_id"]) == result["confirmed_at"]
            j4.check(confirm(client, ids, ids["patient"], kind, payload), 409)
            assert persisted(payload["proof_id"]) == result["confirmed_at"]
            assert j4.snapshot() == before
            good.append((payload["proof_id"], result["confirmed_at"]))
            mark("CONFIRM_REPLAY_" + kind.upper())
        payload = proof(client, ids, ids["second"], "libre", encrypted)
        before = j4.snapshot()
        j4.check(confirm(client, ids, ids["second"], "libre", payload,
                         j4.headers(ids["fresh"], ids["raw"])), 409)
        assert persisted(payload["proof_id"]) is None
        mark("OTHER_SESSION")
        response = confirm(client, ids, ids["second"], "libre", payload)
        assert response.status_code == 409, response.status_code
        assert response.json()["detail"] == "Preuve de confirmation non qualifiée"
        assert persisted(payload["proof_id"]) is None
        assert j4.snapshot() == before
        mark("ENCRYPTED_GUARD_ROLLBACK")
        replacement = proof(client, ids, ids["second"], "libre", plain, False)
        result = j4.check(confirm(client, ids, ids["second"], "libre", replacement), 200)
        assert result["issuance_authorized"] is False
        assert persisted(replacement["proof_id"]) == result["confirmed_at"]
        assert persisted(payload["proof_id"]) is None
        mark("RECOVERY_WITH_VALID_PREVIEW")
    database.engine.dispose()
    for pid, timestamp in good:
        assert persisted(pid) == timestamp
    assert persisted(payload["proof_id"]) is None
    assert persisted(replacement["proof_id"]) == result["confirmed_at"]
    assert j4.snapshot()[:3] == (0, 0, 0)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("REOPEN_NO_ISSUANCE_INTEGRITY")


if __name__ == "__main__":
    main()
