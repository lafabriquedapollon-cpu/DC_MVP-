"""Windows-only private NTFS synthetic LAB boundary. No production ACL mutation."""
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import time
import shutil
from contextlib import contextmanager
from uuid import uuid4

MAX_ENTRIES = 20000

def _root(root):
    if os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true":
        raise ValueError("WINPAIR_LAB_ONLY")
    root=Path(root)
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (not root.is_absolute() or root.parent!=base or
            not root.name.startswith("dc-j41-win-") or root.resolve(strict=True)!=root
            or root.stat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("WINPAIR_ROOT")
    return root


def _powershell(code,paths):
    # Static command only. Paths transmitted as JSON on stdin, never evaluated.
    executable=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    # An object envelope avoids Windows PowerShell 5.1's nested pipeline array.
    prefix="""
    $ErrorActionPreference='Stop'; $stage='DECODE'; try {
      $payload=ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
      $paths=@($payload.paths)
      if ($paths.Count -lt 1 -or $paths.Count -gt 20000 -or $paths.Count -ne $payload.count) { throw 'PATH_COUNT' }
      foreach ($item in $paths) {
        if ($item -isnot [string] -or [string]::IsNullOrWhiteSpace($item)) { throw 'PATH_TYPE' }
      }
    """
    suffix="""
    } catch {
      $base=$_.Exception.GetBaseException()
      $t=$base.GetType().Name
      $c=$_.CategoryInfo.Category.ToString()
      $h=$base.HResult
      [Console]::Error.WriteLine("WINPAIR_DIAG stage=$stage type=$t category=$c hresult=$h")
      exit 1
    }
    """
    result=subprocess.run([str(executable),"-NoLogo","-NoProfile","-NonInteractive","-Command",prefix+code+suffix],
        input=json.dumps({"paths":[str(p) for p in paths],"count":len(paths)}),text=True,capture_output=True,timeout=90)
    if result.returncode!=0 or result.stdout.strip()!="OK":
        # Strict allowlist: never echo PowerShell output, paths, SIDs or configuration.
        pattern=r"WINPAIR_DIAG stage=[A-Z_]{1,32} type=[A-Za-z0-9_]{1,80} category=[A-Za-z0-9_]{1,48} hresult=-?\d{1,10}"
        diagnostics=[line for line in result.stderr.splitlines() if re.fullmatch(pattern,line)]
        detail=diagnostics[0] if len(diagnostics)==1 else "WINPAIR_DIAG unavailable"
        raise ValueError(f"WINPAIR_ACL_REFUSED rc={result.returncode} {detail}")


def protect_new_root(root):
    root=_root(root)
    if not root.is_dir() or any(root.iterdir()):
        raise ValueError("WINPAIR_NOT_EMPTY")
    _powershell("""
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
    $stage='CREATE_DACL'
    $acl=New-Object Security.AccessControl.DirectorySecurity
    $stage='SET_OWNER'
    $acl.SetOwner($sid)
    $stage='PROTECT_DACL'
    $acl.SetAccessRuleProtection($true,$false)
    $stage='CREATE_RULE'
    $rule=New-Object Security.AccessControl.FileSystemAccessRule($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
    $stage='ADD_RULE'
    $acl.AddAccessRule($rule)
    $stage='APPLY_DACL'
    # Use .NET Framework directly: the Security cmdlet module is not guaranteed on CI.
    [System.IO.Directory]::SetAccessControl([string]$paths[0],$acl)
    Write-Output OK
    """,[root])
    assert_private_tree(root)


def _assert_native_paths(paths):
    """Read-only Win32 ACL inspection, restricted to the existing synthetic LAB.
    
    No authorization cache, fallback, ACL repair or production activation.
    Native libraries are loaded lazily, after the LAB/root guard.
    """
    _root(paths[0])
    import ctypes as C
    from ctypes import wintypes as W
    P=C.c_void_p
    D=W.DWORD
    B=W.BOOL
    K=C.WinDLL("kernel32",use_last_error=True)
    A=C.WinDLL("advapi32",use_last_error=True)
    def bind(dll,name,result,*args):
        f=getattr(dll,name); f.restype=result; f.argtypes=args
        return f
    current=bind(K,"GetCurrentProcess",W.HANDLE)
    close=bind(K,"CloseHandle",B,W.HANDLE)
    free=bind(K,"LocalFree",P,P)
    drive_type=bind(K,"GetDriveTypeW",W.UINT,W.LPCWSTR)
    volume=bind(K,"GetVolumeInformationW",B,W.LPCWSTR,W.LPWSTR,D,C.POINTER(D),C.POINTER(D),C.POINTER(D),W.LPWSTR,D)
    attrs=bind(K,"GetFileAttributesW",D,W.LPCWSTR)
    open_token=bind(A,"OpenProcessToken",B,W.HANDLE,D,C.POINTER(W.HANDLE))
    token_info=bind(A,"GetTokenInformation",B,W.HANDLE,D,P,D,C.POINTER(D))
    named=bind(A,"GetNamedSecurityInfoW",D,W.LPWSTR,D,D,C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P))
    valid_sd=bind(A,"IsValidSecurityDescriptor",B,P)
    control=bind(A,"GetSecurityDescriptorControl",B,P,C.POINTER(W.WORD),C.POINTER(D))
    valid_acl=bind(A,"IsValidAcl",B,P)
    acl_info=bind(A,"GetAclInformation",B,P,P,D,D)
    get_ace=bind(A,"GetAce",B,P,D,C.POINTER(P))
    valid_sid=bind(A,"IsValidSid",B,P)
    sid_len=bind(A,"GetLengthSid",D,P)
    equal=bind(A,"EqualSid",B,P,P)
    sid_from_string=bind(A,"ConvertStringSidToSidW",B,W.LPCWSTR,C.POINTER(P))
    class AclSize(C.Structure):
        _fields_=[("count",D),("used",D),("free",D)]
    class AceHeader(C.Structure):
        _fields_=[("kind",C.c_ubyte),("flags",C.c_ubyte),("size",W.WORD)]
    def need(value,label):
        if not value: raise ValueError("NATIVE_"+label)
    def read_identity():
        handle=W.HANDLE()
        need(open_token(current(),8,C.byref(handle)),"TOKEN")
        try:
            size=D()
            token_info(handle,1,None,0,C.byref(size))
            need(C.get_last_error()==122 and 0<size.value<=65536,"TOKEN_SIZE")
            buf=C.create_string_buffer(size.value)
            need(token_info(handle,1,C.cast(buf,P),size.value,C.byref(size)),"TOKEN_USER")
            sid=P.from_buffer(buf).value
            need(sid and valid_sid(sid),"TOKEN_SID")
            n=sid_len(sid)
            need(8<=n<=68,"TOKEN_SID_SIZE")
            copied=C.create_string_buffer(C.string_at(sid,n))
            return copied
        finally:
            need(close(handle),"TOKEN_CLOSE")
    def sid_literal(value):
        p=P()
        need(sid_from_string(value,C.byref(p)),"SID_LITERAL")
        return p
    def owner_allowed(owner,user,admins):
        return bool(owner and valid_sid(owner) and (equal(owner,user) or equal(owner,admins)))
    def verify(paths):
        need(1<=len(paths)<=MAX_ENTRIES,"COUNT")
        root=_root(paths[0])
        disk=root.anchor
        fs=C.create_unicode_buffer(32)
        need(drive_type(disk)==3 and volume(disk,None,0,None,None,None,fs,len(fs)) and fs.value=="NTFS","FILESYSTEM")
        user_buf=read_identity()
        user=C.cast(user_buf,P)
        admins=sid_literal("S-1-5-32-544")
        try:
            for idx,path in enumerate(paths):
                p=str(path)
                flags=attrs(p)
                need(flags!=0xffffffff and not flags&0x400,"ATTRIBUTES")
                owner=P(); dacl=P(); sd=P()
                rc=named(p,1,0x5,C.byref(owner),None,C.byref(dacl),None,C.byref(sd))
                try:
                    need(rc==0 and sd.value and valid_sd(sd),"READ_SD")
                    flags2=W.WORD(); revision=D()
                    need(control(sd,C.byref(flags2),C.byref(revision)),"SD_CONTROL")
                    need(idx!=0 or flags2.value&0x1000,"ROOT_INHERITANCE")
                    need(flags2.value&0x4 and dacl.value and valid_acl(dacl),"DACL")
                    info=AclSize()
                    need(acl_info(dacl,C.byref(info),C.sizeof(info),2),"ACL_INFO")
                    need(0<info.count<=65535 and 8<=info.used<=65535,"EMPTY_OR_INVALID_DACL")
                    for i in range(info.count):
                        ace=P()
                        need(get_ace(dacl,i,C.byref(ace)) and ace.value,"ACE")
                        need(dacl.value+8<=ace.value<=dacl.value+info.used-8,"ACE_BOUNDS")
                        header=AceHeader.from_address(ace.value)
                        # Fail closed for any non-simple-allow ACE, including object,
                        # callback, deny and unrecognized types. No ACL interpretation cache.
                        need(header.kind==0 and 16<=header.size<=info.used-(ace.value-dacl.value),"ACE_TYPE_SIZE")
                        sid=ace.value+8
                        subcount=C.c_ubyte.from_address(sid+1).value
                        need(subcount<=15 and 8+4*subcount<=header.size-8 and valid_sid(sid),"ACE_SID")
                        need(sid_len(sid)==8+4*subcount and equal(sid,user),"FOREIGN_ACE")
                    need(owner_allowed(owner,user,admins),"OWNER")
                finally:
                    if sd.value: need(not free(sd),"SD_FREE")
        finally:
            need(not free(admins),"SID_FREE")
    verify(paths)


