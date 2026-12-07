"""Bounded 23-table admission candidate, evidence-only LAB.
Called only inside the existing guarded, locked synthetic cohort campaign.
No backup entrypoint, identity activation, or change to REVIEWED.
Unknown variants remain HOLD; this is not a full clinical/financial/IAM contract.
"""
from contextlib import closing
import json
from pathlib import Path
import shutil

from backend.services import offline_backup_runtime_lab as offline

CASES = (
    ("ACT_OWNER", "UPDATE actes SET praticien_id=(SELECT employer_id FROM patients ORDER BY id DESC LIMIT 1)", "ACT_OWNER"),
    ("ACT_TYPE", "UPDATE actes SET type_acte='UNKNOWN'", "ACT_STATE"),
    ("ACT_FINANCE", "UPDATE actes SET montant=1", "ACT_STATE"),
    ("ACT_ATTACHMENTS", "UPDATE actes SET attachments='[{}]'", "ACT_ATTACHMENTS"),
    ("TEMPLATE_STYLE", "UPDATE document_templates SET style_key='UNKNOWN'", "TEMPLATE_STATE"),
    ("TEMPLATE_HTML", "UPDATE document_templates SET body_html='<img src=x>'", "HTML_UNQUALIFIED"),
    ("TEMPLATE_JSON", "UPDATE document_templates SET design_config='{}'", "DESIGN_UNQUALIFIED"),
    ("DOCUMENT_JSON", "UPDATE document_archives SET clinical_data='{\"unknown\":1}'", "DOCUMENT_JSON"),
    ("DOCUMENT_DUPLICATE_JSON", "UPDATE document_archives SET clinical_data='{\"cephalo_analysis_id\":1,\"cephalo_analysis_id\":1}'", "JSON_DUPLICATE"),
    ("CASE_STATE", "UPDATE ortho_cases SET lifecycle_status='INTERRUPTED'", "CASE_STATE"),
    ("TIMEPOINT_BINDING", "UPDATE ortho_timepoints SET employer_id=(SELECT employer_id FROM patients ORDER BY id DESC LIMIT 1)", "TIMEPOINT_BINDING"),
    ("IDENTITY_PROVIDER", "UPDATE patient_companion_identities SET provider='UNKNOWN'", "IDENTITY_STATE"),
    ("ACCESS_RELATION", "UPDATE patient_companion_accesses SET relationship_type='UNKNOWN'", "ACCESS_STATE"),
    ("SHARE_BINDING", "UPDATE patient_companion_share_grants SET employer_id=(SELECT employer_id FROM patients ORDER BY id DESC LIMIT 1)", "SHARE_BINDING"),
)
MARKS = tuple(label for label,_,_ in CASES)+("SOURCE_READ_ONLY","RESTORED_READ_ONLY","NO_EFFECT_AUTHORITY")
TERMINAL = "J44ADMIT_17_CHECKS_COMPLETE_CANDIDATE_ONLY"

def need(ok, reason):
    if not ok:
        raise ValueError(reason)

def unique_pairs(pairs):
    result={}
    for k,v in pairs:
        need(k not in result,"JSON_DUPLICATE")
        result[k]=v
    return result

def bad_constant(value):
    raise ValueError("JSON_CONSTANT")

def strict_json(raw):
    need(isinstance(raw,str) and len(raw)<=65536,"JSON_BOUND")
    return json.loads(raw,object_pairs_hook=unique_pairs,parse_constant=bad_constant)

