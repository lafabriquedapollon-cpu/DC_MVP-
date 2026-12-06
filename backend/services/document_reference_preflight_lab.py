"""Bounded preview-reference classifier, not a production cleanup callback.

Run only on guarded isolated SQLCipher copies with a quiescent runtime.
Absence of a known reference is NOT permission to delete or restore.
"""
from pathlib import PurePosixPath
from urllib.parse import unquote
import re

MAX_ROWS = 10000
MAX_VALUE = 65536


def _basename(value):
    if not isinstance(value, str) or not 0 < len(value) <= MAX_VALUE:
        raise ValueError("PREVIEW_REFERENCE_VALUE")
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("PREVIEW_REFERENCE_CONTROL")
    for _ in range(3):
        value = unquote(value, errors="strict")
    return value.replace("\\", "/").casefold()


def classify(conn, path):
    """Classify known archive, thumbnail, validation and draft references.

    No content, path or patient information is returned. Missing expected
    candidate schema, SQL error, invalid input and bounds all fail closed.
    """
    try:
        if not isinstance(path, str) or not re.fullmatch(
                r"static/documents/cycle-previews-v1/preview-[a-z0-9_]+/[0-9]{4}/(?:0[1-9]|1[0-2])/[A-Za-z0-9_.-]+\.pdf", path):
            return "HOLD_UNQUALIFIED"
        name = PurePosixPath(path).name.casefold()
        if not conn.execute("PRAGMA cipher_version").fetchone() or conn.execute("PRAGMA query_only").fetchone() != (1,):
            return "HOLD_UNQUALIFIED"
        for table, cols, status in (
                ("document_archives", "file_path,thumbnail_path", "HOLD_ARCHIVE"),
                ("document_validation_v15", "preview_path", "HOLD_PROOF"),
                ("document_drafts_v15", "payload_json", "HOLD_DRAFT")):
            rows = conn.execute(f"SELECT {cols} FROM {table} LIMIT {MAX_ROWS+1}").fetchall()
            if len(rows) > MAX_ROWS:
                return "HOLD_UNQUALIFIED"
            for row in rows:
                for value in row:
                    if value is None:
                        continue
                    if name in _basename(value):
                        return status
        return "NO_KNOWN_REFERENCE"
    except Exception:
        return "HOLD_UNQUALIFIED"
