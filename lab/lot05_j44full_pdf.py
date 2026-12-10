"""Actual product renderer via authenticated loopback; synthetic LAB only."""
import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from backend.services import offline_backup_runtime_lab as offline


def mark(label):
    print("J44FULLPDF_"+label+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend import database,models
    from backend.scripts import ci_v15_lot04_j4_http as http
    from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
    from backend.scripts import ci_v15_lot04_j4b5_fixture as d4
    from backend.services import document_validation_v15 as validation
    from backend.services import document_issue_receipts_v15 as ledger
    import fitz
    import sqlalchemy as sa
    from PIL import Image
    from io import BytesIO
    fixture._install_candidate_schema()
    d4.prepare_fonts()
    ids=http.seed(email_domain="j44full.example.test")
    # The real certificate policy requires the active author's own name.
    # Provision only synthetic identities before the first proof is rendered.
    with database.SessionLocal() as session:
        actor=session.get(models.User,ids["actor"])
        actor.nom_complet="SYNTHETIC PRACTITIONER"
        owner=session.get(models.User,actor.get_employer_id())
        owner.nom_complet="SYNTHETIC CABINET OWNER"
        session.commit()
    auth=http.headers(ids["tok"],ids["raw"])
    names=("actes","payments","installment_plans","installments","document_archives",ledger.TABLE_NAME,ledger.KEY_TABLE_NAME)
    def business():
        with database.SessionLocal() as s:
            return fixture._table_snapshot(s,names)
    before=business()
    with http.server() as client:
        for kind in ("libre","certificat","ordonnance","devis","honoraires"):
            draft=f"/api/documents/drafts-v15/{ids['patient']}/{kind}"
            http.check(client.put(draft,headers=auth,json={"expected_revision":0,"payload":{"data":d4.editor(kind)}}),200)
            endpoint=f"/api/documents/validation-v15/{ids['patient']}/{kind}"
            body={"expected_revision":1,"author_practitioner_id":ids["actor"]}
            proof=http.check(client.post(endpoint+"/preview",headers=auth,json=body),200)
            assert proof["issuance_authorized"] is False
            url=proof["pdf_url"].split("?preview_token=",1)[0]
            assert url.startswith("static/documents/cycle-previews-v1/")
            relative=url.removeprefix("static/documents/")
            content=validation._capture_pdf(media/"documents",relative)
            assert sha256(content).hexdigest()==proof["preview_sha256"] and len(content)==proof["preview_size"]
            review=http.check(client.get(endpoint+"/review/"+proof["proof_id"],headers=auth),200)
            assert review["issuance_authorized"] is False and review["preview_sha256"]==proof["preview_sha256"]
            with fitz.open(stream=content,filetype="pdf") as doc:
                assert not doc.is_repaired and not doc.needs_pass and doc.page_count==len(review["pages"])>=1
                assert any(page.get_text().strip() for page in doc)
                if kind=="certificat":
                    text=" ".join(" ".join(page.get_text().split()) for page in doc)
                    assert "SYNTHETIC PRACTITIONER" in text.upper()

                for n,page in enumerate(review["pages"]):
                    raw=base64.b64decode(page["png"],validate=True)
                    assert sha256(raw).hexdigest()==page["sha256"] and page["page"]==n+1
                    with Image.open(BytesIO(raw)) as img:
                        assert img.format=="PNG" and img.width>0 and img.height>0
                        img.load()
                    assert page["text"]==doc[n].get_text()
            mark(kind.upper()+"_REAL_RENDER_REVIEW")
            http.check(client.get(endpoint+"/review/"+proof["proof_id"],headers=http.headers(ids["fresh"],ids["raw"])),409)
            payload={"proof_id":proof["proof_id"],"expected_revision":1,
                     "preview_sha256":proof["preview_sha256"],"confirm":True}
            assert http.check(client.post(endpoint+"/confirm",headers=auth,json=payload),200)["issuance_authorized"] is False
        mark("OTHER_SESSION_AND_CONFIRM")
    assert business()==before
    mark("NO_BUSINESS_OR_ISSUANCE_MUTATION")
    with database.engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert c.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    database.engine.dispose()
    offline._sidecars(db)
    mark("NATIVE_INTEGRITY")
    print("J44FULLPDF_8_CHECKS_COMPLETE_REAL_RENDER_NOT_CLINICAL_GO",flush=True)


if __name__=="__main__":
    main()