def contract(c, now):
    """Only supported state subset; never a grant of effect authority."""
    from lab.lot05_j44a3_r71_documents import plain,design,template
    from lab.lot05_j44a3_r3_photos import timestamp
    need(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY")
    for pid,doctor,kind,amount,pay,accounted,collected,attachments,doc,cat in c.execute(
        "SELECT patient_id,praticien_id,type_acte,montant,statut_paiement,is_accounted,is_collected,attachments,document_archive_id,catalog_act_id FROM actes"):
        owner=c.execute("SELECT employer_id FROM patients WHERE id=?",(pid,)).fetchone()
        # Conservative owner-only subset, not employee authorization.
        need(owner==(doctor,),"ACT_OWNER")
        need((kind,pay,accounted,collected)==("SOIN","EN_ATTENTE",0,0) and type(amount) in (int,float) and amount==0,"ACT_STATE")
        need(strict_json(attachments)==[],"ACT_ATTACHMENTS")
        need(c.execute("SELECT patient_id FROM document_archives WHERE id=?",(doc,)).fetchone()==(pid,),"ACT_DOCUMENT")
        need(c.execute("SELECT c.id FROM catalog_acts c JOIN specialties s ON s.id=c.specialty_id WHERE c.id=? AND c.is_active=1 AND c.base_price=0",(cat,)).fetchone()==(cat,),"ACT_CATALOG")
    for owner,system,default,kind,style,html,raw in c.execute(
        "SELECT user_id,is_system,is_default,type,style_key,body_html,design_config FROM document_templates"):
        need((system,default,kind,style)==(0,0,"ORDONNANCE","classic"),"TEMPLATE_STATE")
        users={r[0] for r in c.execute("SELECT id FROM users")}
        template(owner,bool(system),users)
        plain(html)
        design(strict_json(raw))
    for aid,raw in c.execute("SELECT analysis_id,clinical_data FROM document_archives"):
        if raw is not None:
            obj=strict_json(raw)
            need(type(obj) is dict and set(obj)=={"cephalo_analysis_id"} and type(obj["cephalo_analysis_id"]) is int and obj["cephalo_analysis_id"]==aid,"DOCUMENT_JSON")
    for owner,pid,state in c.execute("SELECT employer_id,patient_id,lifecycle_status FROM ortho_cases"):
        need(state=="ACTIVE","CASE_STATE")
        need(c.execute("SELECT employer_id FROM patients WHERE id=?",(pid,)).fetchone()==(owner,),"CASE_BINDING")
    for case,owner,pid,ordinal in c.execute("SELECT ortho_case_id,employer_id,patient_id,ordinal FROM ortho_timepoints"):
        need(c.execute("SELECT employer_id,patient_id FROM ortho_cases WHERE id=?",(case,)).fetchone()==(owner,pid),"TIMEPOINT_BINDING")
        need(type(ordinal) is int and ordinal>=0,"TIMEPOINT_ORDINAL")
    for provider,created,revoked in c.execute("SELECT provider,created_at,revoked_at FROM patient_companion_identities"):
        need(provider=="firebase" and timestamp(created)<=now and revoked is None,"IDENTITY_STATE")
    for identity,owner,pid,relation,created,revoked in c.execute("SELECT identity_id,employer_id,patient_id,relationship_type,created_at,revoked_at FROM patient_companion_accesses"):
        need(relation=="SELF" and revoked is None,"ACCESS_STATE")
        need(c.execute("SELECT employer_id FROM patients WHERE id=?",(pid,)).fetchone()==(owner,),"ACCESS_BINDING")
        row=c.execute("SELECT created_at FROM patient_companion_identities WHERE id=?",(identity,)).fetchone()
        need(row is not None and timestamp(row[0])<=timestamp(created)<=now,"ACCESS_TIME")
    for owner,pid,kind,doc,created,revoked in c.execute("SELECT employer_id,patient_id,resource_type,resource_id,created_at,revoked_at FROM patient_companion_share_grants"):
        need(kind=="document" and revoked is None and timestamp(created)<=now,"SHARE_STATE")
        need(c.execute("SELECT employer_id FROM patients WHERE id=?",(pid,)).fetchone()==(owner,) and c.execute("SELECT patient_id FROM document_archives WHERE id=?",(doc,)).fetchone()==(pid,),"SHARE_BINDING")
    return {"status":"COHORT_CANDIDATE_ONLY","identity_activation":False,"cabinet_backup_verified":False}

def mark(label):
    print("J44ADMIT_"+label+"_PASS",flush=True)

def verify(path,key,now):
    from backend.services import backup_pair_lab as pair
    offline._sidecars(path)
    before=pair.archive._sha256(path)
    with closing(offline._conn(path,key)) as c:
        result=contract(c,now)
    offline._sidecars(path)
    need(pair.archive._sha256(path)==before,"SOURCE_MUTATED")
    return result

def negatives(root,path,key,now):
    from backend.services import backup_pair_lab as pair
    from sqlcipher3 import dbapi2 as cipher
    before=pair.archive._sha256(path)
    for label,sql,reason in CASES:
        with pair._scratch_directory(prefix=".admit-negative-",dir=root) as tmp:
            copy=Path(tmp)/"candidate.db"
            shutil.copyfile(path,copy)
            with closing(cipher.connect(copy.as_uri()+"?mode=rw",uri=True)) as c:
                c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                c.execute("PRAGMA foreign_keys=ON")
                if label=="CASE_STATE":
                    # Distinguish native CHECK protection from candidate scope.
                    # UNKNOWN is invalid in SQL; INTERRUPTED is valid SQL but
                    # outside this intentionally ACTIVE-only LAB contract.
                    need(c.execute("PRAGMA ignore_check_constraints").fetchone()==(0,),"CHECK_DISABLED")
                    try:
                        c.execute("UPDATE ortho_cases SET lifecycle_status='UNKNOWN'")
                    except cipher.IntegrityError as exc:
                        need("ck_ortho_cases_lifecycle_status" in str(exc),"CASE_CHECK_REASON")
                        c.rollback()
                    else:
                        raise AssertionError("CASE_CHECK_ALLOWED")
                    need(c.execute("SELECT lifecycle_status FROM ortho_cases").fetchall()==[("ACTIVE",)],"CASE_CHECK_MUTATED")
                need(c.execute(sql).rowcount==1,"NEGATIVE_FIXTURE")
                c.commit()
                need(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"NEGATIVE_INTEGRITY")
                need(c.execute("PRAGMA foreign_key_check").fetchone() is None,"NEGATIVE_FK")
            offline._sidecars(copy)
            h=pair.archive._sha256(copy)
            try:
                verify(copy,key,now)
            except ValueError as exc:
                need(str(exc)==reason,"NEGATIVE_WRONG_REASON_"+label)
            else:
                raise AssertionError("NEGATIVE_ALLOWED_"+label)
            offline._sidecars(copy)
            need(pair.archive._sha256(copy)==h,"NEGATIVE_MUTATED")
            mark(label)
    need(pair.archive._sha256(path)==before,"NEGATIVE_SOURCE_MUTATED")
