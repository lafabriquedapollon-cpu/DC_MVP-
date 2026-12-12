"""B06 rebuild phase 1: one pinned, generated capture in an isolated rehearsal.

Not a collector for real images, native authority, clinical receipt or anti-rollback
anchor. No patient/media DB writes. Reuses the product media envelope and parser.
"""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import threading
import time

from PIL import Image
from backend.services.g4_profile_rehearsal_scope import _allowed as g4_allowed
from backend.services.clinical_asset_ingestion import validate_clinical_import_payload
from backend.services.clinical_asset_storage import _encrypt_payload, _decrypt_payload, _atomic_write


def allowed():
    return (os.name == "posix" and os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.getenv("DC_B06_REVIEW_REHEARSAL") == "1"
            and g4_allowed())


def fixture_png():
    out = io.BytesIO()
    image = Image.new("RGB", (96, 64), (20, 90, 150))
    for x in range(16, 80):
        for y in range(16, 48):
            image.putpixel((x, y), (220, 170, 60))
    image.save(out, format="PNG")
    return out.getvalue()


class ReviewQueue:
    def __init__(self, root, tenant, patient, staff):
        if not allowed():
            raise ValueError("B06_REVIEW_DISABLED")
        self.root = Path(root).resolve(strict=True)
        if (self.root.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
                or not self.root.name.startswith("dc-g4-profile-rehearsal-")):
            raise ValueError("B06_REVIEW_ROOT")
        self.scope = (int(tenant), int(patient), int(staff))
        if min(self.scope) <= 0:
            raise ValueError("B06_REVIEW_SCOPE")
        self.path = self.root / "b06-review.bin"
        self.aad_digest = hashlib.sha256(("DC/B06/SYNTHETIC/REVIEW/V1:" +
                                         ":".join(map(str, self.scope))).encode()).hexdigest()
        self.lock = threading.RLock()
        self.challenges = {}
        self.previewed = set()

    def _save(self, row):
        if not allowed() or self.path.is_symlink():
            raise ValueError("B06_REVIEW_DISABLED")
        data = json.dumps(row, sort_keys=True, separators=(",", ":")).encode()
        _atomic_write(self.path, _encrypt_payload(data, self.scope[0], self.aad_digest))
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def seed(self):
        # Only trusted CI setup calls this, never an HTTP endpoint.
        if self.path.exists() or self.path.is_symlink():
            raise ValueError("B06_REVIEW_ALREADY_INITIALIZED")
        raw = fixture_png()
        parsed = validate_clinical_import_payload(raw, claimed_mime_type="image/png",
                                                  original_filename="synthetic.png")
        if parsed.content != raw:
            raise ValueError("B06_REVIEW_FIXTURE")
        self._save({"capture": secrets.token_hex(16), "sha256": hashlib.sha256(raw).hexdigest(),
                    "image": base64.b64encode(raw).decode("ascii"), "review": None})

    def _read(self):
        if not allowed() or self.path.is_symlink() or not self.path.is_file():
            raise ValueError("B06_REVIEW_UNAVAILABLE")
        if self.path.stat().st_size > 32768:
            raise ValueError("B06_REVIEW_SIZE")
        row = json.loads(_decrypt_payload(self.path.read_bytes(), self.scope[0], self.aad_digest))
        raw = base64.b64decode(row["image"], validate=True)
        if raw != fixture_png() or hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("B06_REVIEW_INTEGRITY")
        if set(row) != {"capture", "sha256", "image", "review"}:
            raise ValueError("B06_REVIEW_SCHEMA")
        return row, raw

    @staticmethod
    def _projection(row):
        return {"capture": row["capture"], "sha256": row["sha256"],
                "status": "SYNTHETIC_REVIEWED" if row["review"] else "PENDING",
                "clinical_enabled": False, "server_confirmed": False}

    def inspect(self, context):
        with self.lock:
            row, raw = self._read()
            result = self._projection(row)
            now = time.monotonic()
            self.challenges = {k: v for k, v in self.challenges.items() if v[1] > now}
            self.previewed.intersection_update(self.challenges)
            if not row["review"]:
                if len(self.challenges) >= 16:
                    raise ValueError("B06_REVIEW_BUSY")
                token = secrets.token_hex(32)
                self.challenges[token] = (context, now + 120, row["capture"], row["sha256"])
                result.update(challenge=token, byte_size=len(raw))
            return result

    def _challenge(self, token, context, row):
        item = self.challenges.get(token)
        if (not item or item[0] != context or item[1] <= time.monotonic()
                or item[2:] != (row["capture"], row["sha256"]) or row["review"]):
            raise ValueError("B06_REVIEW_STALE")

    def preview(self, token, context):
        with self.lock:
            row, raw = self._read()
            self._challenge(token, context, row)
            self.previewed.add(token)
            return raw

    def review(self, token, context, capture, digest):
        with self.lock:
            row, _ = self._read()
            self._challenge(token, context, row)
            if token not in self.previewed or (capture, digest) != (row["capture"], row["sha256"]):
                raise ValueError("B06_REVIEW_MISMATCH")
            row["review"] = {"staff": self.scope[2], "patient": self.scope[1],
                             "tenant": self.scope[0], "station": context[0],
                             "session": context[1], "at": int(time.time()),
                             "kind": "SYNTHETIC_REVIEW_ONLY"}
            self._save(row)
            self.challenges.clear()
            self.previewed.clear()
            reread, _ = self._read()
            if reread != row:
                raise ValueError("B06_REVIEW_READBACK")
            return self._projection(reread)
