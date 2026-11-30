import hashlib, io, json, os, pathlib, re, subprocess, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath
SHA = "857cff367130be780c5cecf2845b2178a6e6e74f"
LOT02_SHA = "6ee0f88088beebc307e685d88ae71e3070791aa7"
PRIOR_SHA = "2c93d6f1402ca6c9229cc7dd52d69edcf9db2c74"
CANDIDATE_SHA = "c230259eb117ed57100438845ba4d41b1b6d8474"
POSTMERGE_RUN = "46288500611"
POSTMERGE_HARNESS = "783ff0ac42a5795fa12f6bb8fdbbec17e4771ac6"
TREE = "d9d37d707e41b69fb80191dfe10ab4407904b027"
REPO = "lafabriquedapollon-cpu/DC_MVP-"
EVIDENCE = [["15295727407","df7ba1be7d538b3770a77012f8f45a815dc8521a7e14b22ed69fb61ffdc96372",81],["15295484388","a846604cf243c649fe68861768fb94c5d2fbf89d6e49ee8c09381e6bc05e4aa9",27],["15295832928","9cf85a3cbfdef5ed37c7b9da3e7574a4e729640b632aac32ce8a72ff3a55d559",21],["15296131823","0884a6c7e06d33a9ced8fec5f453a1bc00edd705b0e68b035b77b9f050ad9955",13],["15296285721","057a5bb506b57ac3c5e567fbe781b0be2cc30a5bb2b52be87ea78dea5290e7a5",21],["15296340444","e23a734e7a200dad01cbf03fc46b50c8e28f8f108d293f554ce7d6d30982a4da",3],["15295494501","af94c97fa3547a414c43f99f2c4930abe73a78423933e21d8fb1469ca45e1622",15],["15296380479","76a9a9d8f3afd0b7115d405e4fdf4bd5269e710ea7a1963722fd9ae7e55ca631",6],["15296097363","d9468f0825af15742863b8a0c79f69028ee1af49c7bf45960431a4d0f507295f",10],["15294969780","66a67176a1b60a10b47084e2eb4b09b3ecdb3a46d976f2784546e4a29fb5e2cd",34],["15296330702","68f68523ee7fbf79deb54824e3b60e1202329d7b3bae9fb2b7a4d0c93a645c2f",19],["15295708934","db759d6b92cbc08f713355af43bd4c65c93a50b95d2b941c3d9bdbbf8a615b17",27],["15295937967","e1151a41f30c8d9e6d9bfb2c801959b1ccf4eb88a513a51897975d90bd33bf83",19],["15296181962","94ec0e668259bb80e60af67889b70e4c0473f42eb49fe9bfe068827b0faf2db3",55],["15296196668","0d9cf86e1a3f8cf91857e3abdb8e74c96ebe987039289479879fb1f3c1fb6f6c",108],["15296172016","74eaef7d30155f4685ecff2efe4aeeb5541a494649312b5d4e992573d57f023d",22],["15296102187","0742b0ceb15f52268b4de86deaab4f7bde69bacc7e41f9dad509a4950a1545f4",72],["15295333417","564cc4cb18565f20358a1c0f8827e7adc2d1f434aa3a64fb583d53cc60034806",12],["15295268463","0b634967198a08c6fd9614e1cc651d2f126a49bddbf3342a81f715b95c7ab568",31],["15296077350","984e5fde06ec2b0335d4fe7396f005e46db36434bd05be5f6be646fc14f65d23",18],["15296261349","2d04c28a6562d595f26b572cc997ccec8ff495f6fac67b4a2c9782bcc26aab2f",25],["15295873143","267b0ead2ecd237eba167ffcba5402d8715b3c16eec6933912a695ce82fbf6e2",81],["15295597959","3533f228a87111f3bcb23cfeef6beae733da1f9b134279dd4d7f8517880e625e",134],["15295873760","848c950b2faf7b969ec2e865098edaee8f8d1ceece4bc045aecc621be11dcbb1",203],["15296147815","b10d6124dccdeb67b629c553d2761edfb5784f1021605b497f53182920b2819d",195],["15295794159","0e0431e436498dd5cf9fdd0d5d94d3e2cd8cdb9ae4a4242d1a5121ef6c6b3d27",203]]
source = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=False)
def git(*args, cwd=source, data=None):
    return subprocess.run(["git", *args], cwd=cwd, input=data, stdout=subprocess.PIPE, check=True).stdout
