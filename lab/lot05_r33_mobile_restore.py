"""R33 mobile signed-devis bounded reference witness and independent recovery.

CI only; no admission, apply or boot. Narrow shape: single-item or bounded
item-only quote, canonical files, normalized embedded PNG, preserved source.
Unknown clinical JSON and historical signatures retain HOLD.
"""
import base64,hashlib,json,math,os,re,secrets,shutil,sys
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path

FLAG="DC_R33_MOBILE_RESTORE_LAB"
ATTACHMENT="dc-patient-signature.png"

def need(ok,reason):
    if not ok:
        raise ValueError("R33_MOBILE_"+reason)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def scope(media):
    root=Path(os.environ["DC_LAB_ROOT"])
    need(os.environ.get(FLAG)=="1" and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal" and not getattr(sys,"frozen",False)
         and os.environ.get("DC_R28_PRESERVATION_LAB")=="1"
         and os.environ.get("DC_R30_REFERENCES_LAB")=="1"
         and os.environ.get("DC_R30B_DOCUMENT_CONTEXT_LAB")=="1"
         and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.resolve(strict=True)==root and root in media.parents
         and media.resolve(strict=True)==media,"GUARD")

def verify_devis(c,media,files):
    from lab.lot05_j44full_admission import strict_json
    from backend.services import backup_pair_lab as pair
    from backend.services.patient_signature_png import validate_patient_signature_png
    import fitz
    scope(media)
    need(c.execute("PRAGMA query_only").fetchone()==(1,),"READ_ONLY")
    rows={}
    for row in c.execute("SELECT id,patient_id,document_group_id,version_number,is_latest_version,status,file_path,file_hash,file_size,clinical_data,analysis_id,uploaded_by_id FROM document_archives WHERE document_type='DEVIS'"):
        need(len(rows)<1000,"ROW_LIMIT")
        ident,pid,group,version,latest,status,path,digest,size,raw,analysis,actor=row
        need(type(ident) is int and ident>0 and type(version) is int and version>0
             and isinstance(group,str) and bool(group) and latest in (0,1)
             and status in ("ACTIF","SUPPRIME") and analysis is None,"ROW")
        need(isinstance(path,str) and path.startswith("static/archives/"),"PATH")
        rel=pair._safe_name(path.removeprefix("static/"))
        need(type(size) is int and 0<size<=20*1024*1024 and isinstance(digest,str)
             and re.fullmatch(r"[a-f0-9]{64}",digest) and files.get(rel)==[size,digest],"FILE")
        obj=strict_json(raw)
        need(type(obj) is dict and set(obj) in ({"items"},{"items","signed","patient_signature_v1"}),"JSON")
        items=obj["items"]
        need(type(items) is list and 0<len(items)<=128,"ITEMS")
        for item in items:
            need(type(item) is dict and set(item)=={"acte","dent","prix_unitaire"},"ITEM")
            need(isinstance(item["acte"],str) and 0<len(item["acte"])<=256
                 and not any(ord(ch)<32 or ch in "<>:/"+chr(92) for ch in item["acte"])
                 and isinstance(item["dent"],str) and re.fullmatch(r"(?:[1-4][1-8]|[5-8][1-5]|-)",item["dent"])
                 and type(item["prix_unitaire"]) in (int,float) and math.isfinite(item["prix_unitaire"])
                 and 0<=item["prix_unitaire"]<=1000000,"ITEM_VALUE")
        rows[ident]=(row,obj,rel)
    seen=set()
    for ident,(row,obj,rel) in rows.items():
        if "patient_signature_v1" not in obj:
            continue
        _,pid,group,version,latest,status,path,digest,size,raw,analysis,actor=row
        proof=obj["patient_signature_v1"]
        need(obj["signed"] is True and type(proof) is dict and set(proof)=={
             "source_archive_id","source_sha256","source_size","recorded_by_user_id","recorded_at","png_sha256"},"PROOF")
        source_id=proof["source_archive_id"]
        need(type(source_id) is int and source_id in rows and source_id not in seen and source_id!=ident,"SOURCE_ID")
        seen.add(source_id)
        sr,sd,srel=rows[source_id]
        need(sr[1:3]==(pid,group) and sr[3]<version and sr[4]==0 and "patient_signature_v1" not in sd
             and sd["items"]==obj["items"] and sr[7]==proof["source_sha256"]
             and sr[8]==proof["source_size"] and type(proof["source_size"]) is int,"SOURCE_BINDING")
        need(type(actor) is int and type(proof["recorded_by_user_id"]) is int and actor==proof["recorded_by_user_id"],"ACTOR")
        tenant=c.execute("SELECT employer_id FROM patients WHERE id=?",(pid,)).fetchone()
        owner=c.execute("SELECT id,employer_id FROM users WHERE id=?",(actor,)).fetchone()
        need(tenant is not None and owner is not None and (owner[1] if owner[1] is not None else owner[0])==tenant[0],"TENANT")
        when=datetime.fromisoformat(proof["recorded_at"])
        need(when.tzinfo is not None and when.utcoffset().total_seconds()==0 and when<=datetime.now(timezone.utc),"TIME")
        need(c.execute("SELECT count(*) FROM audit_logs WHERE action='MOBILE_PATIENT_SIGNATURE_RECORDED' AND resource_id=? AND user_id=? AND employer_id=?",(str(source_id),actor,tenant[0])).fetchone()==(1,),"AUDIT")
        # Both canonical files must match SQL and authenticated inventory.
        original=(media/srel).read_bytes()
        signed=(media/rel).read_bytes()
        need(len(original)==sr[8] and sha(original)==sr[7] and len(signed)==size and sha(signed)==digest,"BYTES")
        mirrors=[v for k,v in files.items() if k.startswith("documents/") and k.rsplit("/",1)[-1]==Path(rel).name]
        need(mirrors==[[size,digest]],"MIRROR")
        with fitz.open(stream=original,filetype="pdf") as a,fitz.open(stream=signed,filetype="pdf") as b:
            need(not a.is_repaired and not b.is_repaired and not a.is_encrypted and not b.is_encrypted
                 and 0<a.page_count<=128 and b.page_count==a.page_count+1
                 and ATTACHMENT not in a.embfile_names() and b.embfile_names().count(ATTACHMENT)==1,"PDF")
            for idx in range(a.page_count):
                p,q=a[idx],b[idx]
                need(p.rect==q.rect and 0<p.rect.width<=2000 and 0<p.rect.height<=2000
                     and p.get_pixmap().samples==q.get_pixmap().samples,"ORIGINAL_RENDER")
            png=b.embfile_get(ATTACHMENT)
            need(0<len(png)<=2*1024*1024 and sha(png)==proof["png_sha256"]
                 and sr[7] in b[-1].get_text() and bool(b[-1].get_images()),"SIGNATURE")
            validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(png).decode("ascii"))
    return {"b.mobile_devis":len(rows),"b.mobile_signed":len(seen)}

