"""Native Windows LAB pinned PDF storage. No production route or authority.

Pin every ancestor on a local drive with real read access and no delete sharing;
reject reparse points, unsafe names, changed identity, links and wrong bytes.
Flush failure is fatal. Not an atomic SQL/filesystem transaction or protection
against an administrator, raw volume writes or power failure.
"""
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import msvcrt
import os
from pathlib import Path, PureWindowsPath
import stat

K = C.WinDLL("kernel32", use_last_error=True)
K.CreateFileW.argtypes = [W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
K.CreateFileW.restype = W.HANDLE
K.CloseHandle.argtypes = [W.HANDLE]
K.CloseHandle.restype = W.BOOL
K.FlushFileBuffers.argtypes = [W.HANDLE]
K.FlushFileBuffers.restype = W.BOOL
K.GetFileInformationByHandle.argtypes = [W.HANDLE,W.LPVOID]
K.GetFileInformationByHandle.restype = W.BOOL
K.GetDriveTypeW.argtypes = [W.LPCWSTR]
K.GetDriveTypeW.restype = W.UINT
READ, WRITE, ATTR = 0x80000000,0x40000000,0x80
SHARE_RW = 3
REPARSE, BACKUP, THROUGH = 0x00200000,0x02000000,0x80000000
INVALID = C.c_void_p(-1).value
REPARSE_ATTRIBUTE, DIRECTORY_ATTRIBUTE = 0x400,0x10

class Info(C.Structure):
    _fields_ = [("attributes",W.DWORD),("created",W.FILETIME),("accessed",W.FILETIME),
                ("written",W.FILETIME),("volume",W.DWORD),("size_hi",W.DWORD),
                ("size_lo",W.DWORD),("links",W.DWORD),("id_hi",W.DWORD),("id_lo",W.DWORD)]

def _info(handle):
    value = Info()
    if not K.GetFileInformationByHandle(handle,C.byref(value)):
        raise C.WinError(C.get_last_error())
    return value

def _identity(value):
    return value.volume,value.id_hi,value.id_lo

def _state(value):
    return (*_identity(value),value.attributes,value.links,
            (value.size_hi<<32)|value.size_lo,
            value.created.dwHighDateTime,value.created.dwLowDateTime,
            value.written.dwHighDateTime,value.written.dwLowDateTime)

def _open(path, access, share, mode=3, flags=REPARSE):
    h = K.CreateFileW(str(path),access,share,None,mode,flags,None)
    if h == INVALID:
        raise C.WinError(C.get_last_error())
    return h

def _close(h):
    if not K.CloseHandle(h):
        raise C.WinError(C.get_last_error())

def _dir(path):
    h = _open(path,READ,SHARE_RW,flags=REPARSE|BACKUP)
    try:
        v = _info(h)
        if not v.attributes & DIRECTORY_ATTRIBUTE or v.attributes & REPARSE_ATTRIBUTE:
            raise RuntimeError("Unsafe Windows directory")
        return h
    except BaseException:
        _close(h)
        raise

def _name(part):
    if (not part or part in (".","..") or part.endswith((".", " "))
            or any(ord(c)<32 or c in '<>:"/\\|?*' for c in part)
            or PureWindowsPath(part).is_reserved()):
        raise ValueError("Unsafe Windows path component")

class WindowsPinnedPDF:
    def __init__(self, root, path):
        self.root = Path(root)
        self.path = Path(path)
        self.parts = self.path.relative_to(self.root).parts
        if not self.parts or not self.root.is_absolute() or len(self.root.drive)!=2:
            raise ValueError("Local drive path required")
        if K.GetDriveTypeW(self.root.anchor) != 3:
            raise ValueError("Fixed local drive required")
        for part in self.path.parts[1:]:
            _name(part)
        self.dirs = []
        self.fd = None
        self.initial = None

    def __enter__(self):
        return self

    def __exit__(self,*_):
        try:
            if self.fd is not None:
                os.close(self.fd)
        finally:
            for _, h in reversed(self.dirs):
                _close(h)

    def _parents(self, create):
        # Pin from drive root before opening each descendant. Never traverse a
        # newly created component until its own no-follow handle is validated.
        p = Path(self.root.anchor)
        self.dirs.append((p,_dir(p)))
        for name in self.path.parts[1:-1]:
            p = p/name
            if create and p != self.root and p.is_relative_to(self.root):
                try:
                    p.mkdir()
                except FileExistsError:
                    pass
            self.dirs.append((p,_dir(p)))
        self._verify_chain()

    def _verify_chain(self):
        for p,h in self.dirs:
            fresh = _dir(p)
            try:
                if _identity(_info(fresh)) != _identity(_info(h)):
                    raise RuntimeError("Windows parent identity changed")
            finally:
                _close(fresh)
        if self.fd is not None:
            # Attribute-only handle is used solely for identity comparison,
            # not as a lock. The real file handle retains exclusive sharing.
            h = _open(self.path,ATTR,7)
            try:
                if _state(_info(h)) != _state(_info(msvcrt.get_osfhandle(self.fd))):
                    raise RuntimeError("Windows file path identity changed")
            finally:
                _close(h)

    def _file(self, create):
        self._parents(create)
        h = _open(self.path,READ|WRITE if create else READ,0,1 if create else 3,
                  REPARSE|THROUGH if create else REPARSE)
        try:
            v = _info(h)
            if v.attributes & (REPARSE_ATTRIBUTE|DIRECTORY_ATTRIBUTE) or v.links != 1:
                raise RuntimeError("Unsafe Windows PDF")
            self.fd = msvcrt.open_osfhandle(h,os.O_BINARY|(os.O_RDWR if create else os.O_RDONLY))
        except BaseException:
            _close(h)
            raise

    def create(self,content):
        self._file(True)
        view = memoryview(content)
        while view:
            count = os.write(self.fd,view)
            if count <= 0:
                raise OSError("Short PDF write")
            view = view[count:]
        # Windows last-write time may be finalized only after closing the
        # writer. Use handle identity/size/link state and exact digest.
        self.initial = self._stable_state()
        self.verify(len(content),sha256(content).hexdigest())

    def open_existing(self):
        self._file(False)
        self.initial = self._stable_state()

    def _stable_state(self):
        v = _info(msvcrt.get_osfhandle(self.fd))
        if v.attributes & (REPARSE_ATTRIBUTE|DIRECTORY_ATTRIBUTE) or v.links != 1:
            raise RuntimeError("Unsafe Windows PDF")
        return (*_identity(v),v.attributes,v.links,(v.size_hi<<32)|v.size_lo)

    def verify(self,size,digest):
        self._verify_chain()
        if self._stable_state() != self.initial or self.initial[-1] != size:
            raise RuntimeError("Windows PDF state changed")
        os.lseek(self.fd,0,os.SEEK_SET)
        remaining = size+1
        h = sha256()
        count = 0
        while remaining:
            data = os.read(self.fd,min(remaining,65536))
            if not data:
                break
            h.update(data)
            count += len(data)
            remaining -= len(data)
        if count != size or h.hexdigest()!=digest or self._stable_state()!=self.initial:
            raise RuntimeError("Windows PDF bytes changed")
        self._verify_chain()

    def sync(self,size,digest):
        self.verify(size,digest)
        if not K.FlushFileBuffers(msvcrt.get_osfhandle(self.fd)):
            raise C.WinError(C.get_last_error())
        # Flush media root and below; no attempt to flush whole drive.
        for p,pinned in reversed(self.dirs):
            if not p.is_relative_to(self.root):
                continue
            h = _open(p,READ|WRITE,SHARE_RW,flags=REPARSE|BACKUP)
            try:
                if _identity(_info(h)) != _identity(_info(pinned)):
                    raise RuntimeError("Windows flush target changed")
                if not K.FlushFileBuffers(h):
                    raise C.WinError(C.get_last_error())
            finally:
                _close(h)
        self.verify(size,digest)


def read_verified_asset(root, path, limit=20*1024*1024):
    """Read immutable renderer resources with native identity on the same handle.

    No writes. Hold directory and file handles through the final verification.
    The returned state includes native creation/last-write timestamps.
    """
    with WindowsPinnedPDF(root, path) as pinned:
        pinned.open_existing()
        native = msvcrt.get_osfhandle(pinned.fd)
        before = _state(_info(native))
        size = pinned.initial[-1]
        if size < 0 or size > limit:
            raise ValueError("Resource size invalid")
        data = bytearray()
        while len(data) <= size:
            chunk = os.read(pinned.fd, min(65536,size+1-len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != size:
            raise RuntimeError("Resource size changed")
        digest = sha256(data).hexdigest()
        pinned.verify(size,digest)
        if _state(_info(native)) != before:
            raise RuntimeError("Resource identity changed")
        return bytes(data), before
