"""Synthetic CB02 parser microbenchmark. Not HTTP, UI or clinic latency."""
import dataclasses
import importlib.util
import json
import pathlib
import platform
import statistics
import subprocess
import sys
import time
import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "backend/services/bot/guided_nlu_cb02.py"
CORPUS = json.loads((ROOT / "lab/cb02_synthetic_corpus_20261207.json").read_text(encoding="utf-8"))
TODAY = datetime.date.fromisoformat(CORPUS["cabinet_today"])
SCOPE = CORPUS["principal_scope"]
CASES = CORPUS["cases"]

def load():
    spec = importlib.util.spec_from_file_location("cb02_bench_parser", SOURCE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

def check(module, case):
    result = module.parse_guided_french(case["message"], cabinet_today=TODAY, principal_scope=SCOPE)
    expected = case["expected"]
    if (result.executable is not False or result.status != expected["status"] or
        result.intent != expected["intent"] or
        {k:v["value"] for k,v in result.fields.items()} != expected["fields"]):
        raise RuntimeError("Benchmark oracle mismatch: " + case["id"])
    return result

def stats(samples):
    ordered = sorted(samples)
    return {"n":len(ordered), "p50_ms":round(statistics.median(ordered)/1e6,6),
            "p95_ms":round(ordered[(95*len(ordered)+99)//100-1]/1e6,6),
            "max_ms":round(ordered[-1]/1e6,6)}

def child(index):
    case = CASES[index]
    t = time.perf_counter_ns()
    m = load()
    imported = time.perf_counter_ns()
    check(m,case)
    done = time.perf_counter_ns()
    print(json.dumps({"import_ns":imported-t,"first_call_ns":done-imported,"import_plus_call_ns":done-t}))

def main():
    if len(sys.argv)==3 and sys.argv[1]=="--cold-child":
        child(int(sys.argv[2]))
        return
    if len(CASES)!=77:
        raise RuntimeError("Unexpected corpus length")
    m = load()
    for case in CASES:
        check(m,case)
    # Timed warm calls include oracle verification, not just parser execution.
    buckets = {}
    all_warm = []
    for _ in range(30):
        for case in CASES:
            t = time.perf_counter_ns()
            check(m,case)
            elapsed = time.perf_counter_ns()-t
            all_warm.append(elapsed)
            buckets.setdefault(case["expected"]["status"],[]).append(elapsed)
    cold = {"import_ns":[],"first_call_ns":[],"import_plus_call_ns":[],"process_wall_ns":[]}
    # One fresh interpreter per distinct phrase; no warm module reused.
    for i in range(len(CASES)):
        t = time.perf_counter_ns()
        raw = subprocess.check_output([sys.executable,"-I","-B",str(pathlib.Path(__file__).resolve()),"--cold-child",str(i)],timeout=15,text=True)
        elapsed = time.perf_counter_ns()-t
        result = json.loads(raw)
        for k,v in result.items():
            cold[k].append(v)
        cold["process_wall_ns"].append(elapsed)
    report={"schema":"CB02_J5_PARSER_BASELINE_V1","platform":platform.platform(),
            "machine":platform.machine(),"python":platform.python_version(),
            "warm_with_oracle":stats(all_warm),"warm_by_status":{k:stats(v) for k,v in buckets.items()},
            "cold":{k:stats(v) for k,v in cold.items()},
            "scope":"synthetic parser only; cold process wall includes interpreter startup and corpus load; no HTTP/UI/DB; no latency target certified"}
    print("CB02_J5_REPORT="+json.dumps(report,sort_keys=True))

if __name__=="__main__":
    main()
