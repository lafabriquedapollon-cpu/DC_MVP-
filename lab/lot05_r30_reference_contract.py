"""R30-A bounded B/C backup-reference qualification. CI only, no admission.

The existing A oracle, B/C historical evidence checks and canonical attachment
cryptographic primitives are reused. Unknown legacy attachment roots are refused.
This does not certify templates, D/E/F or all B/C JSON/resource semantics.
"""
from contextlib import closing
from datetime import datetime
import hashlib,hmac,os,sys
from pathlib import Path

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a3_r3_photos import clinical,consent,photos,patient,same_patient,one
from lab.lot05_j44a3_r4_attachments import plan

def need(ok,reason):
    if not ok:
        raise ValueError("R30_"+reason)

def references(db,media,key):
    root=Path(os.environ["DC_LAB_ROOT"])
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("ENVIRONMENT")=="e2e_install_rehearsal"
         and os.environ.get("DC_R28_PRESERVATION_LAB")=="1" and os.environ.get("DC_R30_REFERENCES_LAB")=="1"
         and not getattr(sys,"frozen",False) and root.parent==Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
         and root.resolve(strict=True)==root and root.name.startswith(("dc-j41-r22-r28-r30-","dc-j41-win-r22-r28-r30-")),"GUARD")
    for p in (db,media):
        need(root in p.parents and p.resolve(strict=True)==p and not p.is_symlink(),"PATH")
    from backend.services import acte_attachment_storage as storage,backup_pair_lab as pair
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    from fastapi import HTTPException
    counts,files=offline.references(db,media,key)
    with closing(offline._conn(db,key)) as c:
        # Existing historical validators are read-only and remain admission-neutral.
        counts.update({"bc."+k:v for k,v in clinical(c).items()})
        now=datetime.utcnow()
        counts.update({"bc."+k:v for k,v in consent(c,files,now).items()})
        counts.update({"bc."+k:v for k,v in photos(c,now,files,media).items()})
        share_count=0
        for tenant,pid,kind,rid in c.execute("SELECT employer_id,patient_id,resource_type,resource_id FROM patient_companion_share_grants"):
            patient(c,pid,tenant)
            need(kind in ("document","media"),"SHARE_KIND")
            same_patient(c,{"document":"document_archives","media":"clinical_assets"}[kind],rid,pid)
            if kind=="media":
                owner,stored=one(c,"SELECT employer_id,storage_key FROM clinical_assets WHERE id=?",(rid,),"RESOURCE_MISSING")
                need(owner==tenant and stored in files,"SHARE_MEDIA")
            share_count+=1
        counts["bc.shares"]=share_count
        attachments=plan(c)
        legacy={n:b for n,b in attachments.items() if storage.CANON.fullmatch(n) is None}
        final=os.environ.get("DC_R30FINAL_LEGACY_LAB")=="1"
        if final:
            from lab.lot05_r30final_legacy import inventory,guard,PREFIX
            guard(root)
            captured={k:v for k,v in files.items() if k.startswith(PREFIX)}
            if legacy:
                need(inventory(root,media,media/"legacy-actes-v1",legacy)==captured,"LEGACY_CAPTURE")
            else:
                need(not captured,"LEGACY_UNREFERENCED")
            counts["bc.legacy_attachments"]=len(legacy)
        else:
            need(not legacy,"LEGACY_UNCAPTURED")
        for name,binding in attachments.items():
            if name in legacy:
                continue
            # Reuse exact product AAD, derived key, locator and image parser.
            # Explicit archived root avoids fallback to the source MEDIA_ROOT.
            aad=storage._aad(binding,name)
            encryption,locator=storage._keys()
            token=hmac.new(locator,aad,hashlib.sha256).hexdigest()
            rel=pair._safe_name("acte-attachments/"+token+".dca")
            need(rel in files,"ATTACHMENT_MISSING")
            path=media/rel
            pair._regular(path)
            size,digest=files[rel]
            need(32<size<=storage.MAX_BYTES+32,"ATTACHMENT_SIZE")
            with path.open("rb") as handle:
                payload=handle.read(storage.MAX_BYTES+33)
            need(len(payload)==size and hashlib.sha256(payload).hexdigest()==digest
                 and payload[:4]==storage.MAGIC,"ATTACHMENT_CONTENT")
            try:
                plain=AESGCM(encryption).decrypt(payload[4:16],payload[16:],aad)
                suffix,_=storage._image(plain)
            except (InvalidTag,HTTPException):
                raise ValueError("R30_ATTACHMENT_AUTH") from None
            need(name.endswith("."+suffix),"ATTACHMENT_FORMAT")
        counts["bc.canonical_attachments"]=len(attachments)-len(legacy)
        if os.environ.get("DC_R30B_DOCUMENT_CONTEXT_LAB")=="1":
            counts.update(document_context(c,media=media,files=files))
    return counts,files

