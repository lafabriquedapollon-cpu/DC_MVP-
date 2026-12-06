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


def assert_private_tree(root):
    started=time.monotonic()
    root=_root(root)
    paths=[root]
    # Never recurse into junctions, symlinks or other reparse points.
    for directory,dirs,files in os.walk(root,followlinks=False):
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
    _powershell("""
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
    $stage='CHECK_FILESYSTEM'
    $drive=New-Object IO.DriveInfo([IO.Path]::GetPathRoot($paths[0]))
    if ($drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') { throw 'FILESYSTEM' }
    foreach ($p in $paths) {
      $stage='READ_ACL'
      $sections=[Security.AccessControl.AccessControlSections]::Access -bor [Security.AccessControl.AccessControlSections]::Owner
      $stage='READ_ATTRIBUTES'
      $attrs=[System.IO.File]::GetAttributes([string]$p)
      if (($attrs -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'REPARSE' }
      if (($attrs -band [System.IO.FileAttributes]::Directory) -ne 0) {
        $stage='READ_DIRECTORY_ACL'
        $a=[System.IO.Directory]::GetAccessControl([string]$p,$sections)
      } else {
        $stage='READ_FILE_ACL'
        $a=[System.IO.File]::GetAccessControl([string]$p,$sections)
      }
      $stage='CHECK_ROOT_INHERITANCE'
      if ($p -eq $paths[0] -and -not $a.AreAccessRulesProtected) { throw 'ROOT_INHERITANCE' }
      $stage='CHECK_RULES'
      $rules=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
      if ($rules.Count -eq 0) { throw 'EMPTY_DACL' }
      foreach ($r in $rules) {
        if ($r.IdentityReference.Value -ne $sid.Value -or $r.AccessControlType -ne 'Allow') { throw 'FOREIGN_ACE' }
      }
      $stage='CHECK_OWNER'
      if ($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -notin @($sid.Value,'S-1-5-32-544')) { throw 'OWNER' }
    }
    Write-Output OK
    """,paths)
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
