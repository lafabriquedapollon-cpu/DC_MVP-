"""J4 Windows diagnostic only: Win32 sharing and durability primitives.

No clinical data, application database, route, product change or runtime activation.
The runner is disposable. Directory flush is characterized, not assumed.
"""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
import hashlib
import msvcrt
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

assert os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
K = C.WinDLL("kernel32", use_last_error=True)
K.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
K.CreateFileW.restype = W.HANDLE
K.CloseHandle.argtypes = [W.HANDLE]
K.CloseHandle.restype = W.BOOL
K.FlushFileBuffers.argtypes = [W.HANDLE]
K.FlushFileBuffers.restype = W.BOOL
K.GetFileInformationByHandle.argtypes = [W.HANDLE, W.LPVOID]
K.GetFileInformationByHandle.restype = W.BOOL

INVALID = C.c_void_p(-1).value
READ = 0x80000000
WRITE = 0x40000000
ATTR = 0x80
SHARE_READ, SHARE_WRITE = 1, 2
CREATE_NEW, OPEN_EXISTING = 1, 3
REPARSE, BACKUP, THROUGH = 0x00200000, 0x02000000, 0x80000000
REPARSE_ATTRIBUTE, DIRECTORY_ATTRIBUTE = 0x400, 0x10

class Info(C.Structure):
    _fields_ = [("attributes",W.DWORD),("created",W.FILETIME),("accessed",W.FILETIME),
                ("written",W.FILETIME),("volume",W.DWORD),("size_hi",W.DWORD),
                ("size_lo",W.DWORD),("links",W.DWORD),("id_hi",W.DWORD),("id_lo",W.DWORD)]

def info(handle):
    value = Info()
    if not K.GetFileInformationByHandle(handle,C.byref(value)):
        raise C.WinError(C.get_last_error())
    return value

def open_handle(path, access, share, mode=OPEN_EXISTING, flags=REPARSE):
    handle = K.CreateFileW(str(path), access, share, None, mode, flags, None)
    if handle == INVALID:
        raise C.WinError(C.get_last_error())
    return handle

@contextmanager
def opened(path, access, share, mode=OPEN_EXISTING, flags=REPARSE):
    handle = open_handle(path,access,share,mode,flags)
    try:
        yield handle
    finally:
        if not K.CloseHandle(handle):
            raise C.WinError(C.get_last_error())

def identity(value):
    return value.volume,value.id_hi,value.id_lo

def deny(call, codes):
    try:
        call()
    except OSError as error:
        assert error.winerror in codes, error.winerror
    else:
        raise AssertionError("Expected Win32 rejection")

def child(mode, path, other):
    # Use native APIs for the competing operation so the rejection code is
    # captured directly, not translated through the CRT's errno mapping.
    code = """import ctypes as C,sys
from ctypes import wintypes as W
mode,p,q=sys.argv[1:]
k=C.WinDLL('kernel32',use_last_error=True)
k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
k.CreateFileW.restype=W.HANDLE
k.CloseHandle.argtypes=[W.HANDLE]
k.CloseHandle.restype=W.BOOL
k.DeleteFileW.argtypes=[W.LPCWSTR]
k.DeleteFileW.restype=W.BOOL
k.MoveFileW.argtypes=[W.LPCWSTR,W.LPCWSTR]
k.MoveFileW.restype=W.BOOL
k.CreateHardLinkW.argtypes=[W.LPCWSTR,W.LPCWSTR,W.LPVOID]
k.CreateHardLinkW.restype=W.BOOL
if mode=='write':
    h=k.CreateFileW(p,0x40000000,7,None,3,0x00200000,None)
    if h==C.c_void_p(-1).value:
        print('DENIED',C.get_last_error())
    else:
        assert k.CloseHandle(h)
        print('APPLIED')
else:
    if mode=='delete': ok=k.DeleteFileW(p)
    elif mode=='rename': ok=k.MoveFileW(p,q)
    elif mode=='link': ok=k.CreateHardLinkW(q,p,None)
    else: raise AssertionError(mode)
    print('APPLIED' if ok else 'DENIED '+str(C.get_last_error()))
"""
    proc = subprocess.run([sys.executable,"-I","-c",code,mode,str(path),str(other)],
                          capture_output=True,text=True,timeout=20)
    assert proc.returncode == 0, "Child probe failed"
    result = proc.stdout.strip()
    assert result == "APPLIED" or result in {"DENIED 5","DENIED 32","DENIED 33"}, result
    return result

