"""Canonical encrypted attachments under MEDIA_ROOT. No automatic legacy migration.

New names are server-generated and never fall back to the historical root.
The DB reference is published only after verified encrypted write. Failed or
ambiguous commits may leave inert encrypted orphans; no destructive cleanup.
"""
from contextlib import closing
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import stat
import time
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from sqlalchemy import text

from backend.core.media_paths import get_media_root
from backend.services.acte_attachment_access import PREFIX, attachment_act_id
from backend.services.clinical_asset_storage import _master_key_material

MAX_BYTES=12*1024*1024
MAX_PIXELS=50_000_000
MAGIC=b"DCA6"
FORMATS={"JPEG":("jpg","image/jpeg"),"PNG":("png","image/png"),"WEBP":("webp","image/webp")}
CANON=re.compile(r"acte_[1-9][0-9]{0,18}_[0-9]{1,18}_dc6_[0-9a-f]{32}\.(jpg|png|webp)\Z")


def is_canonical(name):
    return re.match(r"acte_[0-9]+_[0-9]+_dc6_",name,re.IGNORECASE) is not None


def _keys():
    material=HKDF(algorithm=hashes.SHA256(),length=64,salt=b"dc-acte-attachment-v1",info=b"encryption-and-locator").derive(_master_key_material())
    return material[:32],material[32:]


def _aad(binding,name):
    tenant,patient,act=binding
    if attachment_act_id(name)!=act or not CANON.fullmatch(name):
        raise HTTPException(403,"Référence invalide")
    return f"dc-acte-v1:{tenant}:{patient}:{act}:{name}".encode("ascii")


def _location(binding,name,create=False):
    aad=_aad(binding,name)
    _,locator=_keys()
    token=hmac.new(locator,aad,hashlib.sha256).hexdigest()
    media=get_media_root()
    root=media/"acte-attachments"
    if create:
        root.mkdir(mode=0o700,exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise HTTPException(404,"Pièce jointe indisponible")
    if root.resolve(strict=True).parent!=media.resolve(strict=True):
        raise HTTPException(403,"Stockage non autorisé")
    if os.name=="posix" and stat.S_IMODE(root.stat().st_mode)&0o077:
        raise HTTPException(503,"Stockage non privé")
    return root/(token+".dca"),aad


def _image(data):
    if not data or len(data)>MAX_BYTES:
        raise HTTPException(413,"Taille de pièce jointe invalide")
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt=im.format
            if fmt not in FORMATS or not 0<im.width*im.height<=MAX_PIXELS or getattr(im,"n_frames",1)!=1:
                raise HTTPException(422,"Image non prise en charge")
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombError):
        raise HTTPException(422,"Image non valide") from None
    return FORMATS[fmt]


def read_attachment(binding,name):
    path,aad=_location(binding,name)
    try:
        before=path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 32<before.st_size<=MAX_BYTES+32:
            raise HTTPException(403,"Stockage non autorisé")
        fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
        with os.fdopen(fd,"rb") as f:
            actual=os.fstat(f.fileno())
            if not stat.S_ISREG(actual.st_mode) or actual.st_nlink!=1 or (before.st_dev,before.st_ino,before.st_size)!=(actual.st_dev,actual.st_ino,actual.st_size):
                raise HTTPException(403,"Stockage non autorisé")
            payload=f.read(MAX_BYTES+33)
            if len(payload)!=actual.st_size:
                raise HTTPException(409,"Intégrité de pièce jointe non démontrée")
        if payload[:4]!=MAGIC:
            raise HTTPException(409,"Intégrité de pièce jointe non démontrée")
        key,_=_keys()
        data=AESGCM(key).decrypt(payload[4:16],payload[16:],aad)
        suffix,mime=_image(data)
        if not name.endswith("."+suffix):
            raise HTTPException(409,"Intégrité de pièce jointe non démontrée")
        return data,mime
    except FileNotFoundError:
        raise HTTPException(404,"Pièce jointe indisponible") from None
    except (InvalidTag,OSError):
        raise HTTPException(409,"Intégrité de pièce jointe non démontrée") from None


