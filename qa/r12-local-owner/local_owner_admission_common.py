"""Common owner-local admission checks. No clinical permission or execution.
External verifier is independently delivered and not bundled with Setup.
Reference authenticity is established by owner's separate private channel.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
from platform_owner_google_candidate import Refused, require

BASE_TREE="06b74cfb1b1f9adf838c8c8c3f05739af20aac70"
MODE="OWNER_LOCAL_INSTALL_PLATFORM_ONLY"
INSTALL_NAME="DigitalCrown-R12"
STORE_NAME="DigitalCrown-Platform-R12"
RECORD="owner-admission.dpapi"
UNINSTALL_ARTIFACTS={"unins000.exe","unins000.dat","unins000.msg"}
MAX_REF=16*1024*1024
FIELDS={"mode","base_tree","build_commit","build_tree","setup_sha256","setup_bytes",
        "payload","installation_id","expected_email","audience","redirect_uri"}

def _sha(value,n):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%d}"%n,value) is not None

def _strict_pairs(pairs):
    out={}
    for key,val in pairs:
        require(key not in out,"REFERENCE_DUPLICATE_KEY")
        out[key]=val
    return out

def parse_reference(raw,owner_channel_digest):
    require(type(raw) is bytes and 0<len(raw)<=MAX_REF and _sha(owner_channel_digest,64),
            "REFERENCE_SCHEMA")
    require(hmac.compare_digest(hashlib.sha256(raw).hexdigest(),owner_channel_digest),
            "INDEPENDENT_REFERENCE_MISMATCH")
    try:r=json.loads(raw.decode("utf-8"),object_pairs_hook=_strict_pairs)
    except (UnicodeError,ValueError):raise Refused("REFERENCE_PARSE") from None
    require(type(r) is dict and set(r)==FIELDS and r["mode"]==MODE and
            r["base_tree"]==BASE_TREE,"REFERENCE_SCOPE")
    require(_sha(r["build_commit"],40) and _sha(r["build_tree"],40) and
            _sha(r["setup_sha256"],64) and type(r["setup_bytes"]) is int and r["setup_bytes"]>0,
            "REFERENCE_PINS")
    require(type(r["installation_id"]) is str and re.fullmatch(r"[A-Za-z0-9_-]{8,64}",r["installation_id"]),
            "INSTALLATION_ID")
    require(type(r["expected_email"]) is str and r["expected_email"].endswith("@gmail.com") and
            type(r["audience"]) is str and bool(r["audience"]),"OWNER_GOOGLE_CONFIG")
    require(type(r["redirect_uri"]) is str and r["redirect_uri"].startswith("http://127.0.0.1:"),
            "CALLBACK_SCOPE")
    payload=r["payload"]
    require(type(payload) is dict and 0<len(payload)<=20000,"PAYLOAD_SCHEMA")
    seen=set()
    for name,entry in payload.items():
        rel=PurePosixPath(name)
        require(type(name) is str and name==rel.as_posix() and not rel.is_absolute() and
                ".." not in rel.parts and ":" not in name and "\\" not in name and
                all(re.fullmatch(r"[A-Za-z0-9_. @()+,=-]{1,160}",part) and
                    part not in (".","..") and not part.endswith(("."," ")) for part in rel.parts),
                "PAYLOAD_PATH")
        folded=name.casefold()
        require(folded not in seen and folded not in UNINSTALL_ARTIFACTS,"PAYLOAD_COLLISION")
        seen.add(folded)
        require(type(entry) is dict and set(entry)=={"size","sha256"} and
                type(entry["size"]) is int and entry["size"]>=0 and _sha(entry["sha256"],64),
                "PAYLOAD_ITEM")
    require("DigitalCrown.exe" in payload,"FULL_EXECUTABLE_REQUIRED")
    return r

def _ordinary(path):
    st=path.lstat()
    return not path.is_symlink() and not (getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))

def fixed_roots():
    require(os.name=="nt","WINDOWS_ONLY")
    base=Path(os.environ.get("LOCALAPPDATA",""))
    require(base.is_absolute() and base.is_dir() and base.resolve(strict=True)==base and
            all(_ordinary(p) for p in (base,*base.parents)),"LOCAL_OWNER_ROOT")
    programs=base/"Programs"
    require(programs.is_dir() and programs.resolve(strict=True)==programs and _ordinary(programs),
            "LOCAL_OWNER_PROGRAMS_ROOT")
    verify_private_acl([programs])
    return programs/INSTALL_NAME,programs/STORE_NAME

def digest_file(path):
    require(path.is_file() and _ordinary(path),"ORDINARY_FILE_REQUIRED")
    with path.open("rb") as fd:
        return {"size":path.stat().st_size,"sha256":hashlib.file_digest(fd,"sha256").hexdigest()}

def verify_setup(path,ref):
    require(digest_file(Path(path))=={"size":ref["setup_bytes"],"sha256":ref["setup_sha256"]},
            "SETUP_BYTES_MISMATCH")

def verify_inventory(expected,observed):
    require(set(observed)-UNINSTALL_ARTIFACTS==set(expected),"EXACT_PAYLOAD_SET")
    require(all(observed[name]==entry for name,entry in expected.items()),"PAYLOAD_BYTES_MISMATCH")

def verify_private_acl(paths):
    """Read-only check of exact owner-local paths; no ACL mutation or fallback."""
    require(os.name=="nt" and 1<=len(paths)<=20004,"WINDOWS_PRIVATE_ACL_REQUIRED")
    exe=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    require(exe.is_file() and _ordinary(exe),"ACL_READER_REQUIRED")
    script="""
