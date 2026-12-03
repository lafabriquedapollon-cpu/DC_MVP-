"""R12 LAB-only font provisioning and direct renderer/cache checks."""
from hashlib import sha256
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import argparse
import base64
import json
import os
import shutil
import subprocess

from backend.services.document_latin_fonts import (
    ASSETS, ASSET_SUBDIR, FAMILIES, NOTICE_SHA256, SOURCE_VERSION,
    LatinFontAssetError, latin_font_state, verified_assets,
)

FONT_DIR = Path(__file__).resolve().parents[1] / "static" / "assets" / "fonts"


def provision():
    d = distribution("matplotlib")
    assert d.version == SOURCE_VERSION
    entries = {name: digest for name, digest in ASSETS.values()}
    entries["LICENSE_DEJAVU"] = NOTICE_SHA256
    staged = {}
    for name, expected in entries.items():
        record = next(p for p in d.files if str(p) == "matplotlib/mpl-data/fonts/ttf/" + name)
        data = d.locate_file(record).read_bytes()
        assert sha256(data).hexdigest() == expected
        assert record.hash.mode == "sha256"
        assert base64.urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=") == record.hash.value
        staged[name] = data
    target = FONT_DIR / ASSET_SUBDIR
    if target.exists():
        verified_assets(FONT_DIR)
    else:
        target.mkdir(parents=True, exist_ok=False)
        for name, data in staged.items():
            with (target / name).open("xb") as f:
                f.write(data)
    assert len(verified_assets(FONT_DIR)) == 13
    print("PINNED_FONT_ASSETS_PASS 12 faces + notice")


def qualify():
    from backend.services.premium_document_headers import register_document_fonts, update_document_fonts
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Paragraph
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.enums import TA_JUSTIFY
    import fitz

    checks = []
    def check(label, condition):
        assert condition, label
        checks.append(label)
        print("PASS", label)

    def denied(label, call):
        try:
            call()
        except LatinFontAssetError:
            check(label, True)
        else:
            raise AssertionError(label)

    denied("unregistered cache denied without registering", lambda: latin_font_state(FONT_DIR))
    base = SimpleNamespace(font_path=str(FONT_DIR / "Amiri-Regular.ttf"))
    base._get_val = lambda cfg, key, default: cfg.get(key, default)
    register_document_fonts(base)
    state = latin_font_state(FONT_DIR)
    from backend.services.premium_document_headers import _arabic_font_candidates
    chosen = next(p for p in _arabic_font_candidates(FONT_DIR) if p.is_file())
    check("Arabic source and cache exact", sha256(pdfmetrics.getFont("ArabicFont").face._ttf_data).hexdigest() == sha256(chosen.read_bytes()).hexdigest())
    check("12 cached TTF hashes and notice exact", len(state) == 13 and
          all(state[alias]["sha256"] == digest for alias, (_, digest) in ASSETS.items()))
    for pref, family in (("inter", "sans"), ("serif", "serif"), ("playfair", "serif"), ("mono", "mono"), ("outfit", "sans")):
        update_document_fonts(base, {"font_fr": pref})
        check("preference "+pref, (base.premium_font, base.premium_bold) == FAMILIES[family][:2])
        check("header preference "+pref, (base.header_font, base.header_bold) == FAMILIES[family][:2])
    # Use a canonical, newly created fixture directory. Windows TEMP can
    # contain an 8.3 alias; do not loosen the product path-identity guard.
    temp_parent = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) if os.name == "nt" else None
    with TemporaryDirectory(prefix="dc-latin-fixture-", dir=temp_parent) as tmp:
        root = Path(tmp).resolve(strict=True)
        assert root.is_dir() and not root.is_symlink()
        if temp_parent is not None:
            assert root.parent == temp_parent
        clone = root / ASSET_SUBDIR
        shutil.copytree(FONT_DIR / ASSET_SUBDIR, clone)
        name = ASSETS["DCLatinSans"][0]
        face = clone / name
        raw = face.read_bytes()
        clone_before = latin_font_state(root)
        face.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
        denied("same size alteration denied", lambda: latin_font_state(root))
        face.write_bytes(raw)
        if os.name == "nt":
            # Set a distinct timestamp explicitly; NTFS timestamp precision
            # and cached last-write times must not make this test timing-based.
            os.utime(face, ns=(face.stat().st_atime_ns, face.stat().st_mtime_ns + 2_000_000_000))
        clone_after = latin_font_state(root)
        check("restored source matches original cache bytes", clone_after["DCLatinSans"]["sha256"] == state["DCLatinSans"]["sha256"])
        check("restored bytes have changed source identity", clone_after != clone_before)
        face.unlink()
        denied("missing face denied", lambda: latin_font_state(root))
        face.write_bytes(raw)
        notice = clone / "LICENSE_DEJAVU"
        notice.unlink()
        denied("missing license denied", lambda: latin_font_state(root))
        shutil.copyfile(FONT_DIR / ASSET_SUBDIR / "LICENSE_DEJAVU", notice)
        face.unlink()
        if os.name == "nt":
            # Native junction negative on an isolated clone, requiring no
            # symlink privilege. All links must be rejected, not followed.
            face.write_bytes(raw)
            displaced = root / "displaced-fonts"
            clone.rename(displaced)
            proc = subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J",
                                   str(clone), str(displaced)], capture_output=True, timeout=20)
            assert proc.returncode == 0, "Fixture junction creation failed"
            try:
                denied("junction font directory denied", lambda: latin_font_state(root))
            finally:
                os.rmdir(clone)
        else:
            face.symlink_to(FONT_DIR / ASSET_SUBDIR / name)
            denied("symlink face denied", lambda: latin_font_state(root))
        cached_face = pdfmetrics.getFont("DCLatinSans").face
        original = cached_face._ttf_data
        with patch.object(cached_face, "_ttf_data", b"synthetic mismatch"):
            denied("stale registered bytes denied", lambda: latin_font_state(FONT_DIR))
        check("cache preserved after read-only check", cached_face._ttf_data == original and latin_font_state(FONT_DIR) == state)
        expected = "Texte synth\u00e9tique, gras, italique, gras italique, arr\u00eat de travail."
        content = "Texte synth\u00e9tique, <b>gras</b>, <i>italique</i>, <b><i>gras italique</i></b>, arr\u00eat de travail."
        for family, aliases in FAMILIES.items():
            dest = root / (family + ".pdf")
            c = canvas.Canvas(str(dest), pagesize=A5)
            para = Paragraph(content, ParagraphStyle("p", fontName=aliases[0], fontSize=11, leading=18, alignment=TA_JUSTIFY))
            _, height = para.wrap(330, 300)
            para.drawOn(c, 45, 330-height)
            c.save()
            with fitz.open(dest) as doc:
                check(family+" exact Unicode content", " ".join(doc[0].get_text().split()) == expected)
                fonts = [x for x in doc[0].get_fonts() if x[1] == "ttf"]
                check(family+" four embedded style faces", len({x[3] for x in fonts}) == 4)
    print(json.dumps({"assertions": len(checks), "checks": checks, "status": "PASS"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab-provision", action="store_true")
    args = parser.parse_args()
    if args.lab_provision:
        provision()
    qualify()
