"""J5-B1 real ECDH claim, paired mobile HTTP delivery, isolated SQLCipher."""
from datetime import datetime, timedelta
from uuid import uuid4
import secrets

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from backend import database, models
from backend.core.key_material import mobile_pairing_key_hex
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts import ci_v15_lot04_j5a_delivery as j5a
from backend.scripts.j4_http_lab_router import make_router as desktop_router
from backend.scripts.j5b_pocket_lab_router import make_router, PREFIX


def mark(name):
    print("J5B_" + name + "_PASS", flush=True)


def pair(client, actor_id):
    # Synthetic one-shot pairing record; real production claim and ECDH.
    with database.SessionLocal() as db:
        actor = db.get(models.User, actor_id)
        secret = secrets.token_urlsafe(32)
        db.add(models.ZKAPairingToken(token=secret, employer_id=actor.get_employer_id(),
            user_id=actor.id, public_id=str(uuid4()), master_key=mobile_pairing_key_hex(),
            role=actor.role.value, expires_at=datetime.utcnow()+timedelta(minutes=5)))
        db.commit()
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint).hex()
    payload = j4.check(client.post("/api/mobile/claim-token", json={
        "token": secret, "client_public_key_hex": public}), 200)
    assert payload["device_id"] and payload["server_public_key_hex"]
    assert payload["encrypted_master_key_hex"]
    return payload


def bearer(token):
    return {"Authorization": "Bearer " + token}


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    assert not any(str(getattr(r,"path","")).startswith(PREFIX) for r in j4.app.routes)
    mark("PRODUCT_ROUTE_ABSENT")
    j4.app.include_router(desktop_router())
    j4.app.include_router(make_router())
    ids = j4.seed()
    desktop = j4.headers(ids["tok"], ids["raw"])
    with j4.server() as client:
        phone = pair(client, ids["actor"])
        second_phone = pair(client, ids["actor"])
        other_actor = pair(client, ids["denied"])
        with database.SessionLocal() as db:
            other = db.query(models.User).filter_by(email="http-other@example.test").one()
            other_id = other.id
        other_cabinet = pair(client, other_id)
        mark("REAL_PAIRED_CLAIM")
        auth = bearer(phone["access_token"])
        issued = {}
        for kind in ("libre","certificat","ordonnance","devis","honoraires"):
            body, content = j4.make_proof(client, ids, ids["patient"], kind)
            result = j4.check(client.post(j4.issue_url(ids["patient"], kind),
                headers=j4.headers(ids["tok"],ids["raw"],str(uuid4())),json=body),200)
            assert result["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
            rid = result["receipt_id"]
            url = f"{PREFIX}/{ids['patient']}/{kind}/receipts/{rid}/pdf"
            before = j5a.state()
            j5a.verified(client, url, auth, content)
            j5a.verified(client, url, bearer(second_phone["access_token"]), content)
            assert j5a.state() == before
            issued[kind] = (url, rid, content)
            mark("EXACT_" + kind.upper())
        url, rid, content = issued["libre"]
        before = j5a.state()
        j5a.denied(client,url,{},401)
        j5a.denied(client,url,bearer(ids["tok"]),401)
        j5a.denied(client,url,bearer(phone["refresh_token"]),401)
        j5a.denied(client,url,{**auth,"Cookie":desktop["Cookie"]},401)
        j5a.denied(client,j5a.pdf_url(ids["patient"],"libre",rid),auth,401)
        mark("AUDIENCE_SEPARATION")
        j5a.denied(client,url,bearer(other_actor["access_token"]),403)
        # Grant only the test actor's document permission; ownership still refuses.
        with database.SessionLocal() as db:
            db.get(models.User,ids["denied"]).permissions={"patients":True,"clinical":True}
            db.commit()
        j5a.denied(client,url,bearer(other_actor["access_token"]),404)
        j5a.denied(client,url,bearer(other_cabinet["access_token"]),404)
        j5a.denied(client,url.replace(f"/{ids['patient']}/",f"/{ids['second']}/"),auth,404)
        j5a.denied(client,url.replace("/libre/","/certificat/"),auth,404)
        assert client.post(url,headers=auth).status_code==405
        assert j5a.state()==before
        mark("RBAC_SCOPE_GET_ONLY")
        with database.SessionLocal() as db:
            actor=db.get(models.User,ids["actor"])
            original=dict(actor.permissions)
            actor.permissions=dict(original,patients=False)
            db.commit()
        j5a.denied(client,url,auth,403)
        with database.SessionLocal() as db:
            db.get(models.User,ids["actor"]).permissions=original
            db.commit()
        j5a.verified(client,url,auth,content)
        mark("CURRENT_PATIENT_PERMISSION")
        j4.check(client.post("/api/mobile/revoke-device",headers=auth),200)
        j5a.denied(client,url,auth,401)
        second_auth=bearer(second_phone["access_token"])
        j5a.verified(client,url,second_auth,content)
        mark("INDIVIDUAL_DEVICE_REVOCATION")
        path=next((j4.ROOT/"archives"/str(ids["patient"])).rglob("j4b-"+rid+".pdf"))
        path.write_bytes(b"SYNTHETIC ALTERED")
        before=j5a.state()
        j5a.denied(client,url,second_auth,409)
        assert j5a.state()==before
        mark("TAMPER_NO_EFFECT")
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("SQLCIPHER_INTEGRITY")


if __name__=="__main__":
    main()
