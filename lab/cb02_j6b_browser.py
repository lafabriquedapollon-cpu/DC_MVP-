"""J6B browser driver. Ephemeral fixture credentials never enter artifacts."""
import json
import os
from pathlib import Path
import subprocess
from sqlalchemy import event
from backend import database
from backend.config import settings
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from lab.cb02_j6a_http import seed, snapshot, server

def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true"
    assert settings.ENVIRONMENT=="e2e_install_rehearsal"
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    assert Path(os.environ["DATABASE_URL"].removeprefix("sqlite:///")).resolve()==root/"fresh-rehearsal.db"
    assert database.engine.url.drivername=="sqlite+pysqlcipher"
    ids=seed()
    before=snapshot()
    dml=[]
    def observe(conn,cursor,statement,parameters,context,executemany):
        verb=statement.lstrip().split(None,1)[0].upper() if statement.strip() else ""
        if verb in {"INSERT","UPDATE","DELETE","REPLACE","CREATE","DROP","ALTER"}:
            dml.append(verb)
    event.listen(database.engine,"before_cursor_execute",observe)
    settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=True
    settings.CROWN_BOT_GUIDED_NLU_ENABLED=True
    assert not settings.CROWN_BOT_CB03_PREPARATION_ENABLED
    assert not settings.CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED
    assert not settings.CROWN_BOT_CB03_CONFIRMATION_ENABLED
    procs=[]
    code=1
    try:
        with server() as client:
            env=dict(os.environ,CB02_API=str(client.base_url).rstrip("/"),
              CB02_FIXTURE=json.dumps({k:ids[k] for k in ("tok","raw","accent","plain")}|{"cookie":WORKSTATION_COOKIE}))
            for port,parent,child in [(5173,"true","false"),(5174,"true","true"),(5175,"false","true")]:
                vite_env=dict(os.environ,VITE_API_URL=env["CB02_API"],VITE_CB02_NATIVE_A11Y_LAB="true",
                    VITE_ENABLE_HTTPS="false",VITE_CROWN_BOT_WORKFLOW_PREVIEW_ENABLED=parent,
                    VITE_CROWN_BOT_GUIDED_NLU_ENABLED=child,VITE_CROWN_BOT_CB03_G3_ENABLED="false",
                    VITE_CROWN_BOT_CB03_CHAT_ENABLED="false")
                procs.append(subprocess.Popen(["node","node_modules/vite/bin/vite.js","--host","127.0.0.1","--port",str(port),"--strictPort"],cwd="frontend",env=vite_env))
            code=subprocess.run(["node","frontend/scripts/cb02-j6b-browser.mjs"],env=env,timeout=240).returncode
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=False
        settings.CROWN_BOT_GUIDED_NLU_ENABLED=False
        unchanged=snapshot()==before
        event.remove(database.engine,"before_cursor_execute",observe)
        print("CB02_J6B_DB="+json.dumps({"dml":len(dml),"all_tables_unchanged":unchanged}),flush=True)
        if dml or not unchanged:raise RuntimeError("unexpected database mutation")
    if code:raise SystemExit(code)

if __name__=="__main__":main()