def digest(b): return hashlib.sha256(b).hexdigest()
def safe_path(name):
    p = PurePosixPath(name)
    assert name and not p.is_absolute() and "\\" not in name and all(x not in ("", ".", "..") for x in name.split("/")), "unsafe path"
    return p
def write(name, data):
    safe_path(name)
    p = out / name
    assert not p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
allowed_suffix = {".yml",".spec",".md",".py",".txt",".ps1",".html",".json",".js",".png",".svg",".mjs",".tsx",".ts",".css",".cjs",".sh",".mts"}
logos = {"frontend/public/icon-192.png","frontend/public/icon-512-maskable.png","frontend/public/icon-512.png","frontend/public/logo.png","frontend/src/assets/logo-compact.png","frontend/src/assets/logo.png"}
secret_patterns = [
    rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----[\r\n]+[A-Za-z0-9+/]{32}",
    rb"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}|AIza[0-9A-Za-z_-]{35}|sk-(?:proj-)?[A-Za-z0-9_-]{32,}|xox[baprs]-[A-Za-z0-9-]{20,})",
    rb"(?i)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?)://[^/\s:@]+:[^/\s@]{8,}@",
    rb"(?i)\"private_key\"\s*:\s*\"-----BEGIN [A-Z ]*PRIVATE KEY-----\\n[A-Za-z0-9+/]{32}",
]
findings = []
def scan(name, data):
    try: data.decode("utf-8")
    except UnicodeDecodeError: findings.append((name,"non-utf8")); return
    for i,p in enumerate(secret_patterns):
        if re.search(p,data): findings.append((name,"pattern-"+str(i)))
assert git("rev-parse","HEAD").decode().strip() == SHA
assert git("rev-parse","HEAD^{tree}").decode().strip() == TREE
records=[]
raw=git("ls-tree","-rz","--full-tree",SHA)
for entry in raw.split(b"\0"):
    if not entry: continue
    meta,name=entry.split(b"\t",1); mode,typ,oid=meta.decode().split(); name=name.decode("utf-8")
    p=safe_path(name)
    assert typ=="blob" and mode in ("100644","100755"), "unexpected tracked object"
    assert (p.suffix.lower() in allowed_suffix or name in {".github/lot03-fue-04.trigger",".github/lot03-full-regression.trigger"}) and not any(x.lower() in (".env",".git","node_modules","venv","__pycache__") or x.lower().startswith(".env.") for x in p.parts), "denied path "+name
    data=git("cat-file","blob",oid)
    assert hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()==oid
    if p.suffix.lower()==".png":
        assert name in logos and data.startswith(b"\x89PNG\r\n\x1a\n"), "unapproved binary"
    else: scan(name,data)
    records.append({"path":"source/"+name,"mode":mode,"git_blob":oid,"bytes":len(data),"sha256":digest(data)})
    write("source/"+name,data)
assert len(records)==1431 and sum(r["bytes"] for r in records)==13045317
assert not findings, "source scan blocked: "+json.dumps(findings)
print("SOURCE_SCAN_PASS",len(records))
proofs=[]; total=0; images=0
def api(path):
    return json.loads(subprocess.run(['gh','api',path],stdout=subprocess.PIPE,check=True).stdout)