def stage_attachment(binding,data,*,_lease=None):
    from backend.services.backup_runtime_boundary_lab import media_writer
    with media_writer(lease=_lease):
        return _stage_attachment(binding,data)


def _stage_attachment(binding,data):
    suffix,_=_image(data)
    name=f"acte_{binding[2]}_{int(time.time())}_dc6_{uuid4().hex}.{suffix}"
    path,aad=_location(binding,name,create=True)
    key,_=_keys()
    nonce=os.urandom(12)
    envelope=MAGIC+nonce+AESGCM(key).encrypt(nonce,data,aad)
    # Exclusive create; no overwrite even on UUID collision. Never write plaintext.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0),0o600)
    with os.fdopen(fd,"wb") as handle:
        handle.write(envelope)
        handle.flush()
        os.fsync(handle.fileno())
    if os.name=="posix":
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    verified,_=read_attachment(binding,name)
    if not hmac.compare_digest(verified,data):
        raise HTTPException(409,"Intégrité de pièce jointe non démontrée")
    return PREFIX+name


def _refs(raw,aid):
    try:
        values=json.loads(raw) if raw is not None else []
    except (TypeError,ValueError):
        raise HTTPException(409,"Références historiques à vérifier") from None
    if values is None:
        values=[]
    if not isinstance(values,list) or len(values)>=1000:
        raise HTTPException(409,"Références historiques à vérifier")
    seen=set()
    for url in values:
        if not isinstance(url,str) or not url.startswith(PREFIX) or attachment_act_id(url[len(PREFIX):])!=aid or url.casefold() in seen:
            raise HTTPException(409,"Références historiques à vérifier")
        seen.add(url.casefold())
    return values


def append_upload(db,user,aid,data,*,_lease=None):
    from backend.services.backup_runtime_boundary_lab import media_writer
    with media_writer(lease=_lease) as token:
        return _append_upload(db,user,aid,data,lease=token)


def _append_upload(db,user,aid,data,*,lease):
    from backend.routers.auth import has_permission
    if not has_permission(user,"clinical"):
        raise HTTPException(403,"Accès refusé")
    row=db.execute(text("""
      SELECT a.patient_id,p.employer_id,a.praticien_id,u.employer_id,a.attachments
      FROM actes a LEFT JOIN patients p ON p.id=a.patient_id
      LEFT JOIN users u ON u.id=a.praticien_id WHERE a.id=:id
    """),{"id":aid}).one_or_none()
    if row is None:
        raise HTTPException(404,"Acte introuvable")
    pid,tenant,practitioner,employer,raw=row
    if tenant is None or tenant!=user.get_employer_id() or (employer or practitioner)!=tenant:
        raise HTTPException(403,"Accès refusé")
    values=_refs(raw,aid)
    url=stage_attachment((tenant,pid,aid),data,_lease=lease)
    new=values+[url]
    # SQLCipher/SQLite is the local-first target. CAS protects concurrent append
    # and changes to the act binding. A failed CAS leaves an inert encrypted orphan.
    changed=db.execute(text("""
      UPDATE actes SET attachments=:new WHERE id=:id AND patient_id=:pid
        AND praticien_id=:practitioner AND attachments IS :old
        AND EXISTS (SELECT 1 FROM patients WHERE id=:pid AND employer_id=:tenant)
        AND EXISTS (SELECT 1 FROM users WHERE id=:practitioner
            AND COALESCE(employer_id,id)=:tenant)
    """),{"new":json.dumps(new),"id":aid,"pid":pid,"practitioner":practitioner,"old":raw,"tenant":tenant})
    if changed.rowcount!=1:
        raise HTTPException(409,"Acte modifié ; réessayer")
    db.commit()
    return url,new
