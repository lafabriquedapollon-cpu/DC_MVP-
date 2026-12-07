"""23-table candidate cohort: native encrypted LAB roundtrip, not admission.
Uses the existing positive semantic fixture under the existing exclusive lock.
No runtime startup, remote identity activation, policy change or whitelist bypass
in the offline entrypoint. The low-level pair engine is tested directly on a copy.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from backend.services import offline_backup_runtime_lab as offline


def require(ok, label):
    if not ok:
        raise AssertionError("COHORT_"+label)


def mark(label):
    print("J44COHORT_"+label+"_PASS",flush=True)


def campaign(root,db,media,key,actions,tenant,pid,doc,files,validator,now,stamp,*,r20_only=False):
    if r20_only:
        require(os.name=='nt' and os.environ.get('GITHUB_ACTIONS')=='true','R20_TARGETED_WINDOWS_ONLY')
    from backend.services import backup_pair_lab as pair
    from lab.lot05_j44full_families import FAMILIES
    from lab.lot05_j44a3_r4_attachments import plan
    from lab.lot05_j44a3_r71_documents import plain,design,template
    from backend.seed_templates import get_classic_design
    from backend import schemas
    from sqlcipher3 import dbapi2 as cipher

    if os.name=="nt":
        from backend.services import windows_pair_acl_lab as acl
        from backend.core.runtime_safety import is_explicitly_isolated
        require(acl._root(root)==root and str(root)==os.environ.get("DC_LAB_ROOT")
                and db==root/"fresh-rehearsal.db" and media==root/"rehearsal-media"
                and os.environ.get("DATABASE_URL")==f"sqlite:///{db}"
                and os.environ.get("MEDIA_ROOT")==str(media)
                and os.environ.get("DIGITALCROWN_USER_DATA_DIR")==str(root/"data")
                and os.environ.get("DIGITALCROWN_RUNTIME_DIR")==str(root/"runtime")
                and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
                and is_explicitly_isolated(os.environ["DATABASE_URL"]),"WIN_GUARD")
        acl.assert_private_tree(root)
    else:
        require(offline.guard()==(root,db,media),"GUARD")
    offline._sidecars(db)
    before=pair.archive._sha256(db)
    expected=set(FAMILIES["A"]+FAMILIES["B"]+FAMILIES["C"])|{
        "catalog_acts","specialties","ortho_cases","ortho_timepoints",
        "patient_companion_accesses","patient_companion_identities"}
    require(len(expected)==23 and offline.REVIEWED==set(FAMILIES["A"]),"SCOPE")
    cfg=schemas.DesignConfig.model_validate(get_classic_design()).model_dump(mode="json")
    extras=[
        ("INSERT INTO specialties(id,name) VALUES (?,?)",(901,"SYNTHETIC COHORT")),
        ("INSERT INTO catalog_acts(id,specialty_id,name,code,base_price,is_active) VALUES (?,?,?,?,?,?)",
         (901,901,"SYNTHETIC ACT","COHORT-SYNTHETIC",0,1)),
        ("INSERT INTO actes(id,patient_id,praticien_id,type_acte,libelle,montant,date_debut,statut_paiement,is_accounted,is_collected,attachments,document_archive_id,catalog_act_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (901,pid,tenant,"SOIN","SYNTHETIC",0,stamp,"EN_ATTENTE",0,0,"[]",doc,901)),
        ("INSERT INTO document_templates(id,type,style_key,name,user_id,is_system,is_default,body_html,design_config,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
         ("cohort-template","ORDONNANCE","classic","SYNTHETIC",tenant,0,0,"<p>Synthetic</p>",json.dumps(cfg),stamp,stamp)),
    ]
    data=root/"data"
    stage=data/"cabinet.db"
    stage_media=data/"media"
    backups=data/"backups"
    keypath=data/"backup.key"
    require(not any(os.path.lexists(p) for p in (stage,stage_media,backups,keypath)),"STAGING_NOT_EMPTY")

    def inspect(path,media_root):
        refs,actual=offline.references(path,media_root,key)
        require(actual==files,"MEDIA")
        with closing(offline._conn(path,key)) as c:
            semantic=validator(c,now,actual,media_root)
            require(semantic=={"asset_parent":0,"document_analysis":1,"trash":1,
                "ortho_evidence":1,"mobile":0,"consent_requests":1,
                "consent_evidence":1,"photo_partial":0,"photo_assembled":1,"photo_received":0},"SEMANTIC_ORACLE")
            require(plan(c)=={},"ACT_ATTACHMENTS")
            require(c.execute("SELECT a.patient_id,a.praticien_id,a.document_archive_id,c.specialty_id FROM actes a JOIN catalog_acts c ON c.id=a.catalog_act_id JOIN specialties s ON s.id=c.specialty_id").fetchall()==[(pid,tenant,doc,901)],"CATALOG_LINK")
            users={r[0] for r in c.execute("SELECT id FROM users")}
            row=c.execute("SELECT user_id,is_system,body_html,design_config FROM document_templates").fetchall()
            require(len(row)==1,"TEMPLATE_COUNT")
            owner,system,html,raw=row[0]
            require(system in (0,1),"TEMPLATE_SYSTEM")
            template(owner,bool(system),users)
            plain(html)
            design(json.loads(raw))
            require(owner==tenant and system==0,"TEMPLATE_ORACLE")
        offline._sidecars(path)
        return refs,actual,semantic

    def denied(path):
        try:
            offline.inventory(path,key)
        except ValueError as exc:
            require(str(exc)=="OFFLINE_UNREVIEWED_POPULATED_TABLE:actes","SCOPE_REFUSAL")
        else:
            raise AssertionError("COHORT_WHITELIST_ALLOWED")

    try:
        shutil.copyfile(db,stage)
        shutil.copytree(media,stage_media)
        if os.name=="nt":
            backups.mkdir()
            require(acl.guard_pair(root)==data,"WIN_PAIR_GUARD")
        else:
            backups.mkdir(mode=0o700)
        with closing(cipher.connect(stage.as_uri()+"?mode=rw",uri=True)) as c:
            c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
            c.execute("PRAGMA foreign_keys=ON")
            require(c.execute("PRAGMA foreign_keys").fetchone()==(1,),"FK_ENABLED")
            for sql,args in actions+extras:
                c.execute(sql,args)
            c.commit()
            require(c.execute("PRAGMA foreign_key_check").fetchone() is None,"FK")
            require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"INTEGRITY")
        offline._sidecars(stage)
        schema,rows=offline.inventory(stage,key,check_scope=False)
        require(set(t for t,v in rows.items() if v)==expected,"EXACT_23_POPULATED")
        mark("EXACT_23_POPULATED")
        semantic=inspect(stage,stage_media)
        from lab.lot05_j44full_admission import verify,negatives,mark as admission_mark,TERMINAL as admission_terminal
        admission=verify(stage,key,now)
        if not r20_only:
            negatives(root,stage,key,now)
        else:
            print("R20DIAG_HISTORICAL_NEGATIVES_NOT_REPLAYED",flush=True)
        admission_mark("SOURCE_READ_ONLY")
        mark("NATIVE_SEMANTIC_PREFLIGHT")
        denied(stage)
        mark("SOURCE_ADMISSION_REFUSED")
        stage_hash=pair.archive._sha256(stage)
        cabinet,point=str(uuid4()),str(uuid4())
        args=dict(cabinet_id=cabinet,pair_id=point,passphrase=key)
        result=pair.build_pair(root,**args)
        status="LAB_PAIR_WINDOWS_READBACK_VERIFIED" if os.name=="nt" else "LAB_PAIR_VERIFIED"
        require(result["status"]==status and not result["cabinet_backup_verified"],"PAIR_STATUS")
        manifest=pair.verify_pair(root,**args)
        archive=backups/("pair-"+point+".zip")
        require(result["sha256"]==pair.archive._sha256(archive) and manifest["inventory"]==files,"PAIR_READBACK")
        mark("ENCRYPTED_PAIR_READBACK")
        with pair._scratch_directory(prefix=".cohort-oracle-",dir=root) as tmp:
            scratch=Path(tmp)
            pair._unpack(archive,scratch)
            restored=scratch/"restored.db"
            restored.write_bytes(pair.BackupService._load_existing_key().decrypt((scratch/"database.enc").read_bytes()))
            recovered=pair._recover_media(scratch/"media.enc",scratch,manifest["inventory"])
            require(offline.inventory(restored,key,check_scope=False)==(schema,rows),"RESTORED_ROWS_SCHEMA")
            mark("RESTORED_ALL_SCHEMA_ROWS")
            require(inspect(restored,recovered)==semantic,"RESTORED_SEMANTICS")
            require(verify(restored,key,now)==admission,"ADMISSION_RESTORED")
            admission_mark("RESTORED_READ_ONLY")
            require(admission["identity_activation"] is False and admission["cabinet_backup_verified"] is False,"ADMISSION_EFFECT")
            admission_mark("NO_EFFECT_AUTHORITY")
            if not r20_only:
                print(admission_terminal,flush=True)
            mark("RESTORED_SEMANTIC_MEDIA")
            denied(restored)
            mark("RESTORED_ADMISSION_REFUSED")
            if not r20_only:
                from lab.lot05_j44full_iam_quarantine import campaign as iam_campaign
                iam_campaign(root,restored,recovered,key,rows)
                from lab.lot05_j44full_iam_persistent_lock import campaign as lock_campaign
                lock_campaign(root,restored,recovered,key,rows)
                from lab.lot05_j44full_active_restore_lock import campaign as active_campaign
                active_campaign(root,db,restored,scratch/"database.enc",recovered,key,rows)
            else:
                print("R20DIAG_HISTORICAL_IAM_LOCK_ACTIVE_NOT_REPLAYED",flush=True)
            from lab.lot05_j44full_restore_orchestration import campaign as orch_campaign
            orch_campaign(root,db,restored,scratch/"database.enc",scratch/"media.enc",recovered,key,rows)
        require(pair.archive._sha256(stage)==stage_hash and pair._inventory(stage_media)==files,"STAGED_SOURCE_CHANGED")
        offline._sidecars(stage)
    finally:
        # All four paths were proven absent before this campaign.
        for path in (backups,stage_media):
            if path.exists():
                shutil.rmtree(path)
        stage.unlink(missing_ok=True)
        keypath.unlink(missing_ok=True)
        require(not any(os.path.lexists(p) for p in (stage,stage_media,backups,keypath)),"CLEANUP")
        offline._sidecars(stage)
    offline._sidecars(db)
    require(pair.archive._sha256(db)==before and pair._inventory(media)==files,"SOURCE_CHANGED")
    if os.name=="nt":
        acl.assert_private_tree(root)
    mark("SOURCE_UNCHANGED_CLEANUP")
    print("J44COHORT_8_CHECKS_COMPLETE_NOT_ADMISSION",flush=True)
