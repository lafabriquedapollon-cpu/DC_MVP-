"""B06 rebuild: collect one pinned synthetic capture from the isolated ready slot.

Not a collector for real images, native authority, clinical receipt or anti-rollback
anchor. Review routes do not write patient/media DB; separate CI-only storage proof.
Reuses the product media envelope and parser.
"""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import stat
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

    def collect_ready(self):
        """Single synthetic slot. No arbitrary paths, no real capture or clinical ACK.

        Producer publishes the known fixture by atomic rename from .part to .ready.
        Keep the input untouched on every outcome; never overwrite an existing review.
        Only trusted CI orchestration invokes this method, not HTTP.
        """
        if not allowed():
            raise ValueError("B06_COLLECT_DISABLED")
        with self.lock:
            rootfd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                try:
                    fd = os.open("b06-synthetic.png.ready",
                                 os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=rootfd)
                except FileNotFoundError:
                    return "WAITING"
                try:
                    before = os.fstat(fd)
                    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                            or not 0 < before.st_size <= 8192):
                        raise ValueError("B06_COLLECT_FILE")
                    with os.fdopen(fd, "rb", closefd=False) as stream:
                        raw = stream.read(8193)
                    after = os.fstat(fd)
                    named = os.stat("b06-synthetic.png.ready", dir_fd=rootfd,
                                    follow_symlinks=False)
                    def identity(s):
                        return (s.st_dev, s.st_ino, s.st_mode, s.st_nlink,
                                s.st_size, s.st_mtime_ns, s.st_ctime_ns)
                    if (identity(before) != identity(after) or identity(after) != identity(named)
                            or len(raw) != before.st_size):
                        raise ValueError("B06_COLLECT_CHANGED")
                finally:
                    os.close(fd)
            finally:
                os.close(rootfd)
            if raw != fixture_png():
                raise ValueError("B06_COLLECT_NOT_SYNTHETIC")
            parsed = validate_clinical_import_payload(raw, claimed_mime_type="image/png",
                                                      original_filename="synthetic.png")
            if parsed.content != raw:
                raise ValueError("B06_COLLECT_FIXTURE")
            if self.path.exists() or self.path.is_symlink():
                row, stored = self._read()
                if stored != raw:
                    raise ValueError("B06_COLLECT_CONFLICT")
                return "DUPLICATE"
            self._save({"capture": secrets.token_hex(16), "sha256": hashlib.sha256(raw).hexdigest(),
                        "image": base64.b64encode(raw).decode("ascii"), "review": None})
            row, stored = self._read()
            if stored != raw or row["review"] is not None:
                raise ValueError("B06_COLLECT_READBACK")
            return "COLLECTED"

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


    def transfer_reviewed_synthetic(self, engine, *, context=None, capture=None, digest=None):
        """Isolated rehearsal only: actual C1/C2; no clinical ACK."""
        from sqlalchemy import text
        from sqlalchemy.orm import Session
        from backend import database, models
        from backend.models_media_core import ClinicalAsset
        from backend.services.g4_profile_rehearsal_scope import _verify_writer, _target
        from backend.services.clinical_asset_service import create_clinical_asset
        from backend.services.clinical_asset_storage import store_clinical_asset_bytes, read_clinical_asset_bytes

        if (not allowed() or _target(engine.url) != _target(database.engine.url)
                or engine.url.username != "dc_b06_synthetic_writer" or engine.url.query):
            raise ValueError("B06_TRANSFER_DISABLED")
        tenant, patient, staff = self.scope
        with self.lock:
            row, raw = self._read()
            review = row["review"]
            if (not isinstance(review, dict) or review.get("kind") != "SYNTHETIC_REVIEW_ONLY"
                    or (review.get("tenant"), review.get("patient"), review.get("staff")) != self.scope):
                raise ValueError("B06_TRANSFER_NOT_REVIEWED")
            if context is not None and ((review.get("station"), review.get("session")) != context
                    or (capture, digest) != (row["capture"], row["sha256"])):
                raise ValueError("B06_TRANSFER_CONTEXT")
            validated = validate_clinical_import_payload(raw, claimed_mime_type="image/png",
                                                        original_filename="synthetic.png")
            if validated.content != fixture_png():
                raise ValueError("B06_TRANSFER_FIXTURE")
            source = "B06_SYNTHETIC_REVIEW:" + row["capture"]
            action = "B06_SYNTHETIC_MEDIA_STORED"
            media_root = self.root / "rehearsal-media"
            def find(db):
                return db.query(ClinicalAsset).filter_by(employer_id=tenant, patient_id=patient,
                    asset_type="RADIOGRAPH", source_kind="IMPORT", source_ref=source,
                    created_by=staff, parent_asset_id=None).one_or_none()
            def verify(db, asset):
                if (asset is None or asset.sha256 != row["sha256"] or asset.byte_size != len(raw)
                        or asset.provenance_json != {"synthetic_only": True, "capture": row["capture"]}
                        or read_clinical_asset_bytes(db, employer_id=tenant, patient_id=patient,
                            asset_id=asset.id, media_root=media_root) != raw):
                    raise ValueError("B06_TRANSFER_READBACK")
                n = db.execute(text("SELECT count(*) FROM audit_logs WHERE action=:action "
                    "AND employer_id=:tenant AND user_id=:staff AND resource_type='ClinicalAsset' "
                    "AND resource_id=:asset"), dict(action=action,tenant=tenant,staff=staff,asset=str(asset.id))).scalar_one()
                if n != 1:
                    raise ValueError("B06_TRANSFER_AUDIT")
                return asset.id
            with Session(engine) as db:
                _verify_writer(db, engine)
                asset = find(db)
                if asset is None:
                    asset = create_clinical_asset(db, employer_id=tenant, patient_id=patient,
                        asset_type="RADIOGRAPH", source_kind="IMPORT", source_ref=source,
                        original_filename="synthetic.png", mime_type="image/png", created_by=staff,
                        provenance_json={"synthetic_only": True, "capture": row["capture"]})
                    store_clinical_asset_bytes(db, employer_id=tenant, patient_id=patient,
                        asset_id=asset.id, content=raw, media_root=media_root)
                    db.add(models.AuditLog(employer_id=tenant, user_id=staff, action=action,
                        resource_type="ClinicalAsset", resource_id=str(asset.id),
                        severity="INFO", details="Synthetic rehearsal only"))
                    db.flush()
                    verify(db, asset)
                    db.commit()
            with Session(engine) as db:
                _verify_writer(db, engine)
                asset_id = verify(db, find(db))
            return {"asset_id": asset_id, "capture": row["capture"], "sha256": row["sha256"],
                    "status": "SYNTHETIC_MEDIA_STORED", "clinical_enabled": False,
                    "server_confirmed": False}
