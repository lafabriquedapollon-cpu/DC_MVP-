"""Pre-import gate and closed environment for the non-clinical Windows LOT08 probe."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import sys

REPO = "lafabriquedapollon-cpu/DC_MVP-"
REF = "refs/heads/qa/lot08-d1-r4b4-reconciled-20261220"
SOURCE_HEAD = "22244fd66d83b1636982e6faa38e75accf324f21"
TREE = "ec8aaea776805293341befdcebd46524f6a47b2f"
ORIGIN = "http://127.0.0.1:8005"
SYSTEM = {"SYSTEMROOT","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","COMPUTERNAME"}
CONTEXT = {"GITHUB_ACTIONS","RUNNER_ENVIRONMENT","GITHUB_REPOSITORY","GITHUB_REF",
           "GITHUB_SHA","RUNNER_TEMP","DC_LOT08_LAB_ROOT","DC_LOT08_LAB_SESSION"}
PROFILE = {"HOME","USERPROFILE","APPDATA","LOCALAPPDATA","TEMP","TMP","MEDIA_ROOT",
           "YOLO_CONFIG_DIR","DIGITALCROWN_CONFIG_DIR","DIGITALCROWN_RUNTIME_DIR",
           "DIGITALCROWN_LOG_DIR","DIGITALCROWN_USER_DATA_DIR"}

class Refused(RuntimeError):
    pass

def need(ok, code):
    if not ok:
        raise Refused(code)

def ordinary(path, *, file=False):
    if path.is_symlink():
        return False
    try:
        info = path.lstat()
    except (FileNotFoundError, OSError):
        return False
    return not (getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) and (
        stat.S_ISREG(info.st_mode) if file else stat.S_ISDIR(info.st_mode))

@dataclass(frozen=True)
class Scope:
    session: Path
    profile: Path
    mode: str
    stage: str
    env: dict[str, str]

def inspect(environ, argv, executable, *, platform, frozen):
    """Read marker and existing paths only. No filesystem or environment mutation."""
    need(platform=="win32" and frozen, "LAB_WINDOWS_FROZEN_ONLY")
    need(environ.get("GITHUB_ACTIONS")=="true" and environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
         and environ.get("GITHUB_REPOSITORY")==REPO and environ.get("GITHUB_REF")==REF,
         "LAB_WRONG_CI_SCOPE")
    need(tuple(argv) in {("off","check"),("on","prepare"),("on","check"),("on","restart")},
         "LAB_STAGE_REFUSED")
    mode, stage = argv
    head, token = environ.get("GITHUB_SHA",""), environ.get("DC_LOT08_LAB_SESSION","")
    need(re.fullmatch(r"[0-9a-f]{40}",head) and re.fullmatch(r"[0-9a-f]{32}",token),
         "LAB_IDENTITY_INVALID")
    runner = Path(environ.get("RUNNER_TEMP",""))
    need(runner.is_absolute() and runner==runner.resolve() and ordinary(runner), "LAB_RUNNER_REFUSED")
    root = Path(environ.get("DC_LOT08_LAB_ROOT",""))
    need(root==runner/("dc-lot08-"+token) and root==root.resolve() and ordinary(root), "LAB_ROOT_REFUSED")
    # Require a PE from the exact directory shape created by the reused installer.
    exe = Path(executable)
    need(exe.is_absolute() and exe==exe.resolve() and exe.name=="dc-lot08-lab.exe"
         and exe.parent.name=="installed"
         and re.fullmatch(r"dc-installer-rehearsal-[A-Za-z0-9_-]+",exe.parent.parent.name)
         and exe.parent.parent.parent==runner
         and all(ordinary(p) for p in (exe.parent,exe.parent.parent)) and ordinary(exe,file=True),
         "LAB_INSTALLED_PATH_REQUIRED")
    marker = root/"lab.json"
    need(ordinary(marker,file=True) and marker.stat().st_size<512,"LAB_MARKER_INVALID")
    try:
        saved = json.loads(marker.read_text(encoding="ascii"))
    except (OSError, UnicodeError, ValueError):
        raise Refused("LAB_MARKER_INVALID") from None
    need(saved=={"session":token,"checked_sha":head,"candidate_sha":SOURCE_HEAD,"product_tree":TREE},
         "LAB_MARKER_MISMATCH")
    profile = root/mode
    need(ordinary(profile) and profile==profile.resolve(), "LAB_PROFILE_REFUSED")
    blank = profile/"blank.env"
    queue_marker = profile/".queue-synthetic-only"
    need(ordinary(blank,file=True) and blank.stat().st_size==0 and ordinary(queue_marker,file=True)
         and queue_marker.stat().st_size==0, "LAB_PROFILE_MARKER_INVALID")
    iam, queue = profile/"iam-synthetic.sqlite", profile/"queue-synthetic.sqlite"
    for path in (iam, queue):
        need(not os.path.lexists(path) or (ordinary(path,file=True) and path.stat().st_nlink==1),
             "LAB_DB_PATH_REFUSED")
    pristine = mode=="off" or stage=="prepare"
    need((not os.path.lexists(iam) and not os.path.lexists(queue)) if pristine else
         (ordinary(iam,file=True) and ordinary(queue,file=True)), "LAB_DB_STATE_REFUSED")
    system_root=Path(environ.get("SYSTEMROOT",""))
    need(system_root.is_absolute() and ordinary(system_root), "LAB_SYSTEMROOT_REFUSED")
    keep = {k:environ[k] for k in SYSTEM|CONTEXT if k in environ}
    keep.update({k:str(profile) for k in PROFILE})
    keep.update(PATH=os.pathsep.join(map(str,(system_root/"System32",system_root))),
                DIGITALCROWN_ENV_FILE=str(blank),ENVIRONMENT="test",
                DATABASE_URL=f"sqlite:///{iam.as_posix()}",DIGITALCROWN_ISOLATED_RUNTIME="true")
    if mode=="on" and stage!="prepare":
        keep.update(DC_LOT08_QUEUE_SYNTHETIC_DEV="true",DC_LOT08_QUEUE_SYNTHETIC_ROOT=str(profile),
                    DC_LOT08_QUEUE_SYNTHETIC_ORIGIN=ORIGIN)
    return Scope(root,profile,mode,stage,keep)

def current_scope():
    return inspect(os.environ,sys.argv[1:],sys.executable,platform=sys.platform,
                   frozen=getattr(sys,"frozen",False))