run=api(f'repos/{REPO}/actions/runs/{POSTMERGE_RUN}')
assert run['head_sha']==POSTMERGE_HARNESS and run['status']=='completed' and run['conclusion']=='success'
arts=api(f'repos/{REPO}/actions/runs/{POSTMERGE_RUN}/artifacts')['artifacts']
assert len(arts)==1 and arts[0]['name']=='v15-lot02-photo-synthetic' and not arts[0]['expired']
post=arts[0]
assert post['digest'].startswith('sha256:') and len(post['digest'])==71
campaigns=[(aid,expected,count,PRIOR_SHA) for aid,expected,count in EVIDENCE]+[('15320134630','54ab39f79642077e5d7b4640e0788ea2391ff005b4d7b2b8b8f9e19ae32c7f3a',297,CANDIDATE_SHA),(str(post['id']),post['digest'][7:],297,LOT02_SHA)]
for aid,expected,count,proof_sha in campaigns:
    data=subprocess.run(["gh","api",f"repos/{REPO}/actions/artifacts/{aid}/zip"],stdout=subprocess.PIPE,check=True).stdout
    assert digest(data)==expected, "evidence digest mismatch "+aid
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        assert z.read("head.txt").decode().strip()==proof_sha
        if proof_sha!=PRIOR_SHA:
            assert z.read("source-head.txt").decode().strip()==PRIOR_SHA
        rows=0
        for n in z.namelist():
            if n.endswith("/"): continue
            safe_path(n)
            raw=z.read(n)
            if n=="head.txt" or (n=="source-head.txt" and proof_sha!=PRIOR_SHA): pass
            elif n.endswith(".json"):
                scan("evidence/"+aid+"/"+n,raw)
                items=json.loads(raw)
                assert isinstance(items,list)
                for item in items:
                    assert item.get("pass",item.get("passed")) is True
                    if "status" in item and "expected" in item:
                        allowed=item["expected"] if isinstance(item["expected"],list) else [item["expected"]]
                        assert item["status"] in allowed
                rows+=len(items)
            elif n.endswith(".png"):
                assert raw.startswith(b"\x89PNG\r\n\x1a\n")
                images+=1
            else: raise AssertionError("unexpected evidence member")
        assert rows==count
    assert not findings, "evidence scan blocked: "+json.dumps(findings)
    name="evidence/"+aid+".zip"
    write(name,data)
    proofs.append({"path":name,"artifact_id":aid,"sha256":expected,"bytes":len(data),"rows_pass":count,"source_sha":proof_sha})
    total+=count
assert total==2049 and images==111 and len(proofs)==28
LOT03_POST = [[46398598645,15367979057,"3f3de41466749ac75c8afd8d09c9ba762c213f2973a54cb398b53d2500648be3",41,0],[46398598603,15368463531,"a5fbef7c3835ac5763f3b6f718d88d831c1ee61e4daef67d55fb7be33d5c502c",65,32],[46398598742,15368907994,"99b55050f701a1cd1bdc32b14ad13d9705a45b6437f246c06811b248a08ed359",57,0],[46398598676,15369192061,"328df370ab8c60f57ce42e3dcac9ada7dbcc6f557452a5df239ac8685b6eda3b",44,0],[46398598667,15368642773,"cf0f2737acff56f34a23d0d882719e380c46ee0f9887a0ce23f7eeff918927dc",84,16],[46398598605,15368957156,"bea95bebbf77c877637d0ae3269e27d274febeb2b0f2bc38d9824bbfbfc36a8e",28,0],[46398598613,15367933464,"e67c13433a509f2b9ea4a7b7309b25f9741b30e757b444a6613f3fd1d99ac8c4",51,5],[46398598744,15368298128,"72dc5a740338db0718c7a472a77e22c31da10c7ce45a4cbb08cf1aa82c9d2917",29,0],[46398598760,15368013560,"cd1c41d8ee91ea990982d90c315f2c4a476c3599e660884880ba1f4c05d98bf6",33,14],[46398598615,15368187906,"109294c806dfa8fef8715094290fea4e57a7f3235c174c031924da5f2ca3d0ce",45,0]]
for run_id, aid, expected, count, png_count in LOT03_POST:
    run=api(f'repos/{REPO}/actions/runs/{run_id}')
    assert run['head_sha']=='3956d69f4e9fdf2fdc4778375ad4e2a63168b62c' and run['status']=='completed' and run['conclusion']=='success'
    arts=api(f'repos/{REPO}/actions/runs/{run_id}/artifacts')['artifacts']
    assert len(arts)==1 and arts[0]['id']==aid and arts[0]['digest']=='sha256:'+expected and not arts[0]['expired']
    data=subprocess.run(["gh","api",f"repos/{REPO}/actions/artifacts/{aid}/zip"],stdout=subprocess.PIPE,check=True).stdout
    assert digest(data)==expected
    rows=0; png=0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None and z.read("head.txt").decode().strip()==SHA
        assert len(z.namelist())==len(set(z.namelist()))
        for n in z.namelist():
            if n.endswith("/"): continue
            safe_path(n); raw=z.read(n)
            if n=="head.txt": continue
            if n=="source-head.txt":
                assert raw.decode().strip()=="a06ef90b039f14916796a359f6eb4bf3c21f9f79"
            elif n.endswith(".png"):
                assert raw.startswith(b"\x89PNG\r\n\x1a\n")
                png+=1
            elif n.endswith(".json"):
                scan("evidence/"+str(aid)+"/"+n,raw)
                items=json.loads(raw)
                if n=="lot03-creation-diagnostic.json":
                    assert isinstance(items,list) and items and all(x["status"]==201 and x["code"] is None for x in items)
                elif n=="lot03-periodic-sweep-results.json":
                    assert items["pass"] is True and items["realInterval"]==30 and items["auditCount"]==1 and items["lifespanPolicyCases"]==12
                else:
                    assert isinstance(items,list)
                    for item in items:
                        assert item.get("pass",item.get("passed")) is True
                        if "status" in item and "expected" in item:
                            allowed=item["expected"] if isinstance(item["expected"],list) else [item["expected"]]
                            assert item["status"] in allowed
                    rows+=len(items)
            else: raise AssertionError("unexpected evidence member")
        assert rows==count and png==png_count
    assert not findings
    name="evidence/"+str(aid)+".zip"
    write(name,data)
    proofs.append({"path":name,"artifact_id":str(aid),"sha256":expected,"bytes":len(data),"rows_pass":count,"source_sha":SHA})
    total+=count; images+=png
