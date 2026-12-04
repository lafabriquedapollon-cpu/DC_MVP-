"""Real HTTP and real CUPS-PDF isolated spool; synthetic archives only."""
import json,os,time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import fitz
from backend import database
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts import ci_v15_lot04_j5a_delivery as j5a
from backend.scripts import ci_v15_lot04_j5b_pocket as j5b
from backend.scripts.j4_http_lab_router import make_router as delivery,PREFIX
from backend.scripts.j5c2_virtual_print_lab import make_router,verify_queue,MARKER,QUEUE,SOCKET,command,JOB_PATTERN


def mark(name):
    print("J5C2_"+name+"_PASS",flush=True)


def output_files():
    roots=[Path.home()/"PDF",Path("/home/runner/PDF"),Path("/var/spool/cups-pdf/ANONYMOUS"),Path("/var/spool/cups-pdf/runner")]
    return {f.resolve() for root in roots if root.is_dir() for f in root.rglob("*.pdf") if f.is_file()}


def await_output(before):
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        added=output_files()-before
        if len(added)==1:
            output=next(iter(added))
            try:
                with fitz.open(output) as doc:
                    if doc.page_count==1 and doc[0].get_text().strip()==MARKER:
                        return output
            except (RuntimeError,OSError):
                pass
        elif len(added)>1: raise AssertionError("unexpected additional spool outputs")
        time.sleep(.5)
    raise AssertionError("no proven virtual printer PDF")


def main():
    assert JOB_PATTERN.fullmatch(b"request id is DC_VIRTUAL_PDF-42 (1 file(s))\n")
    assert not JOB_PATTERN.fullmatch(b"request id is OTHER-42 (1 file(s))\n")
    assert not JOB_PATTERN.fullmatch(b"request id is DC_VIRTUAL_PDF-42 (2 file(s))\n")
    assert not JOB_PATTERN.fullmatch(b"request id is DC_VIRTUAL_PDF-42 (0 file(s))\n")
    mark("STRICT_CUPS_ACK_CONTRACT")
    verify_queue()
    assert not any("virtual-print" in str(getattr(r,"path","")) for r in j4.app.routes)
    j4.fixture._install_candidate_schema();j4.d4.prepare_fonts()
    j4.app.include_router(delivery());j4.app.include_router(make_router())
    ids=j4.seed()
    auth=j4.headers(ids["tok"],ids["raw"])
    root=Path(os.environ["DC_LAB_ROOT"])
    results=[]
    mark("ISOLATED_VIRTUAL_QUEUE")
    with j4.server() as client:
        phone=j5b.bearer(j5b.pair(client,ids["actor"])["access_token"])
        for kind in ("libre","certificat","ordonnance","devis","honoraires"):
            body,content=j4.make_proof(client,ids,ids["patient"],kind)
            receipt=j4.check(client.post(j4.issue_url(ids["patient"],kind),
                headers=j4.headers(ids["tok"],ids["raw"],str(uuid4())),json=body),200)
            assert receipt["outcome"]=="VERIFIED_COMPLETED_SNAPSHOT"
            rid=receipt["receipt_id"]
            url=f"{PREFIX}/{ids['patient']}/{kind}/receipts/{rid}/virtual-print"
            proof=dict(confirm=True,revision=1,size=len(content),sha256=sha256(content).hexdigest())
            before=j5a.state();out_before=output_files()
            def request(headers=auth,payload=proof,status=202):
                response=client.post(url,headers=headers,json=payload)
                assert response.status_code==status,(response.status_code,status,response.json().get("detail") if response.status_code>=400 else "unexpected success")
                return response
            if kind=="libre":
                request(payload=dict(proof,confirm=False),status=422)
                request(payload=dict(proof,sha256="0"*64),status=409)
                request(payload=dict(proof,printer="other"),status=422)
                request(headers=j4.headers(ids["tok"],ids["locked"]),status=423)
                request(headers=j4.headers(ids["denied_tok"],ids["raw"]),status=403)
                request(headers=phone,status=401)
                assert client.get(url,headers=auth).status_code==405
                assert output_files()==out_before and not (root/"virtual-print-claims").exists()
                mark("NO_CONFIRMATION_OR_WRONG_SCOPE_DENIED")
                archive=next((j4.ROOT/"archives"/str(ids["patient"])).rglob("j4b-"+rid+".pdf"))
                original=archive.read_bytes()
                assert original==content
                archive.write_bytes(b"SYNTHETIC TAMPER")
                try:
                    request(status=409)
                    assert output_files()==out_before and not (root/"virtual-print-claims").exists()
                finally:
                    archive.write_bytes(original)
                assert j5a.state()==before
                mark("TAMPER_DENIED_BEFORE_SPOOL")
            response=request()
            assert response.json()==dict(outcome="VIRTUAL_SUBMITTED_UNVERIFIED",receipt_id=rid,sha256=proof["sha256"])
            assert response.headers["cache-control"]=="no-store, private"
            path=await_output(out_before)
            claim=root/"virtual-print-claims"/(rid+".attempted")
            assert claim.read_text().strip()==proof["sha256"]
            request(status=409)
            assert j5a.state()==before
            assert output_files()-out_before=={path}
            results.append(dict(kind=kind,input_sha256=proof["sha256"],spool_sha256=sha256(path.read_bytes()).hexdigest(),pages=1,text_exact=True))
            mark("EXACT_"+kind.upper()+"_VIRTUAL_OUTPUT")
        # A receipt from another document kind cannot be used.
        kind="libre"
        rid=receipt["receipt_id"] # honoraires receipt; wrong kind also refuses.
        assert client.post(f"{PREFIX}/{ids['patient']}/{kind}/receipts/{rid}/virtual-print",headers=auth,json=proof).status_code==404
        mark("CROSS_KIND_DENIED")
    assert len(list((root/"virtual-print-claims").glob("*.attempted")))==5
    assert len(results)==5
    with database.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    mark("ONE_ATTEMPT_PER_RECEIPT_NO_BUSINESS_MUTATION")
    evidence=Path(os.environ["DC_EVIDENCE"])
    evidence.mkdir(parents=True,exist_ok=True)
    (evidence/"virtual-print-proof.json").write_text(json.dumps({"scope":"synthetic isolated CUPS-PDF only","queue":QUEUE,
        "exact_submission_bytes":True,"output_pdf_content_verified":True,"physical_print":False,
        "clinical_permission":False,"results":results},indent=2)+"\n")


if __name__=="__main__":
    main()
