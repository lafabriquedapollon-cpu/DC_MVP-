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
        for name,binding in attachments.items():
            need(storage.CANON.fullmatch(name) is not None,"LEGACY_UNCAPTURED")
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
        counts["bc.canonical_attachments"]=len(attachments)
    return counts,files