def document_context(c,*,media=None,files=None):
    """R30-B: narrow local-document shape and historical context resource links.
    No access-time, expiry, identity activation, or renderer authorization claims.
    """
    from lab.lot05_j44full_admission import strict_json
    from lab.lot05_j44a3_r71_documents import plain,design,template
    from backend import schemas
    from backend.seed_templates import get_classic_design
    import json
    expected=schemas.DesignConfig.model_validate(get_classic_design()).model_dump(mode="json")
    users={row[0] for row in c.execute("SELECT id FROM users")}
    totals={"b.templates":0,"b.document_json":0,"d.context_resources":0}
    for owner,system,html,raw in c.execute("SELECT user_id,is_system,body_html,design_config FROM document_templates"):
        need(system in (0,1),"TEMPLATE_SYSTEM")
        template(owner,bool(system),users)
        plain(html)
        obj=strict_json(raw)
        design(obj)
        # Only the already qualified pinned classic design; arbitrary CSS/font
        # and external resource-bearing templates are not admitted by this LAB.
        need(json.dumps(obj,sort_keys=True)==json.dumps(expected,sort_keys=True),"TEMPLATE_DESIGN_UNQUALIFIED")
        totals["b.templates"]+=1
    mobile=os.environ.get("DC_R33_MOBILE_RESTORE_LAB")=="1"
    if mobile:
        from lab.lot05_r33_mobile_restore import verify_devis
        need(media is not None and files is not None,"MOBILE_RESTORE_CONTEXT")
        totals.update(verify_devis(c,media,files))
    for pid,aid,raw,kind in c.execute("SELECT patient_id,analysis_id,clinical_data,document_type FROM document_archives"):
        if mobile and kind=="DEVIS":
            continue
        if raw is None:
            continue
        obj=strict_json(raw)
        need(type(obj) is dict and set(obj)=={"cephalo_analysis_id"}
             and type(obj["cephalo_analysis_id"]) is int and obj["cephalo_analysis_id"]>0
             and obj["cephalo_analysis_id"]==aid,"DOCUMENT_JSON_UNQUALIFIED")
        same_patient(c,"cephalo_analyses",aid,pid)
        totals["b.document_json"]+=1
    for tenant,kind,rid in c.execute("SELECT employer_id,resource_type,resource_id FROM mobile_bridge_contexts"):
        need(type(rid) is int and rid>0,"CONTEXT_RESOURCE_ID")
        if kind=="patient":
            patient(c,rid,tenant)
        elif kind in ("panoramic","document"):
            table={"panoramic":"panoramic_analyses","document":"document_archives"}[kind]
            pid,=one(c,"SELECT patient_id FROM "+offline._id(table)+" WHERE id=?",(rid,),"RESOURCE_MISSING")
            patient(c,pid,tenant)
        elif kind=="appointment":
            pid,owner=one(c,"SELECT patient_id,employer_id FROM appointments WHERE id=?",(rid,),"RESOURCE_MISSING")
            need(owner==tenant,"CONTEXT_APPOINTMENT_TENANT")
            if pid is not None:
                patient(c,pid,tenant)
        else:
            raise ValueError("R30_CONTEXT_RESOURCE_KIND")
        totals["d.context_resources"]+=1
    return totals
