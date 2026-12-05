"""Disposable real backend + Vite + CUPS-PDF browser FUE-I. Synthetic credentials never exported."""
import json, os, subprocess, time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import httpx
from backend.core.key_material import mobile_pairing_key_hex
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.scripts import ci_v15_lot04_j4_http as j4
from backend.scripts import ci_v15_lot04_j5b_pocket as j5b
from backend.scripts import ci_v15_lot04_j5a_delivery as j5a
from backend.scripts.j4_http_lab_router import make_router as desktop
from backend.scripts.j5b_pocket_lab_router import make_router as pocket
from backend.scripts.j5c2_virtual_print_lab import make_router as virtual_print, verify_queue, MARKER
from backend.scripts.ci_v15_lot04_j5c2_virtual_print import output_files
import fitz


def main():
    j4.fixture._install_candidate_schema()
    j4.d4.prepare_fonts()
    j4.app.include_router(desktop())
    j4.app.include_router(pocket())
    verify_queue()
    assert not any('virtual-print' in str(getattr(route,'path','')) for route in j4.app.routes)
    j4.app.include_router(virtual_print())
    ids=j4.seed()
    with j4.server() as client:
        base=str(client.base_url).rstrip("/")
        paired=j5b.pair(client,ids["actor"])
        hashes={}
        receipts={}
        sizes={}
        for kind in ("libre","certificat","ordonnance","devis","honoraires"):
            body,content=j4.make_proof(client,ids,ids["patient"],kind)
            result=j4.check(client.post(j4.issue_url(ids["patient"],kind),
                headers=j4.headers(ids["tok"],ids["raw"],str(uuid4())),json=body),200)
            assert result["outcome"]=="VERIFIED_COMPLETED_SNAPSHOT"
            hashes[kind]=sha256(content).hexdigest()
            receipts[kind]=result["receipt_id"]
            sizes[kind]=len(content)
        root=Path(os.environ["DC_LAB_ROOT"])
        fixture=root/"j5c1-browser.json"
        fixture.write_text(json.dumps(dict(patient=ids["patient"],cookieName=WORKSTATION_COOKIE,
            station=ids["raw"],apiBase=base,desktopToken=ids["tok"],hashes=hashes,receipts=receipts,sizes=sizes,
            mobile=dict(publicId="0123456789abcdef",masterKey=mobile_pairing_key_hex(),
                access_token=paired["access_token"],refresh_token=paired["refresh_token"],
                device_id=paired["device_id"],api_base_url=base))))
        assert fixture.stat().st_mode & 0o077 == 0
        before=j5a.state()
        outputs_before=output_files()
        assert not (root/"virtual-print-claims").exists()
        env=dict(os.environ,VITE_API_URL=base,VITE_DOCUMENT_DELIVERY_LAB="true",VITE_DOCUMENT_VIRTUAL_PRINT_LAB="true",
                 VITE_TELEMETRY_ENABLED="false",VITE_ENABLE_HTTPS="false",
                 VITE_CB02_NATIVE_A11Y_LAB="true")
        with (root/"vite.log").open("w") as log:
            proc=subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173"],cwd="frontend",env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    if proc.poll() is not None: raise AssertionError("Vite stopped")
                    try:
                        if httpx.get("http://127.0.0.1:5173/scripts/j5c1-browser-fixture.html",timeout=1,trust_env=False).status_code==200: break
                    except httpx.RequestError: pass
                    time.sleep(.3)
                else: raise AssertionError("Vite not ready")
                subprocess.run(["node","frontend/scripts/ci-v15-lot04-j5c1-browser.mjs"],env=env,check=True,timeout=300)
                assert j5a.state()==before
                print("J5C1_BROWSER_NO_MUTATION_PASS",flush=True)
                assert output_files()==outputs_before and not (root/"virtual-print-claims").exists()
                subprocess.run(["node","frontend/scripts/ci-v15-lot04-j5c2-browser.mjs"],env=env,check=True,timeout=300)
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    outputs=output_files()-outputs_before
                    if len(outputs)==5:
                        try:
                            for p in outputs:
                                with fitz.open(p) as doc:
                                    assert doc.page_count==1 and doc[0].get_text().strip()==MARKER
                            break
                        except (OSError,RuntimeError,AssertionError): pass
                    assert len(outputs)<=5
                    time.sleep(.5)
                else: raise AssertionError("Five virtual outputs not proven")
                claims={p.stem:p.read_text().strip() for p in (root/"virtual-print-claims").glob("*.attempted")}
                assert claims=={receipts[k]:hashes[k] for k in hashes}
                assert j5a.state()==before
                proof=dict(engine=env["DC_BROWSER"],scope="real synthetic CUPS-PDF component FUE-I",five_outputs=True,one_attempt_per_receipt=True,no_business_mutation=True,outputs=[sha256(p.read_bytes()).hexdigest() for p in sorted(outputs)],physical_print=False)
                (Path(env["DC_EVIDENCE"])/"virtual-ui-proof.json").write_text(json.dumps(proof))
                print("J5C2B_FIVE_OUTPUTS_NO_MUTATION_PASS",flush=True)
            finally:
                proc.terminate()
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: proc.kill();proc.wait()
                fixture.unlink(missing_ok=True)


if __name__=="__main__":
    main()
