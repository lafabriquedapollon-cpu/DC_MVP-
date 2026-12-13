"""Exact two-parent synthetic convergence scope; no runtime activation."""
import os
import subprocess

BASE = "9d13f5ec7afc31af2f6a56ba2e178ff5c42fd6e7"
MAIN = "8138ab060596459e28e1397e5011427e0c4fdb6f"
J2 = "ed34a7ce121fc7032a3aaa3b17bdd70b14bf54f0"
J3 = "21994399ee605ccad29631e6d01aa115f28efd95"
J31 = {".github/workflows/lot06-b06-boundary.yml", "scripts/ci_lot07_j3_convergence.py"}
ADAPTED = [".github/workflows/lot07-j1-nvda.yml",".github/workflows/lot07-j2-d4-convergence.yml",".github/workflows/lot07-d1-d3-fue0.yml",".github/workflows/lot07-j5-cross-02.yml",".github/workflows/lot07-j5-cross-theme.yml",".github/workflows/lot07-j5-preview-render.yml",".github/workflows/lot06-b06-boundary.yml",".github/workflows/dc-mvp-desktop-integration.yml","scripts/ci_lot07_j3_convergence.py"]
def git(*args):
    return subprocess.check_output(["git", *args])
def tree(ref):
    result = {}
    for entry in git("ls-tree", "-r", "-z", ref).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            result[path.decode()] = meta
    return result
assert git("rev-parse", "HEAD").decode().strip() == os.environ["GITHUB_SHA"]
assert git("show", "-s", "--format=%P", J3).decode().split() == [MAIN, J2]
assert git("show", "-s", "--format=%P", "HEAD").decode().split() == [J3]
base, main, j2, original, actual = map(tree, (BASE, MAIN, J2, J3, "HEAD"))
def delta(left, right):
    return {p for p in left.keys() | right.keys() if left.get(p) != right.get(p)}
md, jd = delta(base, main), delta(base, j2)
assert len(md) == 51 and len(jd) == 98 and not md & jd, (len(md), len(jd), md & jd)
expected = main.copy()
for path in jd:
    if path in j2:
        expected[path] = j2[path]
    else:
        expected.pop(path, None)
assert delta(expected, original) == set(ADAPTED), delta(expected, original)
assert delta(original, actual) == J31, delta(original, actual)
assert delta(expected, actual) == set(ADAPTED), delta(expected, actual)
assert all(p in actual and actual[p].startswith(b"100644 blob ") for p in ADAPTED)
assert all(p.startswith(".github/workflows/") or p == "scripts/ci_lot07_j3_convergence.py" for p in ADAPTED)
print("J3_EXACT_CONVERGENCE_PASS", len(md), len(jd), "CI_ADAPTATIONS", len(ADAPTED), flush=True)
print("J31_CI_ONLY_DELTA_PASS", len(J31), flush=True)