def assert_private_tree(root):
    started=time.monotonic()
    root=_root(root)
    if not root.is_dir():
        raise ValueError("WINPAIR_ROOT")
    paths=[root]
    def walk_error(exc):
        raise ValueError("WINPAIR_WALK_REFUSED") from exc
    # Never recurse into junctions, symlinks or other reparse points.
    for directory,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
        for name in dirs+files:
            path=Path(directory)/name
            st=path.lstat()
            if st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("WINPAIR_REPARSE")
            if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                raise ValueError("WINPAIR_NONREGULAR")
            if stat.S_ISREG(st.st_mode) and st.st_nlink!=1:
                raise ValueError("WINPAIR_HARDLINK")
            paths.append(path)
            if len(paths)>MAX_ENTRIES:
                raise ValueError("WINPAIR_LIMIT")
    _assert_native_paths(paths)
    print(f"WINPAIR_ACL_TIMING entries={len(paths)} elapsed_ms={int((time.monotonic()-started)*1000)}",flush=True)


def mkdir_private_child(parent, name):
    """Create only an exclusive child of an already attested LAB tree."""
    parent=Path(parent)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}",name) or name in (".","..") or name.endswith("."):
        raise ValueError("WINPAIR_CHILD_NAME")
    base=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    root=next((p for p in (parent,*parent.parents) if p.parent==base),None)
    if root is None or parent.resolve(strict=True)!=parent or not parent.is_dir():
        raise ValueError("WINPAIR_CHILD_PARENT")
    root=_root(root)
    assert_private_tree(root)
    child=parent/name
    # On Python 3.12.4+ mode 0700 creates a separate Windows DACL.
    # Inherit the attested parent DACL instead; do not repair foreign ACEs.
    child.mkdir(exist_ok=False)
    try:
        assert_private_tree(root)
    except BaseException:
        child.rmdir()
        raise
    return child


