"""J5-A: authenticated, real loopback GET-only delivery, isolated SQLCipher."""
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

import sqlalchemy as sa

from backend import database, models
from backend.main import app
from backend.security import token_blacklist
from backend.services import document_issue_receipts_v15 as ledger
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts.j4_http_lab_router import make_router, PREFIX


def mark(name):
    print("J5A_" + name + "_PASS", flush=True)


def state():
    with database.SessionLocal() as db:
        rows = tuple(tuple(tuple(r) for r in db.execute(sa.select(t).order_by(t.c.id)))
                     for t in (ledger._table(db, ledger.TABLE_NAME),
                               ledger._table(db, ledger.KEY_TABLE_NAME),
                               ledger._table(db, "document_archives")))
    return rows, j4.snapshot()


def pdf_url(patient, kind, rid):
    return f"{PREFIX}/{patient}/{kind}/receipts/{rid}/pdf"


def denied(client, url, auth, code):
    r = client.get(url, headers=auth)
    assert r.status_code == code, (r.status_code, code)
    assert not r.content.startswith(b"%PDF-")


def verified(client, url, auth, content):
    r = client.get(url, headers=auth)
    assert r.status_code == 200, r.status_code
    assert r.content == content and sha256(r.content).digest() == sha256(content).digest()
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store, private"
    assert r.headers["pragma"] == "no-cache"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"] == 'attachment; filename="document.pdf"'
    assert int(r.headers["content-length"]) == len(content)


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    assert not any(str(getattr(r, "path", "")).startswith(PREFIX) for r in app.routes)
    mark("PRODUCT_ROUTE_ABSENT")
    app.include_router(make_router())
    ids = j4.seed()
    auth = j4.headers(ids["tok"], ids["raw"])
    kinds = ("libre", "certificat", "ordonnance", "devis", "honoraires")
    issued = {}
    with j4.server() as client:
        for kind in kinds:
            body, content = j4.make_proof(client, ids, ids["patient"], kind)
            result = j4.check(client.post(j4.issue_url(ids["patient"], kind),
                headers=j4.headers(ids["tok"], ids["raw"], str(uuid4())), json=body), 200)
            assert result["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
            url = pdf_url(ids["patient"], kind, result["receipt_id"])
            before = state()
            verified(client, url, auth, content)
            verified(client, url, auth, content)
            assert state() == before
            issued[kind] = (url, content, result["receipt_id"])
            mark("EXACT_" + kind.upper())
        url, content, rid = issued["libre"]
        before = state()
        denied(client, url, j4.headers(None, ids["raw"]), 401)
        denied(client, url, j4.headers(ids["expired"], ids["raw"]), 401)
        denied(client, url, j4.headers(ids["refresh"], ids["raw"]), 401)
        mark("AUTH_INVALID")
        denied(client, url, j4.headers(ids["denied_tok"], ids["raw"]), 403)
        denied(client, url, j4.headers(ids["tok"], ids["alt"]), 404)
        denied(client, url, j4.headers(ids["tok"], ids["locked"]), 423)
        denied(client, url, j4.headers(ids["tok"], None), 423)
        denied(client, url, j4.headers(ids["other_tok"], ids["foreign_raw"]), 404)
        denied(client, pdf_url(ids["second"], "libre", rid), auth, 404)
        denied(client, pdf_url(ids["patient"], "certificat", rid), auth, 404)
        denied(client, pdf_url(ids["patient"], "libre", str(uuid4())), auth, 404)
        mark("SCOPE_AND_RBAC")
        assert client.post(url, headers=auth).status_code == 405
        assert state() == before
        mark("GET_ONLY_NO_EFFECT")
        with database.SessionLocal() as db:
            actor = db.get(models.User, ids["actor"])
            original = dict(actor.permissions)
            actor.permissions = dict(original, clinical=False)
            db.commit()
        denied(client, url, auth, 403)
        with database.SessionLocal() as db:
            db.get(models.User, ids["actor"]).permissions = original
            db.commit()
        verified(client, url, auth, content)
        mark("CURRENT_PERMISSION")
        body, _ = j4.make_proof(client, ids, ids["second"])
        with database.SessionLocal() as db:
            actor = db.get(models.User, ids["actor"])
            reserve = ledger.reserve_document_intent(db, actor, ids["station"],
                ids["second"], "libre", body["proof_id"], 1, body["intent_id"], str(uuid4()))
            pending = reserve["receipt_id"]
        pending_url = pdf_url(ids["second"], "libre", pending)
        before = state()
        denied(client, pending_url, auth, 409)
        assert state() == before
        mark("PROCESSING_REFUSED")
        with database.SessionLocal() as db:
            ledger.mark_review_required(db, db.get(models.User, ids["actor"]), pending, "OPERATOR_HOLD")
        before = state()
        denied(client, pending_url, auth, 409)
        assert state() == before
        mark("REVIEW_REFUSED")
    database.engine.dispose()
    with j4.server() as client:
        for url, content, _ in issued.values():
            verified(client, url, auth, content)
        mark("RECONNECT")
        url, content, rid = issued["libre"]
        path = next((j4.ROOT / "archives" / str(ids["patient"])).rglob("j4b-" + rid + ".pdf"))
        path.write_bytes(b"SYNTHETIC TAMPER")
        before = state()
        denied(client, url, auth, 409)
        assert state() == before
        mark("PRIMARY_TAMPER_REFUSED")
        url, content, rid = issued["devis"]
        legacy = next((j4.ROOT / "documents").rglob("j4b-" + rid + ".pdf"))
        legacy.write_bytes(b"SYNTHETIC LEGACY TAMPER")
        before = state()
        denied(client, url, auth, 409)
        assert state() == before
        mark("HISTORICAL_TAMPER_REFUSED")
        url, content, rid = issued["certificat"]
        with database.SessionLocal() as db:
            token_blacklist.revoke(ids["tok"], db)
        denied(client, url, auth, 401)
        mark("REVOKED_TOKEN")
        with database.SessionLocal() as db:
            db.get(models.WorkstationMode, ids["station"]).revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        denied(client, url, j4.headers(ids["fresh"], ids["raw"]), 423)
        mark("REVOKED_STATION")
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("SQLCIPHER_INTEGRITY")


if __name__ == "__main__":
    main()
