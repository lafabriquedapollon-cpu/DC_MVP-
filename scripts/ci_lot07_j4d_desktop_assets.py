"""LOT07-only extension of R02 staging for provenance-locked local UI fonts.
Keep the shared R02 asset admission and installer files untouched.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile

BRANCH = "qualification/lot07-j4d-r15-windows-20261214"

def require(ok, marker):
    if not ok:
        raise RuntimeError(marker)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()

def font_inventory(repo, source):
    original = repo / "frontend" / "public" / "fonts" / "provenance.json"
    payload = original.read_bytes()
    require((source / "fonts" / "provenance.json").read_bytes() == payload,
            "R15_FONT_PROVENANCE_COPY_MISMATCH")
    manifest = json.loads(payload)
    require(manifest["version"] == 1 and manifest["license"] == "OFL-1.1"
            and manifest["source"] == "https://github.com/google/fonts"
            and manifest["commit"] == "4662aa00aa3cbe69de11428b65ead922c2ab9683"
            and len(manifest["faces"]) == 13 and len(manifest["notices"]) == 6,
            "R15_FONT_PROVENANCE_REFUSED")
    faces = {f["file"]: f for f in manifest["faces"]}
    notices = {f["file"]: f for f in manifest["notices"]}
    require(len(faces) == 13 and len(notices) == 6
            and all(re.fullmatch(r"[a-z-]+\.ttf", n) for n in faces)
            and all(re.fullmatch(r"[a-z]+-OFL\.txt", n) for n in notices),
            "R15_FONT_INVENTORY_REFUSED")
    return faces, notices

def admitted_font(rel, data, faces, notices):
    path = PurePosixPath(rel)
    if len(path.parts) != 2:
        return None
    if path.parts[0] == "assets" and path.suffix == ".ttf":
        name = path.name
        matches = [n for n in faces if re.fullmatch(re.escape(n[:-4]) + r"-[A-Za-z0-9_-]{8}\.ttf", name)]
        if len(matches) == 1:
            f = faces[matches[0]]
            if len(data) == f["bytes"] and hashlib.sha256(data).hexdigest() == f["sha256"] and blob(data) == f["gitBlob"]:
                return matches[0]
    if path.parts[0] == "fonts" and path.name in notices:
        f = notices[path.name]
        if len(data) == f["bytes"] and blob(data) == f["gitBlob"] and b"SIL OPEN FONT LICENSE Version 1.1" in data:
            return path.name
    return None

def scope(repo):
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_REPOSITORY") == "lafabriquedapollon-cpu/DC_MVP-"
            and os.environ.get("GITHUB_REF") == "refs/heads/" + BRANCH
            and os.environ.get("GITHUB_REF_NAME") == BRANCH, "R15_ASSET_CI_SCOPE_REFUSED")
    require(subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                    text=True, timeout=20).strip() == os.environ["GITHUB_SHA"],
            "R15_ASSET_HEAD_MISMATCH")

def stage_assets(repo, lab):
    scope(repo)
    source = repo / "frontend" / "dist-rehearsal"
    faces, notices = font_inventory(repo, source)
    seen_fonts = set()
    manifest = json.loads((source / "build-manifest.json").read_text(encoding="utf-8"))
    head = os.environ["GITHUB_SHA"]
    require(re.fullmatch(r"[0-9a-f]{40}", head) and manifest["commit"] == head
            and manifest["mode"] == "rehearsal", "UNQUALIFIED_FRONTEND_BUILD")
    allowed = {".html", ".js", ".mjs", ".css", ".json", ".svg", ".png", ".ico",
               ".woff", ".woff2", ".wasm", ".webp", ".jpg", ".jpeg"}
    target = lab / "desktop-assets"
    target.mkdir()
    files = {}
    for file in sorted(source.rglob("*")):
        require(not file.is_symlink() and not (
            getattr(file.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            "UNSAFE_FRONTEND_ASSET")
        if file.is_dir():
            continue
        rel = file.relative_to(source)
        require(file.is_file() and not any(part.startswith(".") for part in rel.parts),
                "UNAPPROVED_FRONTEND_ASSET_TYPE")
        if file.suffix.lower() not in allowed:
            require(file.suffix in {".ttf", ".txt"}, "UNAPPROVED_FRONTEND_ASSET_TYPE " + file.suffix)
            data = file.read_bytes()
            identity = admitted_font(rel.as_posix(), data, faces, notices)
            require(identity is not None and identity not in seen_fonts, "R15_UNAPPROVED_FONT_ASSET")
            seen_fonts.add(identity)
            # Negative oracle: the admitted bytes cannot be renamed or tampered.
            require(admitted_font("unapproved/" + rel.name, data, faces, notices) is None
                    and admitted_font(rel.as_posix(), data + b"X", faces, notices) is None,
                    "R15_FONT_NEGATIVE_ORACLE_FAILED")
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, dest)
        require(sha(dest) == sha(file), "ASSET_COPY_MISMATCH")
        files[rel.as_posix()] = sha(dest)
    require({"index.html", "pwa-sw.js", "push-sw.js", "manifest.json", "build-manifest.json"} <= files.keys()
            and any(p.startswith("assets/") and p.endswith(".js") for p in files), "INCOMPLETE_FRONTEND_ASSETS")
    require(seen_fonts == set(faces) | set(notices), "R15_FONT_OUTPUT_INVENTORY_MISMATCH")
    print("J4D_R15_FONT_ASSET_ADMISSION_PASS faces=13 notices=6 negative=38", flush=True)
    identity = lab / "desktop-assets.json"
    identity.write_text(json.dumps({"sha": head, "files": files}, sort_keys=True), encoding="utf-8")
    print(f"R02_DESKTOP_STAGED_ASSETS_PASS files={len(files)} sha256={sha(identity)}", flush=True)
    return target, identity


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    scope(repo)
    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="dc-r15-assets-", dir=runner) as tmp:
        stage_assets(repo, Path(tmp))
    require(not Path(tmp).exists(), "R15_ASSET_PREFLIGHT_RESIDUE")
    print("J4D_R15_ASSET_PREFLIGHT_PASS", flush=True)
