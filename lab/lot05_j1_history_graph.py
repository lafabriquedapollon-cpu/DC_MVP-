"""Source-only FUE-0: no migration module imports, databases, or upgrade calls."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
M = json.loads((ROOT / "lab/lot05_j1_history_manifest.json").read_text(encoding="utf-8"))
BASE = "58a1bd72d7d750602cd70908c237c19a5ad72525"

def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()

def require(ok, label):
    if not ok:
        raise AssertionError(label)

def declarations(path):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    values = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for t in targets:
            if isinstance(t, ast.Name) and t.id in ("revision", "down_revision", "depends_on"):
                require(t.id not in values, "DUPLICATE_DECLARATION")
                values[t.id] = ast.literal_eval(node.value)
    def seq(x):
        if x is None:
            return []
        if isinstance(x, str):
            return [x]
        require(isinstance(x, (tuple, list)) and all(isinstance(y, str) for y in x), "INVALID_PARENT_TYPE")
        return list(x)
    require(isinstance(values["revision"], str), "INVALID_REVISION")
    return values["revision"], seq(values["down_revision"]), seq(values.get("depends_on"))

def graph(rows):
    g = {}
    for revision, parents, dependencies in rows:
        require(revision not in g, "DUPLICATE_REVISION")
        g[revision] = (parents, dependencies)
    require(all(p in g for ps, ds in g.values() for p in ps + ds), "MISSING_PARENT")
    done, active = set(), set()
    def visit(k):
        require(k not in active, "CYCLE")
        if k in done:
            return
        active.add(k)
        for p in g[k][0] + g[k][1]:
            visit(p)
        active.remove(k)
        done.add(k)
    for k in g:
        visit(k)
    parents = {p for ps, _ in g.values() for p in ps}
    return sorted(k for k, (ps, _) in g.items() if not ps), sorted(set(g) - parents)

def deny(rows, expected):
    try:
        graph(rows)
    except AssertionError as e:
        require(str(e) == expected, "WRONG_NEGATIVE_ERROR")
        print("J1_NEGATIVE_" + expected + "_PASS")
        return
    raise AssertionError("NEGATIVE_ACCEPTED")

def main():
    require(M["base_commit"] == BASE, "BASE")
    require(len(M["recovered"]) == 53 and len(M["preserved"]) == 4, "COUNTS")
    files = M["recovered"] + M["preserved"]
    paths = {x["path"] for x in files}
    require(len(paths) == 57, "PATHS")
    expected = {x["path"] for x in M["recovered"]} | {"lab/lot05_j1_history_manifest.json", "lab/lot05_j1_history_graph.py", ".github/workflows/lot05-j1-history-graph.yml"}
    require(set(git("diff", "--name-only", BASE, "HEAD").splitlines()) == expected, "UNEXPECTED_DELTA")
    require(set(git("diff", "--diff-filter=A", "--name-only", BASE, "HEAD").splitlines()) == expected, "NOT_ADDITIVE")
    require(paths == {p.relative_to(ROOT).as_posix() for p in (ROOT / "backend/alembic/versions").glob("*.py")}, "VERSION_INVENTORY")
    for e in files:
        b = (ROOT / e["path"]).read_bytes()
        blob = hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()
        require(blob == e["blob"], "BLOB_MISMATCH")
        if "sha256" in e:
            require(hashlib.sha256(b).hexdigest() == e["sha256"] and len(b) == e["bytes"], "ARCHIVE_MISMATCH")
        else:
            require(git("rev-parse", BASE + ":" + e["path"]) == e["blob"], "PRESERVED_MISMATCH")
    print("J1_SOURCE_53_AND_PRESERVED_4_HASH_PASS")
    rows = [declarations(ROOT / p) for p in sorted(paths)]
    roots, heads = graph(rows)
    require(roots == ["0ac66fa0bdb8"] and heads == ["cust05000016", "neo000000036"], "CONSOLIDATED_HEADS")
    require(len(rows) == 57, "COUNT")
    hist = [r for r in rows if r[0] not in {"neo000000034","neo000000035","neo000000036"}]
    require(len(hist) == 54 and graph(hist) == (["0ac66fa0bdb8"], ["cust05000016","neo000000033"]), "HISTORICAL_HEADS")
    require(dict((r,p) for r,p,_ in rows)["neo000000034"] == ["neo000000033"], "DOCUMENT_BRANCH")
    print("J1_HISTORICAL_54_AND_CONSOLIDATED_57_GRAPH_PASS")
    deny(rows + [rows[0]], "DUPLICATE_REVISION")
    deny(rows + [("synthetic_missing", ["absent"], [])], "MISSING_PARENT")
    deny(rows + [("synthetic_cycle_a", ["synthetic_cycle_b"], []), ("synthetic_cycle_b", ["synthetic_cycle_a"], [])], "CYCLE")
    candidate = ROOT / "backend/alembic_candidate_v1/versions/dc_baseline_v1_candidate.py"
    require(graph([declarations(candidate)]) == (["dc_baseline_v1_candidate"], ["dc_baseline_v1_candidate"]), "CANDIDATE_LINEAGE")
    require(not (ROOT / "backend/alembic/env.py").exists(), "UNEXPECTED_ACTIVE_ENV")
    guard = ROOT / "backend/core/schema_runtime.py"
    require(git("rev-parse", "HEAD:backend/core/schema_runtime.py") == git("rev-parse", BASE + ":backend/core/schema_runtime.py"), "RUNTIME_GUARD_CHANGED")
    constants = [n.value.value for n in ast.parse(guard.read_bytes()).body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "CURRENT_ALEMBIC_HEAD" for t in n.targets) and isinstance(n.value, ast.Constant)]
    require(constants == ["neo000000033"], "RUNTIME_HEAD_CHANGED")
    print("J1_INDEPENDENT_BASELINE_AND_RUNTIME_GATE_UNCHANGED_PASS")
    print("J1_GRAPH_SOURCE_ONLY_COMPLETE_NO_MIGRATION")

if __name__ == "__main__":
    main()