$ErrorActionPreference='Stop'
try {
  $paths=@((ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())).paths)
  if ($paths.Count -lt 1 -or $paths.Count -gt 20004) { throw 'COUNT' }
  $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
  $allowed=@($sid.Value,'S-1-5-18','S-1-5-32-544')
  foreach ($item in $paths) {
    if ([System.IO.Directory]::Exists($item)) {$acl=[System.IO.Directory]::GetAccessControl($item)}
    elseif ([System.IO.File]::Exists($item)) {$acl=[System.IO.File]::GetAccessControl($item)}
    else {throw 'PATH'}
    $owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($allowed -notcontains $owner) {throw 'OWNER'}
    $rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
    $current=$false
    foreach ($r in $rules) {
      if ($r.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow) {
        if ($allowed -notcontains $r.IdentityReference.Value) {throw 'EXTRA_ALLOW'}
        if ($r.IdentityReference.Value -eq $sid.Value) {$current=$true}
      }
    }
    if (-not $current) {throw 'CURRENT_OWNER_ACCESS'}
  }
  Write-Output OK
} catch {exit 1}
"""
    r=subprocess.run([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-Command",script],
                     input=json.dumps({"paths":[str(p) for p in paths]}),text=True,
                     capture_output=True,timeout=180)
    require(r.returncode==0 and r.stdout.strip()=="OK","PRIVATE_ACL_REFUSED")

def verify_installed(root,ref):
    root=Path(root)
    require(root.is_dir() and root.resolve(strict=True)==root and
            all(_ordinary(p) for p in (root,*root.parents)),"INSTALL_ROOT")
    observed={}
    paths=[root]
    for p in root.rglob("*"):
        paths.append(p)
        require(_ordinary(p),"PAYLOAD_REPARSE")
        if not p.is_dir():observed[p.relative_to(root).as_posix()]=digest_file(p)
        require(len(observed)<=20003,"PAYLOAD_COUNT")
    verify_inventory(ref["payload"],observed)
    verify_private_acl(paths)

def _dpapi(data,protect):
    """Current-user Windows DPAPI, never machine-wide. No network or privilege change."""
    require(os.name=="nt" and type(data) is bytes and 0<len(data)<=MAX_REF*2,"DPAPI_INPUT")
    import ctypes as c
    from ctypes import wintypes as w
    class Blob(c.Structure):
        _fields_=[("cbData",w.DWORD),("pbData",c.POINTER(c.c_ubyte))]
    raw=c.create_string_buffer(data)
    inp=Blob(len(data),c.cast(raw,c.POINTER(c.c_ubyte)))
    out=Blob()
    crypt=c.WinDLL("crypt32",use_last_error=True)
    kernel=c.WinDLL("kernel32",use_last_error=True)
    f=crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    f.argtypes=[c.POINTER(Blob),c.c_void_p,c.c_void_p,c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(Blob)]
    f.restype=w.BOOL
    kernel.LocalFree.argtypes=[c.c_void_p]
    kernel.LocalFree.restype=c.c_void_p
    require(f(c.byref(inp),None,None,None,None,1,c.byref(out)),"DPAPI_REFUSED")
    try:
        require(0<out.cbData<=MAX_REF*2 and bool(out.pbData),"DPAPI_OUTPUT")
        return c.string_at(out.pbData,out.cbData)
    finally:kernel.LocalFree(c.cast(out.pbData,c.c_void_p))

def seal(data):return _dpapi(data,True)
def unseal(data):return _dpapi(data,False)

# New final candidate policy only; old platform mode/parser remain unchanged.
PENDING_MODE="OWNER_LOCAL_INSTALL_PENDING_CABINET_ONLY"
PENDING_INSTALL_NAME="DigitalCrown-R12-Final"
PENDING_STORE_NAME="DigitalCrown-Platform-R12-Final"
PENDING_FIELDS=FIELDS|{"pending_scope","install_root_name","store_root_name"}

def parse_pending_reference(raw,owner_channel_digest):
    require(type(raw) is bytes and 0<len(raw)<=MAX_REF and _sha(owner_channel_digest,64),
            "REFERENCE_SCHEMA")
    require(hmac.compare_digest(hashlib.sha256(raw).hexdigest(),owner_channel_digest),
            "INDEPENDENT_REFERENCE_MISMATCH")
    try:r=json.loads(raw.decode("utf-8"),object_pairs_hook=_strict_pairs)
    except (UnicodeError,ValueError):raise Refused("REFERENCE_PARSE") from None
    require(type(r) is dict and set(r)==PENDING_FIELDS and r["mode"]==PENDING_MODE and
            r["pending_scope"]=="PENDING_UNLICENSED_CABINET_ONLY" and
            r["install_root_name"]==PENDING_INSTALL_NAME and r["store_root_name"]==PENDING_STORE_NAME and
            r["base_tree"]==BASE_TREE,"REFERENCE_SCOPE")
    require(_sha(r["build_commit"],40) and _sha(r["build_tree"],40) and
            _sha(r["setup_sha256"],64) and type(r["setup_bytes"]) is int and r["setup_bytes"]>0,
            "REFERENCE_PINS")
    require(type(r["installation_id"]) is str and re.fullmatch(r"[A-Za-z0-9_-]{8,64}",r["installation_id"]),
            "INSTALLATION_ID")
    require(type(r["expected_email"]) is str and r["expected_email"].endswith("@gmail.com") and
            type(r["audience"]) is str and bool(r["audience"]),"OWNER_GOOGLE_CONFIG")
    require(type(r["redirect_uri"]) is str and r["redirect_uri"].startswith("http://127.0.0.1:"),
            "CALLBACK_SCOPE")
    payload=r["payload"]
    require(type(payload) is dict and 0<len(payload)<=20000,"PAYLOAD_SCHEMA")
    seen=set()
    for name,entry in payload.items():
        rel=PurePosixPath(name)
        require(type(name) is str and name==rel.as_posix() and not rel.is_absolute() and
                ".." not in rel.parts and ":" not in name and "\\" not in name and
                all(re.fullmatch(r"[A-Za-z0-9_. @()+,=-]{1,160}",part) and
                    part not in (".","..") and not part.endswith(("."," ")) for part in rel.parts),
                "PAYLOAD_PATH")
        folded=name.casefold()
        require(folded not in seen and folded not in UNINSTALL_ARTIFACTS,"PAYLOAD_COLLISION")
        seen.add(folded)
        require(type(entry) is dict and set(entry)=={"size","sha256"} and
                type(entry["size"]) is int and entry["size"]>=0 and _sha(entry["sha256"],64),
                "PAYLOAD_ITEM")
    require("DigitalCrown.exe" in payload,"FULL_EXECUTABLE_REQUIRED")
    return r

def fixed_pending_roots():
    require(os.name=="nt","WINDOWS_ONLY")
    base=Path(os.environ.get("LOCALAPPDATA",""))
    require(base.is_absolute() and base.is_dir() and base.resolve(strict=True)==base and
            all(_ordinary(p) for p in (base,*base.parents)),"LOCAL_OWNER_ROOT")
    programs=base/"Programs"
    require(programs.is_dir() and programs.resolve(strict=True)==programs and _ordinary(programs),
            "LOCAL_OWNER_PROGRAMS_ROOT")
    verify_private_acl([programs])
    return programs/PENDING_INSTALL_NAME,programs/PENDING_STORE_NAME
