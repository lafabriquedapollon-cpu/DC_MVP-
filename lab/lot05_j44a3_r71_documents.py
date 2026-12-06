"""R7.1-A: bounded synthetic document preflight; NOT a restore implementation."""
from contextlib import closing
import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from html.parser import HTMLParser

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r3_photos import require, check_schema
from lab.lot05_j44a2_schema import describe

def mark(name):
    print("J44A71_"+name+"_PASS", flush=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def refuse(fn, reason):
    try:
        fn()
    except ValueError as e:
        require(str(e) == reason, "R71_WRONG_REFUSAL")
    else:
        raise ValueError("R71_EXPECTED_REFUSAL")

def need(ok, reason):
    if not ok:
        raise ValueError(reason)

def archive(media, path, size, digest):
    from backend.services import backup_pair_lab as pair
    # Do not resolve or follow any legacy fallback. The product resolver is
    # checked only with a canonical fixture; historical roots remain blocked.
    need(isinstance(path, str) and path.startswith(("static/archives/", "static/documents/")), "ARCHIVE_LEGACY")
    rel = pair._safe_name(path.removeprefix("static/"))
    files = pair._inventory(media)
    need(rel in files, "ARCHIVE_MISSING")
    need(files[rel] == [size, digest], "ARCHIVE_DIGEST")
    return rel

class PlainTemplate(HTMLParser):
    """Intentionally narrow LAB subset, not a production sanitizer or renderer."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
    def handle_starttag(self, tag, attrs):
        need(tag in {"p","b","strong","i","em","br"} and not attrs, "HTML_UNQUALIFIED")
        if tag != "br":
            self.stack.append(tag)
    def handle_endtag(self, tag):
        need(bool(self.stack) and self.stack.pop() == tag, "HTML_UNQUALIFIED")
    def handle_startendtag(self, tag, attrs):
        need(tag == "br" and not attrs, "HTML_UNQUALIFIED")
    def handle_data(self, data):
        need(not any(x in data for x in ("{{","{%","{#")), "HTML_UNQUALIFIED")
    def handle_comment(self, data):
        raise ValueError("HTML_UNQUALIFIED")
    def handle_decl(self, decl):
        raise ValueError("HTML_UNQUALIFIED")
    def handle_pi(self, data):
        raise ValueError("HTML_UNQUALIFIED")
    def unknown_decl(self, data):
        raise ValueError("HTML_UNQUALIFIED")

def plain(html):
    need(isinstance(html,str) and 0 < len(html) <= 8192, "HTML_UNQUALIFIED")
    p = PlainTemplate()
    p.feed(html)
    p.close()
    need(not p.stack, "HTML_UNQUALIFIED")

def design(value):
    from backend import schemas
    from pydantic import ValidationError
    need(isinstance(value,dict), "DESIGN_UNQUALIFIED")
    try:
        normalized = schemas.DesignConfig.model_validate(value).model_dump(mode="json")
    except ValidationError:
        raise ValueError("DESIGN_UNQUALIFIED") from None
    # Strict subset: refuse unknown/omitted fields or coercions rather than
    # silently reserialize. Preserve original bytes in the backup.
    need(json.dumps(value,sort_keys=True) == json.dumps(normalized,sort_keys=True), "DESIGN_UNQUALIFIED")

def template(owner, system, users):
    need(type(system) is bool and ((system and owner is None) or
         (not system and owner in users)), "TEMPLATE_OWNER")

def http_refusal(fn, status):
    from fastapi import HTTPException
    try:
        fn()
    except HTTPException as e:
        require(e.status_code == status, "R71_HTTP_STATUS")
    else:
        raise ValueError("R71_HTTP_ALLOWED")

def main():
    root, db, media = offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from backend.services import archive_service as ars
    from backend.services import cycle_preview_retention as prev
    from backend.services import document_preview_token as tok
    from backend import models, schemas
    from backend.routers import templates as routes
    from backend.seed_templates import get_classic_design
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlcipher3 import dbapi2 as cipher
    key = sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        before = sha(db)
        before_media = pair._inventory(media)
        with closing(offline._conn(db,key)) as c:
            check_schema(describe(c))
        # describe installs a metadata-only authorizer for the lifetime of
        # its connection. Keep it intact; open a separate query-only handle
        # to the guarded synthetic DB for the business fixture.
        with closing(offline._conn(db,key)) as c:
            rows = c.execute("SELECT DISTINCT employer_id FROM patients ORDER BY employer_id").fetchall()
            require(len(rows)==2 and all(r[0] is not None for r in rows),"R71_TWO_CABINETS")
            a,b = rows[0][0],rows[1][0]
            candidate = c.execute("SELECT file_path,file_size,file_hash FROM document_archives ORDER BY id LIMIT 1").fetchone()
            require(candidate is not None,"R71_ARCHIVE_FIXTURE")
        mark("EXACT_SCHEMA")
        with TemporaryDirectory(prefix=".r71-",dir=root) as tmp:
            tmp=Path(tmp)
            target=tmp/"media"
            shutil.copytree(media,target)
            path,size,digest=candidate
            rel=archive(target,path,size,digest)
            require((target/rel).read_bytes()==(media/rel).read_bytes(),"R71_ARCHIVE_BYTES")
            mark("ARCHIVE_EXACT")
            require(ars.ArchiveService._resolve_archive_storage_path(None,SimpleNamespace(file_path=path))==media/rel,"R71_PRODUCT_CANONICAL_RESOLVER")
            mark("PRODUCT_CANONICAL_RESOLVER")
            refuse(lambda:archive(target,"legacy/fake.pdf",size,digest),"ARCHIVE_LEGACY");mark("LEGACY_REFUSED")
            refuse(lambda:archive(target,"/etc/fake.pdf",size,digest),"ARCHIVE_LEGACY");mark("ABSOLUTE_REFUSED")
            refuse(lambda:archive(target,"static/documents/../fake.pdf",size,digest),"PAIR_MEDIA_PATH");mark("TRAVERSAL_REFUSED")
            refuse(lambda:archive(target,"static/documents/absent.pdf",size,digest),"ARCHIVE_MISSING");mark("MISSING_REFUSED")
            refuse(lambda:archive(target,path,size,"0"*64),"ARCHIVE_DIGEST");mark("HASH_REFUSED")
            refuse(lambda:archive(target,path,size+1,digest),"ARCHIVE_DIGEST");mark("SIZE_REFUSED")
            alias=target/"alias.pdf"; alias.symlink_to(target/rel)
            refuse(lambda:archive(target,path,size,digest),"PAIR_MEDIA_ALIAS");alias.unlink();mark("SYMLINK_REFUSED")
            # Actual product router functions on real SQLCipher copy, no auth
            # dependency overrides; actor identity loaded from database.
            # Independent positive baseline captured after R3, before later
            # attachment fixtures populate actes. Never delete business rows
            # to manufacture a passing whitelist test.
            baseline=root/"r71-template-baseline.db"
            require(baseline.is_file() and not baseline.is_symlink()
                    and baseline.stat().st_nlink==1,"R71_BASELINE_FILE")
            offline._sidecars(baseline)
            baseline_hash=sha(baseline)
            copy=tmp/"fixture.db";shutil.copyfile(baseline,copy)
            require(sha(copy)==baseline_hash,"R71_BASELINE_COPY")
            require(offline.REVIEWED=={"alembic_version","users","patients",
                    "cabinet_configs","clinical_assets","cephalo_analyses",
                    "panoramic_analyses","document_archives"},"R71_WHITELIST_SCOPE")
            _, clean_rows=offline.inventory(copy,key)
            require(not clean_rows["document_templates"],"R71_TEMPLATE_BASELINE_EMPTY")
            with closing(offline._conn(copy,key)) as c:
                require(c.execute("SELECT DISTINCT employer_id FROM patients ORDER BY employer_id").fetchall()==rows,
                        "R71_BASELINE_OWNERS")
            # Reuse the real product dialect URL and connect policy, changing
            # only the destination to the disposable copy. SQLAlchemy's
            # pysqlcipher dialect sets the key itself; never key twice.
            from backend import database
            from sqlalchemy import event
            from sqlalchemy.pool import NullPool
            require(database.engine.dialect.driver=="pysqlcipher"
                    and database.engine.url.password==key,"R71_PRODUCT_ENGINE")
            def connect():
                return cipher.connect(copy.as_uri()+"?mode=rw",uri=True)
            engine=create_engine(database.engine.url.set(database=str(copy)),
                                 module=cipher,creator=connect,poolclass=NullPool)
            event.listen(engine,"connect",database.set_sqlite_pragma)
            try:
                cfg=schemas.DesignConfig.model_validate(get_classic_design()).model_dump(mode="json")
                design(cfg);plain("<p>R7 SYNTHETIC</p>");mark("TEMPLATE_BOUNDED_PAYLOAD")
                refuse(lambda:plain("<img src='file:///fixture'>"),"HTML_UNQUALIFIED");mark("HTML_EXTERNAL_REFUSED")
                refuse(lambda:plain("<p>{{ patient }}</p>"),"HTML_UNQUALIFIED");mark("HTML_JINJA_UNQUALIFIED")
                refuse(lambda:design({**cfg,"unknown_r71":True}),"DESIGN_UNQUALIFIED");mark("JSON_UNKNOWN_REFUSED")
                refuse(lambda:template(None,False,{a,b}),"TEMPLATE_OWNER");mark("OWNER_MISSING_REFUSED")
                refuse(lambda:template(a,True,{a,b}),"TEMPLATE_OWNER");mark("SYSTEM_OWNER_REFUSED")
                with engine.connect() as conn:
                    require(bool(conn.exec_driver_sql("PRAGMA cipher_version").scalar())
                            and conn.exec_driver_sql("PRAGMA foreign_keys").scalar()==1,
                            "R71_NATIVE_CIPHER_FK")
                    dbfiles=conn.exec_driver_sql("PRAGMA database_list").fetchall()
                    require(any(row[1]=="main" and Path(row[2]).resolve()==copy.resolve()
                                for row in dbfiles),"R71_COPY_ONLY")
                with Session(engine) as s:
                    require(s.get_bind().dialect.driver=="pysqlcipher","R71_SQLCIPHER_DIALECT")
                    ua,ub=s.get(models.User,a),s.get(models.User,b)
                    require(ua.get_employer_id()==a and ub.get_employer_id()==b,"R71_OWNER_BINDING")
                    for name,owner,system in [("r71-a",a,False),("r71-b",b,False),("r71-system",None,True)]:
                        template(owner,system,{a,b})
                        s.add(models.DocumentTemplate(id=name,type=models.DocumentType.ORDONNANCE,
                              style_key="classic",name=name,user_id=owner,is_system=system,is_default=False,
                              body_html="<p>R7 SYNTHETIC</p>",design_config=cfg))
                    s.commit()
                with Session(engine) as s:
                    ua,ub=s.get(models.User,a),s.get(models.User,b)
                    item=routes.get_template("r71-a",db=s,current_user=ua)
                    require(item.body_html=="<p>R7 SYNTHETIC</p>" and item.design_config==cfg,"R71_PAYLOAD_CHANGED")
                    mark("TEMPLATE_PERSISTED")
                    http_refusal(lambda:routes.get_template("r71-a",db=s,current_user=ub),403);mark("TEMPLATE_CROSS_TENANT_READ")
                    http_refusal(lambda:routes.set_default_template("r71-a",db=s,current_user=ub),403);mark("TEMPLATE_CROSS_TENANT_DEFAULT")
                    http_refusal(lambda:routes.delete_template("r71-a",db=s,current_user=ub),403);mark("TEMPLATE_CROSS_TENANT_DELETE")
                    require(routes.get_template("r71-system",db=s,current_user=ub).is_system,"R71_SYSTEM_VISIBLE")
                    mark("TEMPLATE_SYSTEM_VISIBLE")
                    ids={x["id"] for x in routes.list_system_templates(type=None,is_system=False,db=s,current_user=ua)}
                    require("r71-a" in ids and "r71-b" not in ids and "r71-system" not in ids,"R71_LIST_SCOPE")
                    mark("TEMPLATE_LIST_SCOPE")
                # Exact negative: the previously accepted copy now contains
                # only the new templates outside REVIEWED. Check all other
                # row digests unchanged before asserting the specific refusal.
                offline._sidecars(copy)
                _, populated=offline.inventory(copy,key,check_scope=False)
                require(len(populated["document_templates"])==3
                        and all(populated[t]==v for t,v in clean_rows.items()
                                if t!="document_templates"),"R71_ONLY_TEMPLATES_ADDED")
                refuse(lambda:offline.inventory(copy,key),"OFFLINE_UNREVIEWED_POPULATED_TABLE:document_templates")
                offline._sidecars(baseline)
                require(sha(baseline)==baseline_hash,"R71_BASELINE_UNCHANGED")
                mark("WHITELIST_UNCHANGED")
            finally:
                engine.dispose()
            # Preview token and retention are actual product primitives; only
            # disposable synthetic files are swept, no production purge.
            docs=tmp/"preview-docs";docs.mkdir()
            def fixture(complete):
                d=Path(prev.allocate_preview(docs));p=d/"2030"/"01"/"test.pdf"
                p.parent.mkdir(parents=True);p.write_bytes(b"%PDF-1.4 synthetic preview")
                if complete:prev.complete_preview(docs,p,1000)
                return p
            active=fixture(True);ref=fixture(True);incomplete=fixture(False)
            relative=active.relative_to(docs).as_posix()
            token=tok.create_document_preview_token(a,relative,now=1000)
            require(tok.verify_document_preview_token(token,a,relative,now=1001),"R71_TOKEN")
            mark("PREVIEW_TOKEN_VALID")
            require(not tok.verify_document_preview_token(token,b,relative,now=1001),"R71_TOKEN_TENANT")
            mark("PREVIEW_TOKEN_TENANT")
            require(not tok.verify_document_preview_token(token,a,ref.relative_to(docs).as_posix(),now=1001),"R71_TOKEN_PATH")
            mark("PREVIEW_TOKEN_PATH")
            require(not tok.verify_document_preview_token(token,a,relative,now=2000),"R71_TOKEN_EXPIRED")
            mark("PREVIEW_TOKEN_EXPIRED")
            refs={"static/documents/"+ref.relative_to(docs).as_posix()}
            is_ref=lambda p:p in refs
            require(prev.purge_expired_previews(docs,now=1600,is_referenced=is_ref)==0 and active.exists(),"R71_TTL")
            mark("PREVIEW_TTL")
            unknown=active.parent/"unknown.txt";unknown.write_text("synthetic unrelated")
            require(prev.purge_expired_previews(docs,now=2000,is_referenced=is_ref)==1 and not active.exists(),"R71_SWEEP")
            mark("PREVIEW_EXPIRED_FIXTURE")
            require(ref.exists() and incomplete.exists() and unknown.exists(),"R71_RETENTION")
            mark("PREVIEW_REFERENCED_INCOMPLETE_UNKNOWN_PRESERVED")
        offline._sidecars(db)
        require(sha(db)==before and pair._inventory(media)==before_media,"R71_SOURCE_CHANGED")
        mark("SOURCE_UNCHANGED")
    print("J44A71_31_CHECKS_COMPLETE_BOUNDED_NOT_RESTORE",flush=True)

if __name__=="__main__":
    main()