@contextmanager
def private_tempdir(*,prefix,dir):
    child=mkdir_private_child(dir,prefix+uuid4().hex)
    try:
        yield child
    finally:
        shutil.rmtree(child)
        if os.path.lexists(child):
            raise RuntimeError("WINPAIR_TEMP_CLEANUP")


def guard_pair(root):
    root=_root(root)
    data=root/"data"
    if (os.environ.get("DC_LAB_ROOT")!=str(root)
            or os.environ.get("ENVIRONMENT")!="e2e_install_rehearsal"
            or os.environ.get("DIGITALCROWN_ISOLATED_RUNTIME")!="true"
            or os.environ.get("DIGITALCROWN_USER_DATA_DIR")!=str(data)
            or os.environ.get("MEDIA_ROOT")!=str(root/"rehearsal-media")
            or os.environ.get("DATABASE_URL")!=f"sqlite:///{root/'fresh-rehearsal.db'}"):
        raise ValueError("WINPAIR_CONFIG")
    from backend.core.runtime_safety import is_explicitly_isolated
    if not is_explicitly_isolated(os.environ["DATABASE_URL"]):
        raise ValueError("WINPAIR_ATTESTATION")
    assert_private_tree(root)
    for p in (data,data/"media",data/"backups"):
        if not p.is_dir():
            raise ValueError("WINPAIR_DIRECTORY")
    from backend.core.paths import AppPaths
    if AppPaths.get_user_data_dir()!=data:
        raise ValueError("WINPAIR_PATH")
    return data
