"""B6: deterministic interleavings with a separate native process, synthetic LAB."""
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import subprocess
import sys
from uuid import uuid4

import sqlalchemy as sa
from reportlab.pdfgen import canvas
from backend import database, models
from backend.core.media_paths import get_media_root
from backend.scripts import ci_v15_lot04_j4a_receipts as fixture
from backend.scripts import ci_v15_lot04_j4b5_fixture as d4
from backend.services import document_issue_receipts_v15 as ledger
from backend.services.document_issue_persistence_v15 import persist_lab_document
from backend.services.document_issue_recovery_v15 import inspect_receipt

ROOT = get_media_root()
LAB = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)

# Child receives only test-created paths under the disposable LAB.
MUTATOR = r"""
import os, sys
from pathlib import Path
mode, raw, auxraw, labraw = sys.argv[1:]
p, aux, lab = Path(raw), Path(auxraw), Path(labraw)
assert lab.is_dir() and p.is_relative_to(lab) and aux.is_relative_to(lab)
if mode == "symlink_parent":
    p.parent.mkdir(parents=True, exist_ok=True)
    aux.mkdir()
    p.symlink_to(aux, target_is_directory=True)
elif mode == "collision":
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"SYNTHETIC SENTINEL")
elif mode == "tamper":
    raw = p.read_bytes()
    p.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
elif mode == "replace":
    aux.write_bytes(p.read_bytes())
    os.replace(aux, p)
elif mode == "rename_parent":
    p.parent.rename(aux)
    p.parent.symlink_to(aux, target_is_directory=True)
elif mode == "hardlink":
    os.link(p, aux)
else:
    raise AssertionError(mode)
print("MUTATION_APPLIED")
"""

def mutate(mode, path, aux):
    assert path.is_relative_to(LAB) and aux.is_relative_to(LAB)
    proc = subprocess.run([sys.executable, "-c", MUTATOR, mode, str(path), str(aux), str(LAB)],
                          capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0 and proc.stdout.strip() == "MUTATION_APPLIED", proc.stderr


def case(label, kind):
    out = BytesIO()
    pdf = canvas.Canvas(out)
    pdf.drawString(40, 700, "SYNTHETIC B6 " + label)
    pdf.save()
    data = out.getvalue()
    with database.SessionLocal() as db:
        owner = fixture._make_user(db, "b6-" + label + "-owner@example.test")
        actor = fixture._make_user(db, "b6-" + label + "-actor@example.test", owner.id)
        patient = fixture._make_patient(db, owner.id, label)
        station = fixture._make_station(db, owner.id, label)
        proof, session = d4.confirmed(db, actor, patient, kind, data)
        return [actor.id, station.id, patient.id, proof, 1, str(uuid4()), "b6-" + label, session], data


def receipt(args):
    with database.SessionLocal() as db:
        t = ledger._table(db, ledger.TABLE_NAME)
        return db.execute(sa.select(t).where(t.c.intent_id == args[5])).mappings().one()


def paths(args, kind):
    rid = receipt(args)["id"]
    now = datetime.now()
    filename = "j4b-" + rid + ".pdf"
    primary = ROOT / "archives" / str(args[2]) / models.DocumentType[ledger.ARCHIVE_TYPES[kind]].value / str(now.year) / str(now.month) / filename
    legacy = ROOT / "documents" / str(now.year) / f"{now.month:02d}" / filename
    return primary, legacy


def effect(args, data, kind, checkpoint=lambda stage: None):
    return persist_lab_document(*args, data, kind=kind, _checkpoint=checkpoint)


def deny(label, stage, mode, target, kind="libre"):
    args, data = case(label, kind)
    applied = []
    aux = LAB / ("mutation-" + label)
    saved = []
    def checkpoint(current):
        if current == stage:
            primary, legacy = paths(args, kind)
            selected = primary if target == "primary" else legacy
            if mode == "symlink_parent":
                selected = primary.parent
            mutate(mode, selected, aux)
            saved.append(selected)
            applied.append(True)
    try:
        effect(args, data, kind, checkpoint)
    except (OSError, RuntimeError):
        assert applied == [True], "Failure before mutation"
    else:
        raise AssertionError("Mutation committed: " + label)
    row = receipt(args)
    assert row["status"] == "PROCESSING"
    with database.SessionLocal() as db:
        assert db.query(models.DocumentArchive).filter_by(patient_id=args[2]).count() == 0
    if mode == "symlink_parent":
        assert not list(aux.iterdir()), "Write escaped into substituted directory"
    if mode == "collision":
        assert saved[0].read_bytes() == b"SYNTHETIC SENTINEL"
    assert inspect_receipt(args[0], args[1], args[2], row["id"])["outcome"] == "HOLD_MANUAL_REVIEW"
    assert effect(args, data, kind)["outcome"] == "HOLD_MANUAL_REVIEW"
    assert receipt(args)["status"] == "PROCESSING"
    print("J4B6_" + label.upper() + "_PASS", flush=True)


def main():
    fixture._install_candidate_schema()
    d4.prepare_fonts()
    args, data = case("positive", "certificat")
    result = effect(args, data, "certificat")
    assert result["outcome"] == "VERIFIED_COMPLETED_SNAPSHOT"
    primary, legacy = paths(args, "certificat")
    assert primary.read_bytes() == legacy.read_bytes() == data
    print("J4B6_EXCLUSIVE_DUAL_WRITE_PASS", flush=True)
    deny("parent_symlink", "before_file_create", "symlink_parent", "primary")
    deny("primary_collision", "before_file_create", "collision", "primary")
    deny("legacy_collision", "before_file_create", "collision", "legacy", "certificat")
    deny("written_tamper", "file_written", "tamper", "primary")
    deny("synced_tamper", "file_synced", "tamper", "primary")
    deny("equal_bytes_replacement", "before_commit", "replace", "primary")
    deny("parent_rename", "before_commit", "rename_parent", "primary")
    deny("hardlink", "before_commit", "hardlink", "primary")
    deny("legacy_tamper", "before_commit", "tamper", "legacy", "certificat")
    mutate("tamper", legacy, LAB / "after-commit-unused")
    rid = result["receipt_id"]
    assert inspect_receipt(args[0], args[1], args[2], rid)["outcome"] == "HOLD_MANUAL_REVIEW"
    altered = sha256(legacy.read_bytes()).hexdigest()
    assert effect(args, data, "certificat")["outcome"] == "HOLD_MANUAL_REVIEW"
    assert sha256(legacy.read_bytes()).hexdigest() == altered
    assert receipt(args)["status"] == "COMPLETED"
    print("J4B6_POSTCOMMIT_LEGACY_HOLD_PASS", flush=True)
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    print("J4B6_SQLCIPHER_INTEGRITY_PASS", flush=True)


if __name__ == "__main__":
    main()
