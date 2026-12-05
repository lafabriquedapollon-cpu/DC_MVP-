"""Linux LAB-only pinned PDF I/O. No generic archive writer or path overwrite.

Detect observed substitution/tamper; not a sandbox against a hostile same-UID
process or a guarantee of atomicity between filesystem and SQL commit.
"""
import os
import stat
from hashlib import sha256

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC if os.name == "posix" else 0


def _identity(st):
    return st.st_dev, st.st_ino


def _file_state(st):
    return (*_identity(st), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink)


def _parts(root, path):
    parts = path.relative_to(root).parts
    if not parts or any(p in ("", ".", "..") or "/" in p or "\\" in p or ":" in p for p in parts):
        raise ValueError("Invalid relative path")
    return parts


class PinnedPDF:
    def __init__(self, root, path):
        self.root = root
        self.parts = _parts(root, path)
        self.dirs = []
        self.fd = None
        self.initial = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            os.close(self.fd)
        for fd in reversed(self.dirs):
            os.close(fd)

    def _open_parents(self, create):
        self.dirs.append(os.open(self.root, DIR_FLAGS))
        for name in self.parts[:-1]:
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=self.dirs[-1])
                except FileExistsError:
                    pass
            self.dirs.append(os.open(name, DIR_FLAGS, dir_fd=self.dirs[-1]))

    def _verify_chain(self):
        fresh = []
        try:
            fresh.append(os.open(self.root, DIR_FLAGS))
            for name in self.parts[:-1]:
                fresh.append(os.open(name, DIR_FLAGS, dir_fd=fresh[-1]))
            if len(fresh) != len(self.dirs) or any(
                    _identity(os.fstat(a)) != _identity(os.fstat(b))
                    for a, b in zip(fresh, self.dirs)):
                raise RuntimeError("Archive parent identity changed")
            if self.fd is not None:
                linked = os.stat(self.parts[-1], dir_fd=fresh[-1], follow_symlinks=False)
                if not stat.S_ISREG(linked.st_mode) or _file_state(linked) != _file_state(os.fstat(self.fd)):
                    raise RuntimeError("Archive path identity changed")
        finally:
            for fd in reversed(fresh):
                os.close(fd)

    def create(self, content):
        self._open_parents(create=True)
        self._verify_chain()
        self.fd = os.open(self.parts[-1], os.O_RDWR | os.O_CREAT | os.O_EXCL |
                          os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.dirs[-1])
        view = memoryview(content)
        while view:
            written = os.write(self.fd, view)
            if written <= 0:
                raise OSError("Short PDF write")
            view = view[written:]
        self.initial = _file_state(os.fstat(self.fd))
        self.verify(len(content), sha256(content).hexdigest())

    def open_existing(self):
        self._open_parents(create=False)
        self.fd = os.open(self.parts[-1], os.O_RDONLY | os.O_NOFOLLOW |
                          os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=self.dirs[-1])
        self.initial = _file_state(os.fstat(self.fd))

    def verify(self, size, digest):
        self._verify_chain()
        before = os.fstat(self.fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size != size or _file_state(before) != self.initial):
            raise RuntimeError("Archive file state changed")
        os.lseek(self.fd, 0, os.SEEK_SET)
        remaining = size + 1
        hasher = sha256()
        count = 0
        while remaining:
            chunk = os.read(self.fd, min(remaining, 65536))
            if not chunk:
                break
            count += len(chunk)
            remaining -= len(chunk)
            hasher.update(chunk)
        if count != size or hasher.hexdigest() != digest or _file_state(os.fstat(self.fd)) != self.initial:
            raise RuntimeError("Archive bytes changed")
        self._verify_chain()

    def sync(self, size, digest):
        self.verify(size, digest)
        os.fsync(self.fd)
        for fd in reversed(self.dirs):
            os.fsync(fd)
        self.verify(size, digest)


# Keep POSIX implementation unchanged; Windows uses native Win32 handles.
if os.name == "nt":
    from backend.services.document_issue_windows_filesystem_v15 import WindowsPinnedPDF as PinnedPDF


def supported_platform():
    return os.name == "nt" or (os.name == "posix" and hasattr(os, "O_NOFOLLOW"))
