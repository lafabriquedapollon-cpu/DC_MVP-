"""Retention exclusively for completed cycle-preview PDFs."""
from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path

from backend.services.document_preview_token import PREVIEW_TOKEN_TTL_SECONDS

ROOT_NAME = "cycle-previews-v1"
MARKER = ".preview-expiry.json"
GRACE_SECONDS = 60
SWEEP_INTERVAL_SECONDS = 60


def _plain(path: Path) -> bool:
    return not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()


def _root(documents_dir, *, create=False):
    docs = Path(documents_dir)
    root = docs / ROOT_NAME
    if not _plain(docs) or not _plain(root):
        raise ValueError("Preview storage cannot be a link")
    if create:
        root.mkdir(exist_ok=True)
    return root


def allocate_preview(documents_dir):
    return tempfile.mkdtemp(prefix="preview-", dir=_root(documents_dir, create=True))


def _registered_pdf(directory, relative):
    parts = relative.split("/")
    if (len(parts) != 3 or not re.fullmatch(r"[0-9]{4}", parts[0])
            or not re.fullmatch(r"0[1-9]|1[0-2]", parts[1])
            or not parts[2].lower().endswith(".pdf")
            or any(c in parts[2] for c in ("\\", ":", "\x00"))):
        raise ValueError("Invalid preview PDF path")
    result = directory.joinpath(*parts)
    if not all(_plain(p) for p in (directory, directory / parts[0], result.parent, result)):
        raise ValueError("Preview path cannot be a link")
    return result


def complete_preview(documents_dir, pdf_path, issued):
    root = _root(documents_dir)
    relative = Path(pdf_path).absolute().relative_to(root.absolute())
    if len(relative.parts) != 4 or not re.fullmatch(r"preview-[a-z0-9_]+", relative.parts[0]):
        raise ValueError("Invalid preview render directory")
    directory = root / relative.parts[0]
    pdf_rel = "/".join(relative.parts[1:])
    if not _registered_pdf(directory, pdf_rel).is_file():
        raise ValueError("Preview PDF missing")
    # A render in progress has no completed marker and is never eligible.
    with (directory / MARKER).open("x", encoding="utf-8") as handle:
        json.dump({"pdf": pdf_rel, "expires": issued + PREVIEW_TOKEN_TTL_SECONDS}, handle)


def purge_expired_previews(documents_dir, *, now=None, is_referenced, limit=100):
    root = _root(documents_dir)
    if not root.is_dir():
        return 0
    current = int(time.time() if now is None else now)
    removed = 0
    for directory in root.iterdir():
        if removed >= limit:
            break
        if (not re.fullmatch(r"preview-[a-z0-9_]+", directory.name)
                or not _plain(directory) or not directory.is_dir()):
            continue
        marker = directory / MARKER
        try:
            if not _plain(marker) or not marker.is_file() or marker.stat().st_size > 4096:
                continue
            record = json.loads(marker.read_text(encoding="utf-8"))
            expiry = record["expires"]
            if type(expiry) is not int or current <= expiry + GRACE_SECONDS:
                continue
            pdf = _registered_pdf(directory, record["pdf"])
            rel_path = pdf.relative_to(Path(documents_dir)).as_posix()
            if is_referenced("static/documents/" + rel_path):
                continue
            # Only the registered PDF is eligible; never recursively delete unknown files.
            if pdf.exists() and not pdf.is_file():
                continue
            pdf.unlink(missing_ok=True)
            marker.unlink()
            for parent in (pdf.parent, pdf.parent.parent, directory):
                try:
                    parent.rmdir()
                except OSError:
                    break
            removed += 1
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Active Windows handles, invalid metadata and concurrent sweeps fail closed.
            continue
    return removed
