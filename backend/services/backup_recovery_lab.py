"""J4.3-B: independent, point-bound recovery envelope, synthetic offline LAB only.
No runtime key install, activation, key rotation, cloud storage or real secrets.
Uses the existing cabinet bundle scrypt KDF and existing AES-GCM primitive;
small secret payload remains in memory, never in a plaintext staging file.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import stat
from tempfile import TemporaryDirectory

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from backend.services import backup_pair_lab as pair
from backend.services import cabinet_bundle as bundle

FORMAT = "digital-crown-recovery-lab-v1"
MAX_ENVELOPE = 8192


@dataclass(frozen=True, repr=False)
class RecoveryMaterial:
    backup_key: bytes
    sqlcipher_passphrase: str
    master_hex: str


def _hex(value, error):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError(error)
    return value


def _transfer(path: Path) -> Path:
    if os.name == "nt":
        from backend.services import windows_pair_acl_lab as acl
        path = acl._root(path)
        if not path.name.startswith("dc-j41-win-transfer-") or not path.is_dir():
            raise ValueError("RECOVERY_TRANSFER_ROOT")
        acl.assert_private_tree(path)
        return path
    if os.name != "posix" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("RECOVERY_LAB_ONLY")
    base = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    path = Path(path)
    if (path.is_symlink() or path.resolve(strict=True).parent != base
            or not path.name.startswith("dc-j43b-")
            or not path.is_dir() or stat.S_IMODE(path.stat().st_mode) != 0o700):
        raise ValueError("RECOVERY_TRANSFER_ROOT")
    return path.resolve(strict=True)


def _private_regular(path: Path, limit: int) -> None:
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or (os.name == "nt" and st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            or (os.name != "nt" and stat.S_IMODE(st.st_mode) != 0o600)
            or not 0 < st.st_size <= limit):
        raise ValueError("RECOVERY_PRIVATE_FILE")


def _read(path: Path, limit: int) -> bytes:
    _private_regular(path, limit)
    before = path.lstat()
    flags = os.O_RDONLY | os.O_NOFOLLOW if os.name != "nt" else os.O_RDONLY | os.O_BINARY
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
                or (os.name != "nt" and stat.S_IMODE(st.st_mode) != 0o600)
                or (os.name == "nt" and ((st.st_dev, st.st_ino) != (before.st_dev, before.st_ino)
                    or st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT))):
            raise ValueError("RECOVERY_PRIVATE_FILE")
        value = f.read(limit + 1)
    if not 0 < len(value) <= limit:
        raise ValueError("RECOVERY_FILE_LIMIT")
    return value


def _material(key: bytes, passphrase: str, master: str) -> RecoveryMaterial:
    if len(key) != 44:
        raise ValueError("RECOVERY_BACKUP_KEY")
    try:
        Fernet(key)
        if base64.urlsafe_b64encode(base64.urlsafe_b64decode(key)) != key:
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError("RECOVERY_BACKUP_KEY") from None
    return RecoveryMaterial(key, _hex(passphrase, "RECOVERY_SQLCIPHER_KEY"),
                            _hex(master, "RECOVERY_MASTER_KEY"))


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _unb64(value, length=None) -> bytes:
    try:
        result = base64.b64decode(value, validate=True)
        if _b64(result) != value or (length is not None and len(result) != length):
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise ValueError("RECOVERY_ENCODING") from None


def _identity(cabinet_id, pair_id, pair_sha256):
    return {"format": FORMAT, "cabinet": pair._identity(cabinet_id),
            "pair": pair._identity(pair_id), "pair_sha256": _hex(pair_sha256, "RECOVERY_PAIR_HASH")}


def _header(identity, salt, nonce):
    return {**identity, "kdf": "scrypt", "n": bundle.KDF_N, "r": bundle.KDF_R,
            "p": bundle.KDF_P, "cipher": "AES-256-GCM", "salt": _b64(salt), "nonce": _b64(nonce)}


def _decode(raw: bytes, identity: dict, code: str) -> RecoveryMaterial:
    _hex(code, "RECOVERY_CODE_FORMAT")
    if not 0 < len(raw) <= MAX_ENVELOPE:
        raise ValueError("RECOVERY_ENVELOPE_LIMIT")
    try:
        doc = json.loads(raw)
        if not isinstance(doc, dict) or bundle._canonical_json(doc) != raw:
            raise ValueError("RECOVERY_CANONICAL")
        header = _header(identity, _unb64(doc.get("salt"), bundle.SALT_BYTES),
                         _unb64(doc.get("nonce"), bundle.NONCE_BYTES))
        if set(doc) != set(header) | {"ciphertext"} or any(doc[k] != v for k, v in header.items()):
            raise ValueError("RECOVERY_IDENTITY")
        # Canonical comparison also rejects boolean/numeric alias encodings.
        if bundle._canonical_json({k: doc[k] for k in header}) != bundle._canonical_json(header):
            raise ValueError("RECOVERY_IDENTITY")
        key = bundle._derive_key(code, _unb64(header["salt"], bundle.SALT_BYTES))
        plain = AESGCM(key).decrypt(_unb64(header["nonce"], bundle.NONCE_BYTES),
                                   _unb64(doc["ciphertext"]), bundle._canonical_json(header))
        value = json.loads(plain)
        if (not isinstance(value, dict) or set(value) != {"backup_key", "sqlcipher", "master"}
                or bundle._canonical_json(value) != plain):
            raise ValueError("RECOVERY_PAYLOAD")
        return _material(value["backup_key"].encode("ascii"), value["sqlcipher"], value["master"])
    except InvalidTag:
        raise ValueError("RECOVERY_AUTHENTICATION") from None
    except (KeyError, AttributeError, TypeError, UnicodeError, json.JSONDecodeError):
        raise ValueError("RECOVERY_ENVELOPE_INVALID") from None


def _pair_path(directory, pair_id, expected_hash):
    path = directory / f"pair-{pair._identity(pair_id)}.zip"
    _private_regular(path, 3 * pair.MAX_BYTES + MAX_ENVELOPE)
    if pair.archive._sha256(path) != expected_hash:
        raise ValueError("RECOVERY_PAIR_MISMATCH")
    return path


def open_envelope(transfer: Path, *, cabinet_id: str, pair_id: str,
                  pair_sha256: str, recovery_code: str) -> RecoveryMaterial:
    transfer = _transfer(transfer)
    identity = _identity(cabinet_id, pair_id, pair_sha256)
    _pair_path(transfer, pair_id, pair_sha256)
    return _decode(_read(transfer / "recovery.json", MAX_ENVELOPE), identity, recovery_code)


def create_envelope(root: Path, transfer: Path, *, cabinet_id: str, pair_id: str,
                    pair_sha256: str, passphrase: str, recovery_code: str) -> dict:
    data = pair._guard(root)
    transfer = _transfer(transfer)
    if transfer == root.resolve():
        raise ValueError("RECOVERY_NOT_INDEPENDENT")
    identity = _identity(cabinet_id, pair_id, pair_sha256)
    _hex(recovery_code, "RECOVERY_CODE_FORMAT")
    target = transfer / "recovery.json"
    if os.path.lexists(target):
        raise FileExistsError("RECOVERY_ENVELOPE_EXISTS")
    _pair_path(data / "backups", pair_id, pair_sha256)
    _pair_path(transfer, pair_id, pair_sha256)
    material = _material(_read(data / "backup.key", 44), passphrase,
                         os.environ.get("CABINET_MASTER_KEY_HEX"))
    if recovery_code in (material.sqlcipher_passphrase, material.master_hex):
        raise ValueError("RECOVERY_CODE_NOT_INDEPENDENT")
    pair.verify_pair(root, cabinet_id=cabinet_id, pair_id=pair_id, passphrase=passphrase)
    if (_read(data / "backup.key", 44) != material.backup_key
            or os.environ.get("CABINET_MASTER_KEY_HEX") != material.master_hex):
        raise ValueError("RECOVERY_SOURCE_CHANGED")
    salt, nonce = secrets.token_bytes(bundle.SALT_BYTES), secrets.token_bytes(bundle.NONCE_BYTES)
    header = _header(identity, salt, nonce)
    plain = bundle._canonical_json({"backup_key": material.backup_key.decode("ascii"),
                                    "sqlcipher": material.sqlcipher_passphrase, "master": material.master_hex})
    key = bundle._derive_key(recovery_code, salt)
    raw = bundle._canonical_json({**header, "ciphertext": _b64(AESGCM(key).encrypt(
        nonce, plain, bundle._canonical_json(header)))})
    if _decode(raw, identity, recovery_code) != material:
        raise ValueError("RECOVERY_PREPUBLICATION")
    if os.name == "nt":
        from backend.services.windows_pair_acl_lab import private_tempdir
        scratch = private_tempdir(prefix=".recovery-", dir=transfer)
    else:
        scratch = TemporaryDirectory(prefix=".recovery-", dir=transfer)
    with scratch as temp:
        staged = Path(temp) / "envelope"
        with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.link(staged, target)
        staged.unlink()
        if open_envelope(transfer, cabinet_id=cabinet_id, pair_id=pair_id,
                         pair_sha256=pair_sha256, recovery_code=recovery_code) != material:
            raise ValueError("RECOVERY_POSTPUBLICATION")
        if os.name == "nt":
            with target.open("r+b") as published:
                os.fsync(published.fileno())
            status = "LAB_RECOVERY_WINDOWS_READBACK_VERIFIED"
        else:
            fd = os.open(transfer, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            status = "LAB_RECOVERY_ENVELOPE_VERIFIED"
    return {"status": status, "pair": pair_id,
            "pair_sha256": pair_sha256, "cabinet_recovery_verified": False}
