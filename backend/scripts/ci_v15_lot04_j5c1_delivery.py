"""J5-C1 scoped discovery and exact read-only delivery, real HTTP SQLCipher."""
from datetime import datetime
from hashlib import sha256
from uuid import uuid4
from backend import database, models
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts import ci_v15_lot04_j5a_delivery as j5a
from backend.scripts import ci_v15_lot04_j5b_pocket as j5b
from backend.scripts.j4_http_lab_router import make_router as desktop_router, PREFIX as D
from backend.scripts.j5b_pocket_lab_router import make_router as pocket_router, PREFIX as P


def mark(label):
    print("J5C1_"+label+"_PASS",flush=True)


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    assert not any(str(getattr(r,"path","")).startswith((D,P)) for r in j4.app.routes)
    j4.app.include_router(desktop_router())
    j4.app.include_router(pocket_router())
    ids=j4.seed()
    desktop=j4.headers(ids["tok"],ids["raw"])
    with j4.server() as client:
        mobile=j5b.bearer(j5b.pair(client,ids["actor"])["access_token"])
        other=j5b.bearer(j5b.pair(client,ids["denied"])["access_token"])
        def endpoint(prefix,kind,patient=ids["patient"]):
            return f"{prefix}/{patient}/{kind}/receipts"
        def refs(url,auth):
            r=client.get(url,headers=auth)
            assert r.headers["cache-control"]=="no-store, private"
            return j4.check(r,200)["receipts"]
        assert refs(endpoint(D,"libre"),desktop)==[]
        assert refs(endpoint(P,"libre"),mobile)==[]
        mark("EMPTY")
        issued={}
        for kind in ("libre","certificat","ordonnance","devis","honoraires"):
            body,content=j4.make_proof(client,ids,ids["patient"],kind)
            result=j4.check(client.post(j4.issue_url(ids["patient"],kind),
                headers=j4.headers(ids["tok"],ids["raw"],str(uuid4())),json=body),200)
            assert result["outcome"]=="VERIFIED_COMPLETED_SNAPSHOT"
            rid=result["receipt_id"]
            expected=[dict(receipt_id=rid,revision=1,sha256=sha256(content).hexdigest(),size=len(content))]
            before=j5a.state()
            for prefix,auth in ((D,desktop),(P,mobile)):
                url=endpoint(prefix,kind)
                assert refs(url,auth)==expected
                j5a.verified(client,url+"/"+rid+"/pdf",auth,content)
            assert j5a.state()==before
            issued[kind]=rid
            mark("REFERENCES_"+kind.upper())
        url=endpoint(P,"libre")
        before=j5a.state()
        j5a.denied(client,url,desktop,401)
        j5a.denied(client,endpoint(D,"libre"),mobile,401)
        j5a.denied(client,url,other,403)
        with database.SessionLocal() as db:
            db.get(models.User,ids["denied"]).permissions={"patients":True,"clinical":True}
            db.commit()
        assert refs(url,other)==[]
        assert refs(endpoint(P,"libre",ids["second"]),mobile)==[]
        assert refs(endpoint(D,"libre"),j4.headers(ids["tok"],ids["alt"]))==[]
        j5a.denied(client,endpoint(P,"libre",ids["foreign"]),mobile,404)
        j5a.denied(client,endpoint(D,"libre"),j4.headers(ids["tok"],ids["locked"]),423)
        assert client.post(url,headers=mobile).status_code==405
        assert j5a.state()==before
        mark("AUDIENCE_SCOPE_GET_ONLY")
        rid=issued["libre"]
        with database.SessionLocal() as db:
            db.get(models.Patient,ids["patient"]).deleted_at=datetime.utcnow()
            db.commit()
        for prefix,auth in ((D,desktop),(P,mobile)):
            u=endpoint(prefix,"libre")
            j5a.denied(client,u,auth,404)
            j5a.denied(client,u+"/"+rid+"/pdf",auth,404)
        with database.SessionLocal() as db:
            db.get(models.Patient,ids["patient"]).deleted_at=None
            db.commit()
        mark("DELETED_PATIENT_DENIED")
        with database.SessionLocal() as db:
            db.get(models.WorkstationMode,ids["station"]).default_experience="station"
            db.commit()
        assert refs(url,mobile)==[]
        j5a.denied(client,url+"/"+rid+"/pdf",mobile,423)
        j5a.denied(client,endpoint(D,"libre"),desktop,423)
        mark("ORIGINAL_STATION_MODE_DENIED")
        assert j5a.state()==before
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("SQLCIPHER_INTEGRITY")


if __name__=="__main__":
    main()
