"""Synthetic-only CUPS-PDF lab. Not mounted by the application or usable clinically."""
import os
import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
import fitz
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, Field
from backend import database
from backend.routers.auth import get_current_user
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_recovery_v15 import read_completed_pdf, list_completed_references
from backend.scripts.j4_http_lab_router import Kind, PREFIX, UUID_PATTERN, _scope

QUEUE = "DC_VIRTUAL_PDF"
SOCKET = "/run/cups/cups.sock"
MARKER = "SYNTHETIC HTTP LAB ONLY"
JOB_PATTERN = re.compile(rb"request id is (DC_VIRTUAL_PDF-[0-9]+) \(1 file\(s\)\)\s*")

class ConfirmPrint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool
    revision: StrictInt = Field(gt=0)
    size: StrictInt = Field(gt=0, le=20*1024*1024)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

def lab_root():
    if (os.environ.get("GITHUB_ACTIONS")!="true"
        or os.environ.get("DC_SYNTHETIC_VIRTUAL_SPOOL_LAB")!="1"
        or os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")!="true"
        or os.environ.get("ENVIRONMENT")!="e2e_install_rehearsal"):
        raise HTTPException(503,"Virtual LAB unavailable")
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    if root.parent!=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True):
        raise HTTPException(503,"Virtual LAB boundary")
    if len(subprocess.run(["ip","-o","link","show"],check=True,capture_output=True,text=True,timeout=5).stdout.splitlines())!=1:
        raise HTTPException(503,"Isolated network required")
    return root

def command(*args, content=None):
    return subprocess.run(args,input=content,check=True,capture_output=True,timeout=25,
        env={"PATH":"/usr/bin:/bin","LC_ALL":"C","CUPS_SERVER":SOCKET})

def verify_queue():
    try:
        result=command("lpstat","-h",SOCKET,"-v").stdout.decode("ascii").splitlines()
    except (OSError,subprocess.SubprocessError,UnicodeError):
        raise HTTPException(503,"Virtual spool unavailable")
    if result!=["device for "+QUEUE+": cups-pdf:/"]:
        raise HTTPException(503,"Sole local virtual printer required")

def assert_synthetic(content):
    # Deliberately narrower than any clinical permission: only the exact
    # single-page synthetic text fixture used by the isolated CI harness.
    with fitz.open(stream=content,filetype="pdf") as doc:
        if doc.page_count!=1 or doc[0].get_text().strip()!=MARKER:
            raise HTTPException(403,"Only synthetic fixture allowed")

def fence(root, receipt_id, digest):
    folder=root/"virtual-print-claims"
    folder.mkdir(mode=0o700,exist_ok=True)
    if folder.is_symlink() or folder.resolve()!=folder:
        raise HTTPException(503,"Virtual claim boundary")
    # The durable marker is written before CUPS receives any bytes. A crash
    # leaves an ambiguous attempted claim; never delete or automatically retry.
    try:
        fd=os.open(folder/(receipt_id+".attempted"),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        raise HTTPException(409,"Virtual print already attempted; no automatic retry")
    with os.fdopen(fd,"w",encoding="ascii") as stream:
        stream.write(digest+"\n");stream.flush();os.fsync(stream.fileno())
    dirfd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(dirfd)
    finally: os.close(dirfd)

def make_router():
    root=lab_root()
    with database.SessionLocal() as db:
        ledger._require_lab(db)
    router=APIRouter(prefix=PREFIX,include_in_schema=False)

    @router.post("/{patient_id}/{kind}/receipts/{receipt_id}/virtual-print")
    def submit(patient_id:int,kind:Kind,receipt_id:str,body:ConfirmPrint,request:Request,
               db=Depends(database.get_db),actor=Depends(get_current_user)):
        if lab_root()!=root:
            raise HTTPException(503,"LAB changed")
        identity,_jti=_scope(db,request,actor,patient_id,kind)
        if body.confirm is not True or not re.fullmatch(UUID_PATTERN,receipt_id):
            raise HTTPException(422,"Explicit confirmation required")
        refs=list_completed_references(db,actor,patient_id,kind,identity[2])
        ref=next((r for r in refs if r["receipt_id"]==receipt_id),None)
        if ref is None:
            raise HTTPException(404,"Reference unavailable")
        if (ref["revision"],ref["sha256"],ref["size"])!=(body.revision,body.sha256,body.size):
            raise HTTPException(409,"Version changed")
        content=read_completed_pdf(db,actor,identity[2],patient_id,kind,receipt_id)
        if len(content)!=body.size or sha256(content).hexdigest()!=body.sha256:
            raise HTTPException(409,"PDF changed")
        assert_synthetic(content)
        verify_queue()
        fence(root,receipt_id,body.sha256)
        # Named single-file submission, matching the earlier proven CUPS contract.
        # Never retry stdin or select another destination if the outcome is ambiguous.
        try:
            with tempfile.TemporaryDirectory(prefix="virtual-input-",dir=root) as tmp:
                source=Path(tmp)/("DC_J5C2_"+receipt_id+".pdf")
                with source.open("xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                if sha256(source.read_bytes()).hexdigest()!=body.sha256:
                    raise ValueError("input integrity")
                result=command("lp","-h",SOCKET,"-d",QUEUE,"-t","DC_J5C2_"+receipt_id,
                               "-o","job-sheets=none",str(source))
                job=JOB_PATTERN.fullmatch(result.stdout)
                if job is None:
                    # Log only response classification, never arbitrary stdout/stderr.
                    print("J5C2_SPOOL_DIAGNOSTIC unexpected_acknowledgement",flush=True)
                    raise ValueError("ambiguous CUPS response")
                print("J5C2_SPOOL_DIAGNOSTIC accepted_named_file",flush=True)
        except subprocess.CalledProcessError as error:
            print("J5C2_SPOOL_DIAGNOSTIC command_failed exit="+str(error.returncode),flush=True)
            raise HTTPException(503,"Virtual attempt uncertain; no retry")
        except subprocess.TimeoutExpired:
            print("J5C2_SPOOL_DIAGNOSTIC timeout",flush=True)
            raise HTTPException(503,"Virtual attempt uncertain; no retry")
        except (OSError,ValueError):
            raise HTTPException(503,"Virtual attempt uncertain; no retry")
        return JSONResponse({"outcome":"VIRTUAL_SUBMITTED_UNVERIFIED",
            "receipt_id":receipt_id,"sha256":body.sha256},status_code=202,
            headers={"Cache-Control":"no-store, private","Referrer-Policy":"no-referrer"})
    return router
