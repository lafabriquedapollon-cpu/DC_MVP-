"""Native SQLCipher LAB regression: selected semantics of the eight admitted tables.
No whitelist expansion; unknown JSON and remaining families are not certified.
"""
from contextlib import closing
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a_runtime import seed, expected_error


def require(ok):
    if not ok:
        raise AssertionError("REVIEWED_SEMANTIC_ASSERTION")


def mark(name):
    print("J44REVSEM_"+name+"_PASS",flush=True)


def main():
    root,db,media=offline.guard()
    from backend.core.key_material import sqlcipher_passphrase
    from backend import database,models
    from backend.models_media_core import ClinicalAsset
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_patient
    from backend.services import backup_pair_lab as pair
    from sqlcipher3 import dbapi2 as cipher
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        seed()
        with database.SessionLocal() as session:
            owner=session.query(models.User).filter_by(email="j44a-owner@example.invalid").one()
            patient=session.query(models.Patient).filter_by(employer_id=owner.id).one()
            original=session.query(ClinicalAsset).filter_by(patient_id=patient.id).one()
            doc=session.query(models.DocumentArchive).filter_by(patient_id=patient.id).one()
            ceph=session.query(models.CephaloAnalysis).filter_by(patient_id=patient.id).one()
            other=_make_patient(session,owner.id,"SEMANTIC-OTHER")
            child=ClinicalAsset(employer_id=owner.id,patient_id=patient.id,asset_type="PHOTO",
                source_kind="DERIVED",parent_asset_id=original.id)
            foreign=ClinicalAsset(employer_id=owner.id,patient_id=other.id,asset_type="PHOTO",source_kind="UPLOAD")
            other_ceph=models.CephaloAnalysis(patient_id=other.id,image_original_path="radios/ceph.png")
            same_ceph=models.CephaloAnalysis(patient_id=patient.id,image_original_path="radios/ceph.png")
            session.add_all([child,foreign,other_ceph,same_ceph])
            session.flush()
            doc.analysis_id=ceph.id
            doc.clinical_data={"cephalo_analysis_id":ceph.id}
            aid,cid,fid,did,ceid,oid,sid=original.id,child.id,foreign.id,doc.id,ceph.id,other_ceph.id,same_ceph.id
            session.commit()
        database.engine.dispose()
        offline._sidecars(db)
        initial=pair.archive._sha256(db)
        files=pair._inventory(media)
        _,rows=offline.inventory(db,key)
        require(set(t for t,v in rows.items() if v)==offline.REVIEWED)
        refs,actual=offline.references(db,media,key)
        require(actual==files and len(files)==7 and refs["clinical_assets.storage_key"]==1)
        mark("VALID_PARENT_DOCUMENT_AND_METADATA")
        cases=[
            ("PARENT_OTHER_PATIENT","UPDATE clinical_assets SET parent_asset_id=? WHERE id=?",(fid,cid),"OFFLINE_ASSET_PARENT_BINDING"),
            ("PARENT_SELF_CYCLE","UPDATE clinical_assets SET parent_asset_id=? WHERE id=?",(cid,cid),"OFFLINE_ASSET_PARENT_CYCLE"),
            ("PARENT_MULTI_CYCLE","UPDATE clinical_assets SET parent_asset_id=? WHERE id=?",(cid,aid),"OFFLINE_ASSET_PARENT_CYCLE"),
            ("BOUND_WITHOUT_TIMESTAMP","UPDATE clinical_assets SET stored_at=NULL WHERE id=?",(aid,),"OFFLINE_ASSET_STORAGE_STATE"),
            ("METADATA_WITH_TIMESTAMP","UPDATE clinical_assets SET stored_at='2030-01-01 00:00:00' WHERE id=?",(cid,),"OFFLINE_ASSET_STORAGE_STATE"),
            ("PARTIAL_STORAGE","UPDATE clinical_assets SET storage_format='AESGCM_V1' WHERE id=?",(cid,),"OFFLINE_ASSET_STORAGE_STATE"),
            ("DOCUMENT_OTHER_PATIENT","UPDATE document_archives SET analysis_id=? WHERE id=?",(oid,did),"OFFLINE_DOCUMENT_ANALYSIS_BINDING"),
            ("DOCUMENT_JSON_OTHER_PATIENT","UPDATE document_archives SET clinical_data=? WHERE id=?",(json.dumps({"cephalo_analysis_id":oid}),did),"OFFLINE_DOCUMENT_ANALYSIS_BINDING"),
            ("DOCUMENT_JSON_BOOL","UPDATE document_archives SET clinical_data=? WHERE id=?",(json.dumps({"cephalo_analysis_id":True}),did),"OFFLINE_DOCUMENT_JSON_REFERENCE"),
            ("DOCUMENT_JSON_CONFLICT","UPDATE document_archives SET clinical_data=? WHERE id=?",(json.dumps({"cephalo_analysis_id":sid}),did),"OFFLINE_DOCUMENT_REFERENCE_CONFLICT"),
            ("DOCUMENT_JSON_MALFORMED","UPDATE document_archives SET clinical_data=? WHERE id=?",("{",did),"OFFLINE_DOCUMENT_JSON"),
        ]
        for label,sql,args,reason in cases:
            with TemporaryDirectory(prefix=".reviewed-sem-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                with closing(cipher.connect(str(copy))) as conn:
                    conn.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                    conn.execute("PRAGMA foreign_keys=ON")
                    require(conn.execute("PRAGMA foreign_keys").fetchone()==(1,))
                    require(conn.execute(sql,args).rowcount==1)
                    conn.commit()
                    require(conn.execute("PRAGMA integrity_check").fetchall()==[("ok",)])
                    require(conn.execute("PRAGMA foreign_key_check").fetchone() is None)
                offline._sidecars(copy)
                before=pair.archive._sha256(copy)
                expected_error(lambda:offline.references(copy,media,key),reason)
                offline._sidecars(copy)
                require(pair.archive._sha256(copy)==before)
                mark(label+"_REFUSED")
        offline._sidecars(db)
        require(pair.archive._sha256(db)==initial and pair._inventory(media)==files)
        mark("SOURCE_UNCHANGED")
    print("J44REVSEM_13_CHECKS_COMPLETE_BOUNDED_NOT_FULL_SEMANTIC",flush=True)


if __name__=="__main__":
    main()
