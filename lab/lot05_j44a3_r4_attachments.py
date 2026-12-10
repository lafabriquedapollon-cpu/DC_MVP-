"""R4: isolated legacy attachments inventory, never a migration or runtime entry point."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory

from lab.lot05_j44a3_r3_photos import require, patient, same_patient, one, PAST
from lab.lot05_j44a_runtime import expected_error
from backend.services import offline_backup_runtime_lab as offline

PREFIX="/api/static/uploads/actes/"
NAME=re.compile(r"acte_([1-9][0-9]{0,18})_([0-9]{1,18})_([A-Za-z0-9][A-Za-z0-9_.-]{0,160})\Z",re.ASCII)
RESERVED={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}


def locator(value,aid):
    require(isinstance(value,str) and value.startswith(PREFIX),"LEGACY_URL")
    name=value[len(PREFIX):]
    match=NAME.fullmatch(name)
    require(match is not None and ".." not in name and not name.endswith("."),"LEGACY_FILENAME")
    require(match.group(3).split(".")[0].upper() not in RESERVED,"LEGACY_FILENAME")
    require(int(match.group(1))==aid,"LEGACY_ACT_BINDING")
    return name


def plan(c):
    require(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY_REQUIRED")
    result={}
    folded=set()
    for aid,pid,practitioner,doc,raw in c.execute("SELECT id,patient_id,praticien_id,document_archive_id,attachments FROM actes ORDER BY id"):
        tenant=patient(c,pid)
        emp,=one(c,"SELECT employer_id FROM users WHERE id=?",(practitioner,),"LEGACY_PRACTITIONER_MISSING")
        require((emp or practitioner)==tenant,"LEGACY_PRACTITIONER_TENANT")
        if doc is not None:
            same_patient(c,"document_archives",doc,pid)
        try:
            values=json.loads(raw) if raw is not None else None
        except (TypeError,ValueError):
            raise ValueError("A3_LEGACY_JSON") from None
        if values is None:
            continue
        require(isinstance(values,list) and len(values)<=1000,"LEGACY_JSON_SHAPE")
        for value in values:
            name=locator(value,aid)
            require(name.casefold() not in folded,"LEGACY_DUPLICATE_OR_ALIAS")
            folded.add(name.casefold())
            result[name]=(tenant,pid,aid)
            require(len(result)<=10000,"LEGACY_LIMIT")
    return result


def verify_fixture(c,root,legacy):
    # Explicit isolated fixture only. No fallback to bundle or arbitrary path.
    guarded,_,_=offline.guard()
    require(root==guarded and legacy.parent==root and legacy.name=="legacy-actes-fixture","LEGACY_ROOT_SCOPE")
    expected=plan(c)
    require(not legacy.is_symlink() and legacy.is_dir(),"LEGACY_ROOT")
    fd=os.open(legacy,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        require(stat.S_IMODE(os.fstat(fd).st_mode)==0o700,"LEGACY_ROOT_MODE")
        names=os.listdir(fd)
        require(len(names)<=10000,"LEGACY_LIMIT")
        require(len({n.casefold() for n in names})==len(names),"LEGACY_DISK_ALIAS")
        require(set(names)==set(expected),"LEGACY_DISK_SET")
        total=0
        result={}
        for name,binding in expected.items():
            st=os.stat(name,dir_fd=fd,follow_symlinks=False)
            require(stat.S_ISREG(st.st_mode) and st.st_nlink==1,"LEGACY_NONREGULAR")
            require(0<st.st_size<=16*1024*1024,"LEGACY_FILE_SIZE")
            file_fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
            with os.fdopen(file_fd,"rb") as handle:
                before=os.fstat(handle.fileno())
                require((before.st_dev,before.st_ino,before.st_size,before.st_nlink)==(st.st_dev,st.st_ino,st.st_size,1) and stat.S_ISREG(before.st_mode),"LEGACY_FILE_CHANGED")
                content=handle.read(16*1024*1024+1)
                after=os.fstat(handle.fileno())
                require(len(content)==before.st_size and (before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_size,after.st_mtime_ns,after.st_ctime_ns),"LEGACY_FILE_CHANGED")
            total+=len(content)
            require(total<=64*1024*1024,"LEGACY_TOTAL_LIMIT")
            result[name]={"binding":binding,"size":len(content),"sha256":hashlib.sha256(content).hexdigest()}
        require(set(os.listdir(fd))==set(expected),"LEGACY_DISK_CHANGED")
        return result
    finally:
        os.close(fd)


def mark(label):
    print("J44A4_"+label+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from sqlcipher3 import dbapi2 as sqlcipher
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            pts=c.execute("SELECT employer_id,id FROM patients ORDER BY id").fetchall()
            require(len(pts)==2,"LEGACY_FIXTURE_PATIENTS")
            (tenant,pid),(other,otherpid)=pts
            require(tenant!=other and pid!=otherpid,"LEGACY_FIXTURE_ISOLATION")
            doc,=c.execute("SELECT id FROM document_archives").fetchone()
            require(plan(c)=={},"LEGACY_BASE_EMPTY")
        offline._sidecars(db)
        original=pair.archive._sha256(db)
        original_refs=offline.references(db,media,key)
        offline._sidecars(db)
        mark("BASE_EMPTY")
        name="acte_901_1893456000_fixture.pdf"
        url=PREFIX+name
        def row(aid,owner,p,values,archive=None):
            raw=json.dumps(values) if values is not None else None
            return ("INSERT INTO actes(id,patient_id,praticien_id,type_acte,libelle,montant,date_debut,statut_paiement,is_accounted,is_collected,attachments,document_archive_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(aid,p,owner,"SOIN","SYNTHETIC",0,PAST,"EN_ATTENTE",0,0,raw,archive))
        def attach(value):
            return [row(901,tenant,pid,value)]
        def write(path,actions):
            with closing(sqlcipher.connect(path.as_uri()+"?mode=rw",uri=True)) as c:
                c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                c.execute("PRAGMA foreign_keys=OFF")
                for sql,args in actions:
                    c.execute(sql,args)
                c.commit()
        def case(label,actions,error=None,count=0):
            with TemporaryDirectory(prefix=".a4-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,actions)
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                with closing(offline._conn(copy,key)) as c:
                    if error:
                        expected_error(lambda:plan(c),"A3_"+error)
                    else:
                        actual=plan(c)
                        require(len(actual)==count and all(v==(tenant,pid,901) for v in actual.values()),"LEGACY_PLAN_ORACLE")
                offline._sidecars(copy)
                require(pair.archive._sha256(copy)==fingerprint,"FIXTURE_MUTATED")
                mark(label)
        case("NULL_ATTACHMENTS",attach(None))
        case("EMPTY_ATTACHMENTS",attach([]))
        case("EXACT_ATTACHMENT",attach([url]),count=1)
        case("TWO_EXACT_ATTACHMENTS",attach([url,PREFIX+"acte_901_1893456000_other.png"]),count=2)
        case("JSON_OBJECT",attach({"url":url}),"LEGACY_JSON_SHAPE")
        case("JSON_SCALAR",attach(url),"LEGACY_JSON_SHAPE")
        case("JSON_INVALID",attach([])+[("UPDATE actes SET attachments='['",())],"LEGACY_JSON")
        case("NON_STRING",attach([123]),"LEGACY_URL")
        case("ABSOLUTE_URL",attach(["https://example.invalid"+url]),"LEGACY_URL")
        case("ABSOLUTE_PATH",attach(["/tmp/"+name]),"LEGACY_URL")
        case("OTHER_ROUTE",attach(["/static/uploads/actes/"+name]),"LEGACY_URL")
        case("TRAVERSAL",attach([PREFIX+"../"+name]),"LEGACY_FILENAME")
        case("ENCODED_TRAVERSAL",attach([PREFIX+"%2e%2e%2f"+name]),"LEGACY_FILENAME")
        case("WINDOWS_SEPARATOR",attach([PREFIX+"acte_901_1893456000_x\\y.pdf"]),"LEGACY_FILENAME")
        case("QUERY_STRING",attach([url+"?x=1"]),"LEGACY_FILENAME")
        case("FRAGMENT",attach([url+"#x"]),"LEGACY_FILENAME")
        case("ADS",attach([url+":stream"]),"LEGACY_FILENAME")
        case("TRAILING_DOT",attach([url+"."]),"LEGACY_FILENAME")
        case("RESERVED_LEAF",attach([PREFIX+"acte_901_1893456000_CON.pdf"]),"LEGACY_FILENAME")
        case("DUPLICATE",attach([url,url]),"LEGACY_DUPLICATE_OR_ALIAS")
        case("CASE_ALIAS",attach([url,PREFIX+name.replace("fixture","FIXTURE")]),"LEGACY_DUPLICATE_OR_ALIAS")
        case("WRONG_ACT_PREFIX",attach([PREFIX+"acte_902_1893456000_fixture.pdf"]),"LEGACY_ACT_BINDING")
        case("CROSS_PATIENT_REFERENCE",attach([url])+[row(902,other,otherpid,[url])],"LEGACY_ACT_BINDING")
        case("CROSS_TENANT_PRACTITIONER",[row(901,other,pid,[url])],"LEGACY_PRACTITIONER_TENANT")
        case("MISSING_PATIENT",[row(901,tenant,999999,[url])],"PATIENT_MISSING")
        case("WRONG_DOCUMENT_PATIENT",[row(901,other,otherpid,[url],doc)],"RESOURCE_PATIENT")
        legacy=root/"legacy-actes-fixture"
        sentinel=b"%PDF-1.4\n% SYNTHETIC LEGACY FIXTURE\n"
        def physical(label,setup,err=None):
            with TemporaryDirectory(prefix=".a4-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,attach([url]))
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                legacy.mkdir(mode=0o700)
                try:
                    setup(legacy)
                    with closing(offline._conn(copy,key)) as c:
                        if err:
                            expected_error(lambda:verify_fixture(c,root,legacy),"A3_"+err)
                        else:
                            actual=verify_fixture(c,root,legacy)
                            require(actual=={name:{"binding":(tenant,pid,901),"size":len(sentinel),"sha256":hashlib.sha256(sentinel).hexdigest()}},"LEGACY_MANIFEST_ORACLE")
                    offline._sidecars(copy)
                    require(pair.archive._sha256(copy)==fingerprint,"FIXTURE_MUTATED")
                    mark(label)
                finally:
                    shutil.rmtree(legacy)
        def good(p):
            (p/name).write_bytes(sentinel)
        physical("PRIVATE_ROOT_MANIFEST",good)
        physical("MISSING_FILE",lambda p:None,"LEGACY_DISK_SET")
        physical("UNREFERENCED_FILE",lambda p:(good(p),(p/"other.pdf").write_bytes(sentinel)),"LEGACY_DISK_SET")
        physical("DISK_CASE_ALIAS",lambda p:(good(p),(p/name.replace("fixture","FIXTURE")).write_bytes(sentinel)),"LEGACY_DISK_ALIAS")
        physical("SYMLINK_FILE",lambda p:(p/name).symlink_to(media/"documents/fake.pdf"),"LEGACY_NONREGULAR")
        physical("HARDLINK_FILE",lambda p:os.link(media/"documents/fake.pdf",p/name),"LEGACY_NONREGULAR")
        physical("DIRECTORY_FILE",lambda p:(p/name).mkdir(),"LEGACY_NONREGULAR")
        physical("FIFO_FILE",lambda p:os.mkfifo(p/name),"LEGACY_NONREGULAR")
        physical("EMPTY_FILE",lambda p:(p/name).touch(),"LEGACY_FILE_SIZE")
        physical("OVERSIZE_FILE",lambda p:(p/name).write_bytes(b"x"*(16*1024*1024+1)),"LEGACY_FILE_SIZE")
        physical("ROOT_PERMISSIONS",lambda p:(good(p),p.chmod(0o755)),"LEGACY_ROOT_MODE")
        with TemporaryDirectory(prefix=".a4-fixture-",dir=root) as tmp:
            copy=Path(tmp)/"fixture.db"
            shutil.copyfile(db,copy)
            write(copy,attach([url]))
            offline._sidecars(copy)
            with closing(offline._conn(copy,key)) as c:
                expected_error(lambda:verify_fixture(c,root,media),"A3_LEGACY_ROOT_SCOPE")
            mark("OUTSIDE_ROOT_REFUSED")
            expected_error(lambda:offline.inventory(copy,key),"OFFLINE_UNREVIEWED_POPULATED_TABLE:actes")
            mark("POPULATED_ACTS_RESTORE_REFUSED")
        require(offline.references(db,media,key)==original_refs,"SOURCE_MEDIA_CHANGED")
        offline._sidecars(db)
        require(pair.archive._sha256(db)==original,"SOURCE_DB_CHANGED")
        mark("SOURCE_DB_MEDIA_UNCHANGED")
    print("J44A4_41_CHECKS_COMPLETE_NOT_RESTORE_QUALIFICATION",flush=True)


if __name__=="__main__":
    main()