def main():
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="dc-j4-win-probe-",dir=runner) as name:
        lab = Path(name)
        parent = lab/"archive"
        parent.mkdir()
        target = parent/"synthetic.pdf"
        other = lab/"other"
        content = b"%PDF-1.4 synthetic Win32 primitive only\n"
        # Attribute-only opens do not reliably participate in share arbitration.
        with opened(parent, READ, SHARE_READ|SHARE_WRITE,flags=REPARSE|BACKUP) as directory:
            first = info(directory)
            assert first.attributes & DIRECTORY_ATTRIBUTE and not first.attributes & REPARSE_ATTRIBUTE
            print("J4WIN_DIRECTORY_IDENTITY_PASS",flush=True)
            handle = open_handle(target,READ|WRITE,0,CREATE_NEW,REPARSE|THROUGH)
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_BINARY|os.O_RDWR)
            except BaseException:
                K.CloseHandle(handle)
                raise
            with os.fdopen(fd,"w+b") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
                native = msvcrt.get_osfhandle(stream.fileno())
                assert K.FlushFileBuffers(native)
                state = info(native)
                assert not state.attributes & (DIRECTORY_ATTRIBUTE|REPARSE_ATTRIBUTE) and state.links == 1
                stream.seek(0)
                assert hashlib.sha256(stream.read()).digest() == hashlib.sha256(content).digest()
                print("J4WIN_EXCLUSIVE_FILE_FLUSH_HASH_PASS",flush=True)
                for mode in ("write","delete","rename"):
                    assert child(mode,target,other).startswith("DENIED "),mode
                print("J4WIN_COMPETING_WRITE_DELETE_RENAME_DENIED_PASS",flush=True)
                # A link may be creatable despite sharing restrictions. Observe
                # and require detectable link count rather than assume prevention.
                outcome = child("link",target,other)
                if outcome == "APPLIED":
                    assert info(native).links == 2
                    print("J4WIN_HARDLINK_DETECTED",flush=True)
                else:
                    assert info(native).links == 1
                    print("J4WIN_HARDLINK_DENIED",flush=True)
            if other.exists():
                other.unlink()
            assert child("rename",parent,other).startswith("DENIED ")
            with opened(parent,READ,SHARE_READ|SHARE_WRITE,flags=REPARSE|BACKUP) as again:
                assert identity(info(again)) == identity(first)
            print("J4WIN_PARENT_RENAME_DENIED_PASS",flush=True)
        # Independent negative control: deliberately allow a directory rename,
        # replace its old name, then reject the changed identity. This is a
        # diagnostic of the fallback detection, not permission to continue I/O.
        probe = lab/"mutable-parent"
        displaced = lab/"displaced-parent"
        probe.mkdir()
        with opened(probe, READ, SHARE_READ|SHARE_WRITE|4,flags=REPARSE|BACKUP) as pinned:
            original = identity(info(pinned))
            assert child("rename",probe,displaced) == "APPLIED"
            probe.mkdir()
            with opened(probe,READ,SHARE_READ|SHARE_WRITE,flags=REPARSE|BACKUP) as replacement:
                assert identity(info(replacement)) != original
                assert identity(info(pinned)) == original
            assert not list(probe.iterdir()) and not list(displaced.iterdir())
            print("J4WIN_PARENT_SUBSTITUTION_IDENTITY_PASS",flush=True)
        # Collision: must be refused without changing existing bytes.
        def collide():
            with opened(target,READ|WRITE,0,CREATE_NEW,REPARSE|THROUGH):
                pass
        deny(collide,{80,183})
        assert target.read_bytes() == content
        print("J4WIN_CREATE_NEW_COLLISION_PASS",flush=True)
        # Use a directory junction, no symlink privilege requirement.
        destination = lab/"sentinel"
        destination.mkdir()
        junction = lab/"junction"
        proc = subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(junction),str(destination)],
                              capture_output=True,timeout=20)
        assert proc.returncode == 0,"Junction creation failed"
        try:
            with opened(junction,ATTR,SHARE_READ|SHARE_WRITE,flags=REPARSE|BACKUP) as link:
                assert info(link).attributes & REPARSE_ATTRIBUTE
            assert not list(destination.iterdir())
            print("J4WIN_JUNCTION_IDENTIFIED_PASS",flush=True)
        finally:
            os.rmdir(junction)
        # Characterization only. No directory durability claim from file flush.
        try:
            with opened(parent,READ|WRITE,SHARE_READ|SHARE_WRITE,flags=REPARSE|BACKUP) as directory:
                if K.FlushFileBuffers(directory):
                    print("J4WIN_DIRECTORY_FLUSH_RETURNED_SUCCESS",flush=True)
                else:
                    print("J4WIN_DIRECTORY_FLUSH_UNSUPPORTED_CODE="+str(C.get_last_error()),flush=True)
        except OSError as exc:
            print("J4WIN_DIRECTORY_OPEN_WRITE_DENIED_CODE="+str(exc.winerror),flush=True)
    assert not lab.exists()
    print("J4WIN_CLEANUP_PASS",flush=True)
    print("J4WIN_DIAGNOSTIC_COMPLETE_NOT_QUALIFICATION",flush=True)

if __name__ == "__main__":
    main()