def target(transfer,receipt,code):
    from lab.lot05_r22_iam import network_guard,sha as file_sha
    root=Path(os.environ["DC_LAB_ROOT"])
    need(root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) and root.resolve(strict=True)==root
         and root.name.startswith(("dc-j41-r22-r28-r30-c-final-target-","dc-j41-win-r22-r28-r30-c-final-target-"))
         and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal","TARGET_GUARD")
    attempts=network_guard()
    data=root/"data"
    need(not any(os.environ.get(n) for n in ("SECRET_KEY","CABINET_MASTER_KEY_HEX","SQLCIPHER_KEY_HEX","MOBILE_PAIRING_KEY_HEX"))
         and not any(data.iterdir()) and not (root/"fresh-rehearsal.db").exists(),"TARGET_EMPTY")
    from backend.services import backup_pair_lab as pair,backup_recovery_lab as recovery,offline_backup_runtime_lab as offline
    from lab.lot05_r30_reference_contract import references
    from lab.lot05_j44full_windows_envelope import digest
    from lab.lot05_j44full_iam_persistent_lock import create_marker
    args={k:receipt[k] for k in ("cabinet_id","pair_id","pair_sha256")}
    try:
        recovery.open_envelope(transfer,**args,recovery_code=secrets.token_hex(32))
    except ValueError as exc:
        need(str(exc)=="RECOVERY_AUTHENTICATION","WRONG_CODE")
    else:
        need(False,"WRONG_CODE_ACCEPTED")
    material=recovery.open_envelope(transfer,**args,recovery_code=code)
    (data/"media").mkdir()
    (data/"backups").mkdir()
    local=data/"backups"/("pair-"+args["pair_id"]+".zip")
    shutil.copyfile(transfer/local.name,local)
    with os.fdopen(os.open(data/"backup.key",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(material.backup_key)
        f.flush()
        os.fsync(f.fileno())
    os.environ["CABINET_MASTER_KEY_HEX"]=material.master_hex
    os.environ.update(DC_R28_PRESERVATION_LAB="1",DC_R30_REFERENCES_LAB="1",DC_R30B_DOCUMENT_CONTEXT_LAB="1",DC_R33_MOBILE_RESTORE_LAB="1")
    key=material.sqlcipher_passphrase
    manifest=pair.verify_pair(root,cabinet_id=args["cabinet_id"],pair_id=args["pair_id"],passphrase=key)
    with pair._scratch_directory(prefix=".r33-mobile-readback-",dir=root) as tmp:
        scratch=Path(tmp)
        pair._unpack(local,scratch)
        q=scratch/"dc-restore-quarantine"
        q.mkdir()
        create_marker(q)
        restored=q/"restored.db"
        restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
        recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
        schema,rows=offline.inventory(restored,key,check_scope=False)
        refs,files=references(restored,recovered,key)
        need(refs["b.mobile_devis"]==2 and refs["b.mobile_signed"]==1 and digest([schema,rows,refs,files])==receipt["oracle"]
             and file_sha(restored)==manifest["snapshot_sha256"] and file_sha(local)==args["pair_sha256"],"TARGET_ORACLE")
        # Wrong source binding, even with intact PDF bytes, must fail closed.
        with closing(pair._open_db(restored,key)) as db:
            db.execute("UPDATE document_archives SET clinical_data=json_set(clinical_data,'$.patient_signature_v1.source_archive_id',id) WHERE json_extract(clinical_data,'$.signed')=1")
            db.commit()
        try:
            references(restored,recovered,key)
        except ValueError as exc:
            need(str(exc)=="R33_MOBILE_SOURCE_ID","TARGET_BAD_BINDING")
        else:
            need(False,"TARGET_BAD_BINDING_ACCEPTED")
    need(not attempts,"TARGET_NETWORK")
    print("R33_ARCHIVE_MOBILE_INDEPENDENT_RECOVERY_PASS",flush=True)

if __name__=="__main__":
    try:
        payload=json.load(sys.stdin)
        target(Path(sys.argv[1]),payload["receipt"],payload["code"])
    except BaseException as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            n=Path(frame.filename).name
            if re.fullmatch(r"[a-z_0-9]+\.py",n): print("R33_ARCHIVE_SAFE_FRAME "+n+" "+str(frame.lineno),file=sys.stderr,flush=True)
        print("R33_ARCHIVE_SAFE_ERROR "+type(exc).__name__,file=sys.stderr,flush=True)
        if re.fullmatch(r"R33_MOBILE_[A-Z_]+",str(exc)): print("R33_ARCHIVE_SAFE_REASON "+str(exc),file=sys.stderr,flush=True)
        sys.exit(1)
