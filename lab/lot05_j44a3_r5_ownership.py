"""R5 actual FastAPI app + native SQLCipher + desktop JWT, CI-only."""
import asyncio
import json
import os
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r3_photos import require
from backend.services.acte_attachment_access import PREFIX

def mark(label):
    print("J44A5_"+label+"_PASS",flush=True)


async def exercise(root,db,media):
    import httpx
    from sqlalchemy import text
    from backend import database, models, main
    from backend.security import create_access_token
    from backend.services import signup_email_otp_rehearsal as signup
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user
    from backend.core.key_material import sqlcipher_passphrase

    # R3 seeded both cabinets; R4 used only disposable copies.
    with database.SessionLocal() as session:
        patients=session.query(models.Patient).order_by(models.Patient.id).all()
        require(len(patients)==2,"R5_PATIENTS")
        p,q=patients
        a,b=p.employer_id,q.employer_id
        require(a!=b,"R5_TENANTS")
        owner=session.get(models.User,a)
        foreign=session.get(models.User,b)
        employee=_make_user(session,"j44a5-clinical@example.invalid",a)
        employee.permissions={"clinical":True}
        agenda=_make_user(session,"j44a5-agenda@example.invalid",a)
        agenda.permissions={"agenda":True,"clinical":False}
        disabled=_make_user(session,"j44a5-disabled@example.invalid",a)
        disabled.is_active=False
        session.flush()
        def token(u):
            return create_access_token(signup.desktop_claims(session,u))
        tokens={k:token(v) for k,v in {"owner":owner,"foreign":foreign,"employee":employee,"agenda":agenda,"disabled":disabled}.items()}
        ids=(a,b,p.id,q.id)
        session.commit()

    a,b,pid,qid=ids
    name="acte_901_1893456000_fixture.pdf"
    other_name="acte_902_1893456000_other.pdf"
    url=PREFIX+name
    foreign_url=PREFIX+other_name
    data=b"%PDF-1.4\n% SYNTHETIC R5 OWNER\n"
    other_data=b"%PDF-1.4\n% SYNTHETIC R5 OTHER\n"
    def update(aid,value):
        with database.engine.begin() as c:
            c.execute(text("UPDATE actes SET attachments=:v WHERE id=:i"),{"v":json.dumps(value),"i":aid})
    def raw(aid,value):
        with database.engine.begin() as c:
            c.execute(text("UPDATE actes SET attachments=:v WHERE id=:i"),{"v":value,"i":aid})
    def add(aid,p,u,url):
        with database.engine.begin() as c:
            c.execute(text("INSERT INTO actes(id,patient_id,praticien_id,type_acte,libelle,montant,date_debut,statut_paiement,is_accounted,is_collected,attachments) VALUES (:id,:p,:u,'SOIN','SYNTHETIC',0,'2030-01-01 11:59:00','EN_ATTENTE',0,0,:v)"),{"id":aid,"p":p,"u":u,"v":json.dumps([url])})
    add(901,pid,a,url)
    add(902,qid,b,foreign_url)

    with TemporaryDirectory(prefix=".r5-legacy-",dir=root) as tmp:
        # Only redirect the legacy filesystem root for the test. No dependency
        # overrides, no auth mocks, no runtime lifespan, no external network.
        uploads=Path(tmp)
        actes=uploads/"actes"
        actes.mkdir(mode=0o700)
        (actes/name).write_bytes(data)
        (actes/other_name).write_bytes(other_data)
        original=main.UPLOAD_DIR
        main.UPLOAD_DIR=str(uploads)
        transport=httpx.ASGITransport(app=main.app,client=("127.0.0.1",12345))
        try:
            async with httpx.AsyncClient(transport=transport,base_url="http://127.0.0.1") as client:
                async def case(label,path,actor,status,body=None):
                    headers={"Authorization":"Bearer "+tokens[actor]} if actor else {}
                    r=await client.get(path,headers=headers)
                    require(r.status_code==status,"R5_"+label+"_STATUS_"+str(r.status_code))
                    if body is not None:
                        require(r.content==body and r.headers.get("cache-control")=="private, no-store","R5_"+label+"_BODY")
                    else:
                        require(data not in r.content and other_data not in r.content,"R5_"+label+"_LEAK")
                    mark(label)
                await case("ANONYMOUS",url,None,401)
                await case("OWNER",url,"owner",200,data)
                await case("OTHER_OWNER",foreign_url,"foreign",200,other_data)
                await case("CROSS_CABINET",url,"foreign",403)
                await case("REVERSE_CROSS_CABINET",foreign_url,"owner",403)
                await case("CLINICAL_EMPLOYEE",url,"employee",200,data)
                await case("AGENDA_ONLY",url,"agenda",403)
                await case("DISABLED_USER",url,"disabled",401)
                update(901,[url+"-suffix"])
                await case("SUBSTRING_NOT_OWNER",url,"owner",404)
                update(901,{"url":url})
                await case("OBJECT_NOT_OWNER",url,"owner",404)
                raw(901,"[")
                await case("MALFORMED_NOT_OWNER",url,"owner",404)
                update(901,[url,url])
                await case("DUPLICATE",url,"owner",403)
                update(901,[url])
                update(902,[foreign_url,url])
                await case("CROSS_CABINET_DUPLICATE",url,"owner",403)
                update(901,[])
                await case("WRONG_ACT_BINDING",url,"foreign",403)
                update(901,[url])
                update(902,[foreign_url,url.upper()])
                await case("CASE_ALIAS",url,"owner",403)
                update(902,[foreign_url])
                await case("WRONG_CASE",PREFIX+name.replace("fixture","FIXTURE"),"owner",403)
                await case("ENCODED_BACKSLASH",PREFIX+"acte_901_1893456000_x%5Cy.pdf","owner",403)
                await case("QUERY_IN_NAME",url+"%3Fx=1","owner",403)
                await case("ADS_NAME",url+":stream","owner",403)
                (actes/name).unlink()
                await case("MISSING_FILE",url,"owner",404)
                (actes/name).symlink_to(actes/other_name)
                await case("SYMLINK",url,"owner",403)
                (actes/name).unlink()
                os.link(actes/other_name,actes/name)
                await case("HARDLINK",url,"owner",403)
                (actes/name).unlink()
                (actes/name).write_bytes(data)
                with database.engine.begin() as c:
                    c.execute(text("UPDATE actes SET praticien_id=:u WHERE id=901"),{"u":b})
                await case("PRACTITIONER_MISMATCH",url,"owner",403)
                with database.engine.begin() as c:
                    c.execute(text("UPDATE actes SET praticien_id=:u WHERE id=901"),{"u":a})
                await case("OWNER_RECOVERY",url,"owner",200,data)
                require((actes/name).read_bytes()==data and (actes/other_name).read_bytes()==other_data,"R5_FILE_MUTATED")
                mark("FILES_UNCHANGED")
        finally:
            main.UPLOAD_DIR=original
    database.engine.dispose()
    offline._sidecars(db)
    with closing(offline._conn(db,sqlcipher_passphrase())) as c:
        require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and c.execute("PRAGMA foreign_key_check").fetchone() is None,"R5_DB_INTEGRITY")
    mark("DB_INTEGRITY")
    print("J44A5_26_CHECKS_COMPLETE_RUNTIME_READ_ONLY",flush=True)


def main():
    root,db,media=offline.guard()
    with offline.exclusive(8765):
        asyncio.run(exercise(root,db,media))


if __name__=="__main__":
    main()
