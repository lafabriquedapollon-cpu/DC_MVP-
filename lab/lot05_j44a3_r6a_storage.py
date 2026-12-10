"""R6-A canonical write/read on actual API, native SQLCipher, synthetic only."""
import asyncio
import io
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r3_photos import require

def mark(label):
    print("J44A6_"+label+"_PASS",flush=True)

async def exercise(root,db,media):
    import httpx
    from PIL import Image
    from sqlalchemy import text
    from backend import database,models,main
    from backend.security import create_access_token
    from backend.services import signup_email_otp_rehearsal as signup
    from backend.services.acte_attachment_access import PREFIX
    from backend.services.acte_attachment_storage import _location, MAX_BYTES, MAGIC
    from backend.core.key_material import sqlcipher_passphrase

    with database.SessionLocal() as s:
        p,q=s.query(models.Patient).order_by(models.Patient.id).all()
        a,b=p.employer_id,q.employer_id
        owner=s.get(models.User,a)
        other=s.get(models.User,b)
        agenda=s.query(models.User).filter_by(email="j44a5-agenda@example.invalid").one()
        tok={k:create_access_token(signup.desktop_claims(s,v)) for k,v in {"owner":owner,"other":other,"agenda":agenda}.items()}
        binding=(a,p.id,901)
        pid=p.id
    def headers(actor):
        return {"Authorization":"Bearer "+tok[actor]} if actor else {}
    def make_png(color):
        out=io.BytesIO()
        Image.new("RGB",(48,48),color).save(out,format="PNG")
        return out.getvalue()
    data=make_png("red")
    second=make_png("blue")
    old=PREFIX+"acte_901_1893456000_fixture.pdf"
    with TemporaryDirectory(prefix=".r6-legacy-",dir=root) as tmp:
        legacy=Path(tmp)/"actes"
        legacy.mkdir()
        (legacy/old.split("/")[-1]).write_bytes(b"%PDF-1.4\n% SYNTHETIC LEGACY\n")
        original=main.UPLOAD_DIR
        main.UPLOAD_DIR=tmp
        transport=httpx.ASGITransport(app=main.app,client=("127.0.0.1",12345))
        try:
            async with httpx.AsyncClient(transport=transport,base_url="http://127.0.0.1") as c:
                async def upload(actor,content,filename="synthetic.png",aid=901):
                    return await c.post(f"/api/actes/{aid}/upload",headers=headers(actor),files={"file":(filename,content,"image/png")})
                async def check(label,response,status):
                    require(response.status_code==status,"R6_"+label+"_STATUS_"+str(response.status_code))
                    mark(label)
                await check("ANONYMOUS",await upload(None,data),401)
                await check("CROSS_CABINET",await upload("other",data),403)
                await check("AGENDA_ONLY",await upload("agenda",data),403)
                await check("MISSING_ACT",await upload("owner",data,aid=999999),404)
                await check("INVALID_IMAGE",await upload("owner",b"not an image"),422)
                await check("OVERSIZE",await upload("owner",b"x"*(MAX_BYTES+1)),413)
                r=await upload("owner",data,"../../synthetic.png")
                require(r.status_code==200,"R6_UPLOAD_STATUS_"+str(r.status_code))
                url=r.json()["file_url"]
                require(r.json()["attachments"]==[old,url] and "synthetic" not in url,"R6_APPEND_ORACLE")
                mark("CANONICAL_APPEND")
                name=url[len(PREFIX):]
                path,_=_location(binding,name)
                require(path.is_relative_to(media) and path.read_bytes().startswith(MAGIC) and data not in path.read_bytes(),"R6_ENCRYPTION")
                mark("ENCRYPTED_LOCAL_BYTES")
                r=await c.get(url,headers=headers("owner"))
                require(r.status_code==200 and r.content==data and r.headers["content-type"]=="image/png" and r.headers["cache-control"]=="private, no-store","R6_READBACK")
                mark("EXACT_READBACK")
                await check("CROSS_CABINET_READ",await c.get(url,headers=headers("other")),403)
                await check("AGENDA_READ",await c.get(url,headers=headers("agenda")),403)
                await check("LEGACY_STILL_READABLE",await c.get(old,headers=headers("owner")),200)
                r=await upload("owner",second)
                require(r.status_code==200 and r.json()["attachments"][:2]==[old,url],"R6_SECOND_APPEND")
                url2=r.json()["file_url"]
                require(url2!=url,"R6_NO_OVERWRITE")
                path2,_=_location(binding,url2[len(PREFIX):])
                require(path2!=path,"R6_LOCATOR_COLLISION")
                mark("SECOND_APPEND_NO_OVERWRITE")
                envelope=path.read_bytes()
                path.write_bytes(path2.read_bytes())
                await check("SWAPPED_ENVELOPE",await c.get(url,headers=headers("owner")),409)
                path.write_bytes(envelope[:-1]+bytes([envelope[-1]^1]))
                await check("TAMPERED_ENVELOPE",await c.get(url,headers=headers("owner")),409)
                path.unlink()
                (legacy/name).write_bytes(data)
                await check("NO_LEGACY_FALLBACK",await c.get(url,headers=headers("owner")),404)
                path.write_bytes(envelope)
                await check("DIRECT_UPDATE_REFUSED",await c.put("/api/actes/901",headers=headers("owner"),json={"attachments":[url2]}),422)
                await check("DIRECT_CREATE_REFUSED",await c.post("/api/actes/",headers=headers("owner"),json={"patient_id":pid,"libelle":"SYNTHETIC","attachments":[url]}),422)
                await check("NOTES_UPDATE_COMPATIBLE",await c.put("/api/actes/901",headers=headers("owner"),json={"notes_cliniques":"SYNTHETIC NOTE"}),200)
                with database.engine.connect() as conn:
                    stored=json.loads(conn.execute(text("SELECT attachments FROM actes WHERE id=901")).scalar_one())
                    require(stored==[old,url,url2],"R6_PERSISTENCE")
                mark("PERSISTED_REFERENCES")
                require((legacy/old.split("/")[-1]).read_bytes()==b"%PDF-1.4\n% SYNTHETIC LEGACY\n","R6_LEGACY_MUTATED")
                mark("LEGACY_BYTES_UNCHANGED")
        finally:
            main.UPLOAD_DIR=original
    database.engine.dispose()
    offline._sidecars(db)
    with closing(offline._conn(db,sqlcipher_passphrase())) as c:
        require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and c.execute("PRAGMA foreign_key_check").fetchone() is None,"R6_DB")
    mark("DB_INTEGRITY")
    print("J44A6_22_CHECKS_COMPLETE_CANONICAL_WRITE_NOT_MIGRATION",flush=True)

def main():
    root,db,media=offline.guard()
    with offline.exclusive(8765):
        asyncio.run(exercise(root,db,media))

if __name__=="__main__":
    main()
