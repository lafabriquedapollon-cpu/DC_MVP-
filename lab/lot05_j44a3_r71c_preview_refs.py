"""R7.1-C1: native preview proof and reference qualification on disposable copies.

Use exact 034/035 additive migrations, without altering the baseline version
or claiming an approved migration. PDF is a real synthetic fitz document, not
a product-rendered template. Actual cleanup runs only on disposable fixtures.
"""
from contextlib import closing
from datetime import datetime
import hashlib
import importlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from backend.services import offline_backup_runtime_lab as offline
from backend.services.document_reference_preflight_lab import classify
from lab.lot05_j44a3_r71_documents import sha
from lab.lot05_j44a3_r3_photos import require


def mark(name):
    print("J44A71H_" + name + "_PASS", flush=True)


def main():
    root, db, media = offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair, cycle_preview_retention as prev
    from backend.services import document_validation_v15 as validation
    from backend import database, models
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool
    from sqlcipher3 import dbapi2 as cipher
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    import fitz
    key = sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        before, media_before = sha(db), pair._inventory(media)
        baseline = root/"r71-template-baseline.db"
        offline._sidecars(baseline)
        baseline_hash = sha(baseline)
        with closing(offline._conn(baseline,key)) as c:
            p,a = c.execute("SELECT id,employer_id FROM patients ORDER BY id LIMIT 1").fetchone()
        with TemporaryDirectory(prefix=".r71c1-",dir=root) as name:
            tmp = Path(name)
            copy = tmp/"fixture.db"
            shutil.copyfile(baseline,copy)
            docs = tmp/"documents"
            docs.mkdir()
            def fixture(label):
                directory = Path(prev.allocate_preview(docs))
                pdf = directory/"2030"/"01"/(label+".pdf")
                pdf.parent.mkdir(parents=True)
                with fitz.open() as d:
                    page=d.new_page()
                    page.insert_text((72,72),"Synthetic preview "+label)
                    pdf.write_bytes(d.tobytes())
                prev.complete_preview(docs,pdf,1000)
                return pdf

            files = {label:fixture(label) for label in ("proof","archive","thumbnail","alias","draft","free")}
            rel = lambda label: files[label].relative_to(docs).as_posix()
            path = lambda label: "static/documents/"+rel(label)
            def status(label):
                with closing(offline._conn(copy,key)) as c:
                    return classify(c,path(label))
            require(status("free")=="HOLD_UNQUALIFIED","R71C_MISSING_SCHEMA")
            mark("MISSING_CANDIDATE_SCHEMA_HOLD")
            engine=create_engine(database.engine.url.set(database=str(copy)),
                module=cipher, creator=lambda:cipher.connect(copy.as_uri()+"?mode=rw",uri=True),
                poolclass=NullPool)
            event.listen(engine,"connect",database.set_sqlite_pragma)
            try:
                with engine.begin() as conn:
                    require(conn.exec_driver_sql("PRAGMA foreign_keys").scalar()==1
                            and conn.exec_driver_sql("PRAGMA cipher_version").fetchone()
                            and any(r[1]=="main" and Path(r[2])==copy for r in conn.exec_driver_sql("PRAGMA database_list").fetchall()),"R71C_NATIVE")
                    with Operations.context(MigrationContext.configure(conn)):
                        for migration in ("neo000000034_document_drafts_v15","neo000000035_document_validation_v15"):
                            importlib.import_module("backend.alembic.versions."+migration).upgrade()
                mark("EXACT_ADDITIVE_SCHEMA_ON_COPY")
                digest,size=validation.pdf_bytes(docs,rel("proof"))
                require(digest==sha(files["proof"]) and size==files["proof"].stat().st_size,"R71C_PDF")
                mark("REAL_PDF_BYTES_VERIFIED")
                draft=str(uuid4())
                payload='{"data":{"reference":"'+path("draft")+'"}}'
                with engine.begin() as c:
                    c.execute(text("INSERT INTO document_drafts_v15(id,employer_id,actor_id,patient_id,kind,revision,payload_json,payload_sha256,updated_at) VALUES(:id,:a,:a,:p,'ordonnance',1,:payload,:digest,:now)"),
                        dict(id=draft,a=a,p=p,payload=payload,digest=hashlib.sha256(payload.encode()).hexdigest(),now=datetime.now()))
                    c.execute(text("INSERT INTO document_validation_v15(id,draft_id,employer_id,actor_id,author_id,patient_id,kind,revision,draft_sha256,request_sha256,context_sha256,preview_path,preview_sha256,preview_size,expires_at,confirmed_at) VALUES(:id,:draft,:a,:a,:a,:p,'ordonnance',1,:hash,:hash,:hash,:path,:digest,:size,1100,1050)"),
                        dict(id=str(uuid4()),draft=draft,a=a,p=p,hash="a"*64,path=rel("proof"),digest=digest,size=size))
                with Session(engine) as s:
                    for label, stored, thumb in (("archive",path("archive"),path("thumbnail")),
                            ("alias","legacy\\\\Documents\\\\ALIAS.PDF",None)):
                        s.add(models.DocumentArchive(patient_id=p,uploaded_by_id=a,
                            document_type=models.DocumentType.ORDONNANCE,
                            filename=label+".pdf",original_filename=label+".pdf",
                            document_group_id=str(uuid4()),version_number=1,is_latest_version=True,
                            file_hash=sha(files[label]),file_size=files[label].stat().st_size,
                            file_path=stored,thumbnail_path=thumb,status=models.DocumentStatus.ACTIF))
                    s.commit()
                offline._sidecars(copy)
                original_db=sha(copy)
                initial=pair._inventory(docs)
                # Reproduce the exact current main.py callback on a clone,
                # not the original fixture nor any real preview directory.
                old_docs=tmp/"old-documents"
                shutil.copytree(docs,old_docs)
                with Session(engine) as s:
                    old=lambda value:s.query(models.DocumentArchive.id).filter(models.DocumentArchive.file_path==value).first() is not None
                    require(prev.purge_expired_previews(old_docs,now=2000,is_referenced=old)>=1
                            and not (old_docs/rel("proof")).exists(),"R71C_EXISTING_GAP")
                mark("EXACT_ARCHIVE_ONLY_GAP_REPRODUCED")
                require(status("proof")=="HOLD_PROOF","R71C_PROOF")
                mark("EXPIRED_CONFIRMED_PROOF_HOLD")
                require(status("archive")=="HOLD_ARCHIVE","R71C_ARCHIVE")
                mark("ARCHIVE_REFERENCE_HOLD")
                require(status("thumbnail")=="HOLD_ARCHIVE","R71C_THUMBNAIL")
                mark("THUMBNAIL_REFERENCE_HOLD")
                require(status("alias")=="HOLD_ARCHIVE","R71C_ALIAS")
                mark("LEGACY_CASE_ALIAS_HOLD")
                require(status("draft")=="HOLD_DRAFT","R71C_DRAFT")
                mark("DRAFT_REFERENCE_HOLD")
                require(status("free")=="NO_KNOWN_REFERENCE","R71C_FREE")
                mark("NO_KNOWN_REFERENCE_NOT_AUTHORITY")
                with closing(offline._conn(copy,key)) as c:
                    require(classify(c,"static/documents/../free.pdf")=="HOLD_UNQUALIFIED","R71C_PATH")
                mark("UNQUALIFIED_PATH_HOLD")
                require(pair._inventory(docs)==initial and sha(copy)==original_db,"R71C_UNCHANGED")
                mark("PREFLIGHT_NONDESTRUCTIVE")
                # On a separate disposable clone only, demonstrate the new
                # hold callback preserves references; not production policy.
                candidate=tmp/"candidate-documents"
                shutil.copytree(docs,candidate)
                with closing(offline._conn(copy,key)) as c:
                    require(prev.purge_expired_previews(candidate,now=2000,
                        is_referenced=lambda value:classify(c,value)!="NO_KNOWN_REFERENCE")==1
                        and all((candidate/rel(label)).exists() for label in files if label!="free")
                        and not (candidate/rel("free")).exists(),"R71C_CALLBACK")
                mark("DISPOSABLE_CALLBACK_PRESERVES_REFERENCES")
            finally:
                engine.dispose()
        offline._sidecars(db)
        offline._sidecars(baseline)
        require(sha(db)==before and sha(baseline)==baseline_hash and pair._inventory(media)==media_before,"R71C_SOURCE")
        mark("SOURCE_UNCHANGED")
    print("J44A71H_14_CHECKS_COMPLETE_PREVIEW_REFERENCE_PREFLIGHT_NOT_RUNTIME",flush=True)


if __name__=="__main__":
    main()
