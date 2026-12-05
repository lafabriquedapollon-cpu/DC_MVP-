"""Real loopback HTTP, real app middleware and SQLCipher; synthetic preview only."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import secrets
import socket
import threading
import time
from uuid import uuid4
import httpx
import sqlalchemy as sa
import uvicorn
from jose import jwt
from reportlab.pdfgen import canvas
from backend import database, models
from backend.main import app
from backend.security import create_access_token, create_refresh_token, token_blacklist, SECRET_KEY, ALGORITHM
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.services import document_issue_receipts_v15 as ledger
from backend.services import document_validation_v15 as validation
from backend.services.document_preview_token import create_document_preview_token
from backend.services.signup_email_otp_rehearsal import desktop_claims
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4
from backend.scripts.j4_http_lab_router import make_router, PREFIX
from backend.core.media_paths import get_media_root

ROOT=get_media_root()
assert os.environ.get("GITHUB_ACTIONS")=="true"

def mark(name):
    print("J4HTTP_"+name+"_PASS",flush=True)

def token(db,user):
    return create_access_token(desktop_claims(db,user))

def headers(tok,station,key=None):
    result={}
    if tok:
        result["Authorization"]="Bearer "+tok
    if station:
        result["Cookie"]=WORKSTATION_COOKIE+"="+station
    if key:
        result["Idempotency-Key"]=key
    return result

def check(response,code):
    assert response.status_code==code,(response.request.method,response.status_code,code)
    return response.json()

def snapshot():
    with database.SessionLocal() as db:
        t=ledger._table(db,ledger.TABLE_NAME)
        k=ledger._table(db,ledger.KEY_TABLE_NAME)
        return (db.execute(sa.select(sa.func.count()).select_from(t)).scalar_one(),
                db.execute(sa.select(sa.func.count()).select_from(k)).scalar_one(),
                db.query(models.DocumentArchive).count(),
                db.query(models.Patient).count(),
                {p.relative_to(ROOT).as_posix():sha256(p.read_bytes()).hexdigest()
                 for p in ROOT.rglob("*.pdf") if p.is_file()})

@contextmanager
def server():
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    sock.bind(("127.0.0.1",0))
    sock.listen(128)
    port=sock.getsockname()[1]
    instance=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,lifespan="off",
                    access_log=False,log_level="warning",proxy_headers=False))
    worker=threading.Thread(target=instance.run,kwargs={"sockets":[sock]},daemon=True)
    worker.start()
    try:
        deadline=time.monotonic()+20
        while not instance.started and worker.is_alive() and time.monotonic()<deadline:
            time.sleep(.05)
        assert instance.started and worker.is_alive(),"HTTP start failed"
        with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=30) as client:
            yield client
    finally:
        instance.should_exit=True
        worker.join(20)
        sock.close()
        assert not worker.is_alive(),"HTTP shutdown failed"

def seed(*, email_domain="example.test"):
    with database.SessionLocal() as db:
        owner=fixture._make_user(db,f"http-owner@{email_domain}")
        actor=fixture._make_user(db,f"http-actor@{email_domain}",owner.id)
        actor.permissions={"clinical":True,"patients":True,"prescriptions":True,"accounting":True}
        denied=fixture._make_user(db,f"http-denied@{email_domain}",owner.id)
        denied.permissions={"clinical":False,"patients":True}
        other=fixture._make_user(db,f"http-other@{email_domain}")
        patient=fixture._make_patient(db,owner.id,"HTTP-1")
        second=fixture._make_patient(db,owner.id,"HTTP-2")
        foreign=fixture._make_patient(db,other.id,"HTTP-OTHER")
        def station(user,label,mode=None):
            raw=secrets.token_urlsafe(32)
            row=fixture._make_station(db,user.id,label)
            row.token_hash=sha256(raw.encode()).hexdigest()
            row.default_experience=mode
            return row,raw
        st,raw=station(owner,"HTTP")
        alt,alt_raw=station(owner,"HTTP-ALT")
        locked,locked_raw=station(owner,"HTTP-LOCK","station")
        _,foreign_raw=station(other,"HTTP-OTHER")
        db.commit()
        return dict(actor=actor.id,denied=denied.id,patient=patient.id,second=second.id,
                    foreign=foreign.id,station=st.id,alternate=alt.id,raw=raw,alt=alt_raw,
                    locked=locked_raw,foreign_raw=foreign_raw,tok=token(db,actor),
                    fresh=token(db,actor),denied_tok=token(db,denied),other_tok=token(db,other),
                    refresh=create_refresh_token(desktop_claims(db,actor)),
                    expired=create_access_token(desktop_claims(db,actor),timedelta(seconds=-60)))

def issue_url(patient,kind="libre"):
    return f"{PREFIX}/{patient}/{kind}/issue"

def make_proof(client,ids,patient,kind="libre"):
    auth=headers(ids["tok"],ids["raw"])
    path=f"/api/documents/drafts-v15/{patient}/{kind}"
    check(client.put(path,headers=auth,json={"expected_revision":0,"payload":{"data":d4.editor(kind)}}),200)
    # D4 register_preview is real, PDF is a synthetic fixture (not actual renderer).
    out=BytesIO()
    pdf=canvas.Canvas(out)
    pdf.drawString(40,700,"SYNTHETIC HTTP LAB ONLY")
    pdf.save()
    content=out.getvalue()
    relative="cycle-previews-v1/preview-j4http/2026/12/"+str(uuid4())+".pdf"
    dest=ROOT/"documents"/relative
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(content)
    jti=jwt.decode(ids["tok"],SECRET_KEY,algorithms=[ALGORITHM])["jti"]
    with database.SessionLocal() as db:
        actor=db.get(models.User,ids["actor"])
        row,req,context=validation.current(db,actor,patient,kind,actor.id,jti)
        proof=validation.register_preview(db,actor,patient,kind,actor.id,
             (row["id"],row["revision"],row["payload_sha256"],context),
             "static/documents/"+relative+"?preview_token="+create_document_preview_token(actor.get_employer_id(),relative),
             ROOT/"documents",jti)
    confirm=f"/api/documents/validation-v15/{patient}/{kind}/confirm"
    payload={"proof_id":proof["proof_id"],"expected_revision":1,"preview_sha256":proof["preview_sha256"],"confirm":True}
    assert check(client.post(confirm,headers=auth,json=payload),200)["issuance_authorized"] is False
    return {"proof_id":proof["proof_id"],"revision":1,"intent_id":str(uuid4()),"confirm":True},content

def main():
    fixture._install_candidate_schema()
    d4.prepare_fonts()
    assert not any(str(getattr(r,"path","")).startswith(PREFIX) for r in app.routes)
    mark("PRODUCT_ROUTE_ABSENT")
    app.include_router(make_router())
    ids=seed()
    auth=headers(ids["tok"],ids["raw"],str(uuid4()))
    url=issue_url(ids["patient"])
    with server() as client:
        body,content=make_proof(client,ids,ids["patient"])
        stale,_=make_proof(client,ids,ids["second"])
        mark("D4_DRAFT_CONFIRM_HTTP")
        before=snapshot()
        def post(h=auth,b=body,u=url,code=200):
            return check(client.post(u,headers=h,json=b),code)
        post(headers(None,ids["raw"],str(uuid4())),code=401)
        post(headers(ids["expired"],ids["raw"],str(uuid4())),code=401)
        post(headers(ids["refresh"],ids["raw"],str(uuid4())),code=401)
        mark("AUTH_INVALID_EXPIRED_REFRESH_DENIED")
        post(headers(ids["tok"],None,str(uuid4())),code=423)
        post(headers(ids["tok"],ids["foreign_raw"],str(uuid4())),code=423)
        post(headers(ids["tok"],ids["locked"],str(uuid4())),code=423)
        mark("STATION_MISSING_FOREIGN_LOCKED_DENIED")
        post(headers(ids["denied_tok"],ids["raw"],str(uuid4())),code=403)
        mark("RBAC_DENIED")
        post(u=issue_url(ids["foreign"]),code=404)
        post(headers(ids["other_tok"],ids["foreign_raw"],str(uuid4())),code=404)
        mark("TENANT_DENIED")
        post(b=dict(body,actor_id=ids["actor"]),code=422)
        post(b=dict(body,workstation_id=ids["station"]),code=422)
        post(b=dict(body,session_jti="forged"),code=422)
        post(b=dict(body,content="forged"),code=422)
        post(b=dict(body,confirm=False),code=422)
        post(headers(ids["tok"],ids["raw"]),code=422)
        mark("UNTRUSTED_FIELDS_CONFIRM_KEY_DENIED")
        post(headers(ids["fresh"],ids["raw"],str(uuid4())),code=409)
        mark("OTHER_SESSION_DENIED")
        post(b=dict(body,revision=2),code=409)
        mark("WRONG_REVISION_DENIED")
        with database.SessionLocal() as db:
            db.get(models.Patient,ids["second"]).prenom="SYNTHETIC MODIFIED"
            db.commit()
        post(b=stale,u=issue_url(ids["second"]),code=409)
        mark("STALE_CONTEXT_DENIED")
        assert snapshot()==before
        mark("DENIALS_NO_EFFECT")
        result=post()
        rid=result["receipt_id"]
        assert result["outcome"]=="VERIFIED_COMPLETED_SNAPSHOT"
        assert snapshot()[:3]==(1,1,1)
        archive=list((ROOT/"archives"/str(ids["patient"])).rglob("*.pdf"))
        assert len(archive)==1 and archive[0].read_bytes()==content
        mark("ISSUE_PERSISTED")
        assert post()==result
        assert snapshot()[:3]==(1,1,1)
        mark("SAME_KEY_REPLAY")
        assert post(headers(ids["tok"],ids["raw"],str(uuid4())))==result
        assert snapshot()[:3]==(1,2,1)
        mark("SECOND_KEY_SAME_INTENT")
        post(b=dict(body,intent_id=str(uuid4())),code=409)
        post(headers(ids["tok"],ids["alt"],str(uuid4())),code=409)
        assert snapshot()[:3]==(1,2,1)
        mark("DUPLICATE_VERSION_AND_STATION_DENIED")
        read=f"{PREFIX}/{ids['patient']}/libre/receipts/{rid}"
        response=client.get(read,headers=auth)
        assert check(response,200)==result and response.headers["cache-control"]=="no-store"
        check(client.get(read,headers=headers(ids["tok"],ids["alt"])),404)
        check(client.get(read.replace("/libre/","/certificat/"),headers=auth),404)
        mark("RECEIPT_SCOPE")
    database.engine.dispose()
    with server() as client:
        assert check(client.get(read,headers=auth),200)==result
        mark("HTTP_RECONNECT_PERSISTENCE")
        archive[0].write_bytes(b"SYNTHETIC ALTERED")
        hold=check(client.get(read,headers=auth),200)
        assert hold["outcome"]=="HOLD_MANUAL_REVIEW"
        assert check(client.post(url,headers=auth,json=body),200)==hold
        assert archive[0].read_bytes()==b"SYNTHETIC ALTERED" and snapshot()[:3]==(1,2,1)
        mark("TAMPER_HOLD_NO_REPLAY")
        with database.SessionLocal() as db:
            token_blacklist.revoke(ids["tok"],db)
        check(client.get(read,headers=auth),401)
        mark("REVOKED_JWT_DENIED")
        with database.SessionLocal() as db:
            db.get(models.WorkstationMode,ids["station"]).revoked_at=datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        check(client.get(read,headers=headers(ids["fresh"],ids["raw"])),423)
        mark("REVOKED_STATION_DENIED")
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("SQLCIPHER_INTEGRITY")

if __name__=="__main__":
    main()
