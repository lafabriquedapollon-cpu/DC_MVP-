"""R24 trust-root integration with existing disposable swtpm emulator.

Evidence only. Never uses a physical TPM, never grants boot authority.
Restoring the emulator state too remains outside the guarantee.
"""
import hashlib,json,os,shutil,subprocess
from pathlib import Path
from lab.lot05_r24_iam import need,mark,anchor_create,anchor_seal,bound_evidence
from lab.lot05_r22_iam import sha,mkdir

DOMAIN="DC/R24/IAM/TPM-EVIDENCE-ONLY/V1"
PHASES={0:"BASELINE",1:"PENDING",2:"SEALED",3:"NEXT_PENDING"}
KEYS={"domain","identity","generation","phase","previous","db","anchor"}

def canonical(row):
    return json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()

def commitment(row):
    return hashlib.sha256(canonical(row)).digest()

def expected(row):
    return hashlib.sha256(bytes.fromhex(row["previous"])+commitment(row)).digest()

def record(identity,seq,prior,db,anchor):
    return {"domain":DOMAIN,"identity":identity,"generation":seq,"phase":PHASES[seq],
            "previous":prior.hex(),"db":sha(db),"anchor":sha(anchor)}

def persist(path,row):
    temp=path.with_name(path.name+".new")
    with temp.open("xb") as f:
        f.write(canonical(row))
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp,path)
    fd=os.open(path.parent,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def verify(tpm,cp,identity,seq,db,anchor):
    try:
        if any(not p.is_file() or p.is_symlink() or p.stat().st_nlink!=1 for p in (cp,db,anchor)):
            return False
        if cp.stat().st_size>2048:
            return False
        row=json.loads(cp.read_bytes())
        if set(row)!=KEYS or type(row["generation"]) is not int or row["generation"]!=seq:
            return False
        if row!=record(identity,seq,bytes.fromhex(row["previous"]),db,anchor):
            return False
        if len(bytes.fromhex(row["previous"]))!=32:
            return False
        return tpm.read()==expected(row)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError):
        return False

def extend(tpm,row):
    need(tpm.extend(commitment(row))==expected(row),"TPM_EXTEND")

class Trust:
    def __init__(self,base,identity,old,target,anchor):
        from scripts.ci_j5_02c_tpm_anchor_lab import Emulator
        need(os.name=="posix" and os.environ.get("GITHUB_ACTIONS")=="true"
             and "r22-r24-" in base.parent.name,"TPM_LAB")
        self.identity=identity
        self.old,self.target,self.anchor=old,target,anchor
        self.root=base/"trust"
        mkdir(self.root)
        self.old_anchor=self.root/"old-anchor.sqlite"
        self.old_cp=self.root/"old-checkpoint.json"
        self.cp=self.root/"checkpoint.json"
        anchor_create(self.old_anchor,identity)
        anchor_seal(self.old_anchor,identity,old)
        need(bound_evidence(self.old_anchor,identity,old),"TPM_OLD_LOCAL_BASELINE")
        self.tpm=Emulator(self.root)
        try:
            self.tpm.define(protected=True)
            row=record(identity,0,bytes(32),old,self.old_anchor)
            extend(self.tpm,row)
            persist(self.old_cp,row)
            need(verify(self.tpm,self.old_cp,identity,0,old,self.old_anchor),"TPM_BASELINE")
            mark("TPM_BASELINE")
            row=record(identity,1,expected(row),target,anchor)
            extend(self.tpm,row)
            persist(self.cp,row)
            need(verify(self.tpm,self.cp,identity,1,target,anchor),"TPM_PENDING")
            mark("TPM_PENDING")
            need(not verify(self.tpm,self.old_cp,identity,0,old,self.old_anchor),"TPM_PENDING_REPLAY")
            mark("TPM_PENDING_REPLAY_DENIED")
        except BaseException:
            self.tpm.close()
            raise

    def close(self):
        self.tpm.close()

    def after_commit(self):
        from scripts.ci_j5_02c_tpm_anchor_lab import INDEX
        tpm=self.tpm
        need(bound_evidence(self.anchor,self.identity,self.target),"TPM_LOCAL_SEAL")
        # PENDING checkpoint is stale after legitimate DB/anchor changes.
        # Do not publish a seal unless the independent TPM still holds the
        # exact pending commitment persisted before the transaction.
        row=json.loads(self.cp.read_bytes())
        prior=expected(row)
        need(row["phase"]=="PENDING" and row["generation"]==1 and
             row["identity"]==self.identity and tpm.read()==prior,"TPM_PENDING_HEAD")
        row=record(self.identity,2,prior,self.target,self.anchor)
        extend(tpm,row)
        persist(self.cp,row)
        need(verify(tpm,self.cp,self.identity,2,self.target,self.anchor),"TPM_SEAL")
        mark("TPM_SEALED")
        # Both older local objects and their valid old checkpoint are replayed
        # together. They still match each other, but not the retained TPM.
        need(bound_evidence(self.old_anchor,self.identity,self.old) and
             not verify(tpm,self.old_cp,self.identity,0,self.old,self.old_anchor),"TPM_REPLAY")
        mark("TPM_LOCAL_TRIPLE_REPLAY_DENIED")
        forged=self.root/"forged.json"
        altered=dict(row,db=sha(self.old),anchor=sha(self.old_anchor))
        persist(forged,altered)
        need(not verify(tpm,forged,self.identity,2,self.old,self.old_anchor),"TPM_FORGED")
        mark("TPM_SAME_GENERATION_TAMPER_DENIED")
        tpm.stop()
        tpm.start()
        need(verify(tpm,self.cp,self.identity,2,self.target,self.anchor),"TPM_RESTART")
        mark("TPM_RESTART")
        prior=tpm.read()
        result=tpm.run("tpm2_nvwrite","-C",INDEX,"-P","file:"+str(tpm.auth),"-i","-",INDEX,
                       data=bytes(32),ok=False)
        need(result.returncode!=0 and tpm.read()==prior,"TPM_NV_WRITE")
        mark("TPM_NV_WRITE_DENIED")
        for hierarchy in ("o","p"):
            result=tpm.run("tpm2_nvundefine","-C",hierarchy,INDEX,ok=False)
            need(result.returncode!=0 and tpm.read()==prior,"TPM_NV_DELETE")
        mark("TPM_NV_DELETE_DENIED")
        # Failure between irreversible NV extend and local checkpoint update:
        # no repair, no fallback to generation 2, no automatic reprovision.
        extend(tpm,record(self.identity,3,prior,self.target,self.anchor))
        tpm.stop()
        tpm.start()
        need(not verify(tpm,self.cp,self.identity,2,self.target,self.anchor),"TPM_INTERCOMMIT")
        mark("TPM_INTERCOMMIT_DENIED")
        tpm.stop()
        need(not verify(tpm,self.cp,self.identity,2,self.target,self.anchor),"TPM_OFFLINE")
        mark("TPM_UNAVAILABLE_DENIED")