assert total==2526 and images==178 and len(proofs)==38
readme=b"""DIGITAL CROWN - source project backup, V1.5 LOT03 cumulative (LOT01 and LOT02 retained), 2026-11-30.
This is NOT a clinical backup, production release, or installed cabinet recovery.
The source snapshot is the exact merged main checkout. Evidence ZIPs are synthetic LAB results only; prior LOT01 proofs retain their original source SHA; LOT02 includes final candidate and exact post-merge proof; LOT03 includes exact post-merge proofs.
Restore offline: verify SHA256 of this outer ZIP against the independently recorded digest; extract into a fresh empty directory; verify every file in MANIFEST.json by SHA256 and byte length. Source Git mode and blob IDs are recorded. Rebuild a Git index using the recorded modes/blob IDs, verify the Git tree matches the manifest, and only then use the pinned dependency/lockfile and documented isolated LAB procedures. Never apply clinical migrations or activate real services as part of source recovery.
The backup preparation tests extraction, all byte hashes, and exact Git tree reconstruction in a fresh temporary Git repository; it does not certify installed/runtime recovery.
"""
write("RESTORE.txt",readme)
manifest={"format":1,"date":"2026-11-30","lot":"V1.5 LOT03 cumulative","repo":REPO,"main_sha":SHA,"git_tree":TREE,"source":records,"evidence":proofs,"restore":{"path":"RESTORE.txt","sha256":digest(readme),"bytes":len(readme)},"qualification":{"runs":30,"jobs":38,"pass_rows":total,"png":images,"scope":"synthetic LAB only; repeated rows included"},"privacy":"tracked source and previously verified synthetic evidence only; bounded signature scan, not exhaustive DLP"}
write("MANIFEST.json",(json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode())
with tempfile.TemporaryDirectory() as td:
    tmp=Path(td); testzip=tmp/"restore-test.zip"; restored=tmp/"restored"
    with zipfile.ZipFile(testzip,"w",zipfile.ZIP_DEFLATED) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file(): z.write(p,p.relative_to(out).as_posix())
    with zipfile.ZipFile(testzip) as z:
        assert z.testzip() is None
        z.extractall(restored)
    all_records=records+proofs+[manifest["restore"]]
    for r in all_records:
        data=(restored/r["path"]).read_bytes()
        assert len(data)==r["bytes"] and digest(data)==r["sha256"]
    assert (restored/"MANIFEST.json").read_bytes()==(out/"MANIFEST.json").read_bytes()
    git("init","-q",cwd=restored)
    index=[]
    for r in records:
        data=(restored/r["path"]).read_bytes()
        oid=git("hash-object","-w","--stdin",cwd=restored,data=data).decode().strip()
        assert oid==r["git_blob"]
        index.append((r["mode"]+" "+oid+"\t"+r["path"][7:]+"\0").encode())
    git("update-index","-z","--index-info",cwd=restored,data=b"".join(index))
    assert git("write-tree",cwd=restored).decode().strip()==TREE
print("BACKUP_RESTORE_TREE_PASS",TREE)
print("BACKUP_MANIFEST_SHA256",digest((out/"MANIFEST.json").read_bytes()))
print("BACKUP_SOURCE",len(records),"EVIDENCE",len(proofs),"ROWS",total,"PNG",images)
