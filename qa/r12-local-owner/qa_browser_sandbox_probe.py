"""CI-only check of sandbox evidence for the dedicated synthetic browser process."""
import os
from pathlib import Path
import sys
import time

def verify():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("DC_LAB_ROOT") is None:
        raise RuntimeError("CI_BROWSER_SCOPE_REQUIRED")
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    if lab.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True):
        raise RuntimeError("CI_BROWSER_LAB_REQUIRED")
    pid = int(sys.argv[1])
    if pid <= 1:
        raise RuntimeError("CI_BROWSER_PID_REQUIRED")
    profile = b"--user-data-dir=" + os.fsencode(lab / "chrome")
    root = Path("/proc") / str(pid)
    def proc_args(p):
        return (p / "cmdline").read_bytes().split(b"\0")
    def status(p):
        return dict(line.split(":", 1) for line in (p / "status").read_text().splitlines() if ":" in line)
    def children(p):
        return [Path("/proc") / value for value in (p / "task" / p.name / "children").read_text().split()]
    for _ in range(50):
        try:
            args = proc_args(root)
            if profile not in args or any(a in (b"--no-sandbox", b"--disable-setuid-sandbox", b"--disable-seccomp-filter-sandbox", b"--disable-namespace-sandbox") for a in args):
                raise RuntimeError("CI_BROWSER_SANDBOX_FLAG_REFUSED")
            if int(status(root)["Uid"].split()[0]) != os.getuid():
                raise RuntimeError("CI_BROWSER_USER_REFUSED")
            seen = set()
            queue = children(root)
            renderer = []
            while queue:
                child = queue.pop()
                if child.name in seen:
                    continue
                seen.add(child.name)
                if len(seen) > 128:
                    raise RuntimeError("CI_BROWSER_DESCENDANT_LIMIT")
                try:
                    st = status(child)
                    child_args = proc_args(child)
                    if b"--type=renderer" in child_args:
                        renderer.append(st["Seccomp"].strip() == "2" and st["NoNewPrivs"].strip() == "1")
                    queue.extend(children(child))
                except (FileNotFoundError, ProcessLookupError):
                    continue
            if renderer:
                if not all(renderer):
                    raise RuntimeError("CI_BROWSER_SANDBOX_NOT_PROVEN")
                print("CI_BROWSER_RENDERER_SANDBOX_PASS", flush=True)
                return
        except (FileNotFoundError, ProcessLookupError):
            pass
        time.sleep(.2)
    raise RuntimeError("CI_BROWSER_RENDERER_SANDBOX_UNAVAILABLE")

if __name__ == "__main__":
    verify()
