set -euo pipefail
umask 077
lab=$(mktemp -d "$RUNNER_TEMP/dc-rehearsal.XXXXXXXX")
ns="dc-rehearsal-$GITHUB_RUN_ID"
trap 'sudo ip netns del "$ns" 2>/dev/null || true; rm -rf -- "$lab" "$RUNNER_TEMP/dc-ui-tools"' EXIT
sudo ip netns add "$ns"
sudo ip netns exec "$ns" ip link set lo up
# Both veth endpoints are created INSIDE this namespace. Neither can
# reach the host or external network. Native link state is available.
sudo ip netns exec "$ns" ip link add dc-lab0 type veth peer name dc-lab1
sudo ip netns exec "$ns" ip addr add 192.0.2.1/32 dev dc-lab0
sudo ip netns exec "$ns" ip link set dc-lab0 up
sudo ip netns exec "$ns" ip link set dc-lab1 up
export DC_LAB_ROOT="$lab"
export DC_PYTHON="$(command -v python)"
export DC_CHECKOUT="$GITHUB_WORKSPACE"
export DC_EVIDENCE="$RUNNER_TEMP/dc-integration-evidence"
mkdir -p "$DC_EVIDENCE"
sudo ip netns exec "$ns" runuser -u "$USER" -- env -i PATH="$PATH" GITHUB_ACTIONS=true RUNNER_TEMP="$RUNNER_TEMP" DC_LAB_ROOT="$lab" DC_PYTHON="$DC_PYTHON" DC_CHECKOUT="$DC_CHECKOUT" DC_EVIDENCE="$DC_EVIDENCE" DC_BROWSER_TOOLS="$RUNNER_TEMP/dc-ui-tools" DC_CHROME="$(command -v google-chrome || command -v chromium)" DC_BUILT_REHEARSAL=true DC_TEST_SCOPE="ui-before" DC_UI_TARGET="https" DC_R5_MODE="${DC_R5_MODE:?required}" bash -s <<'LAB'
set -euo pipefail
umask 077
cd "$DC_CHECKOUT"
export HOME="$DC_LAB_ROOT/home"
export XDG_CONFIG_HOME="$HOME/config" XDG_RUNTIME_DIR="$HOME/runtime" XDG_DATA_HOME="$HOME/data"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_RUNTIME_DIR" "$XDG_DATA_HOME" "$DC_LAB_ROOT/rehearsal-media"
export ENVIRONMENT=e2e_install_rehearsal
export SUPERADMIN_EMAIL=ci-platform-admin@example.com
export ALLOWED_ORIGINS=https://digitalcrown.local:8005
export DC_SYNTH_PASSWORD="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
export VITE_API_URL=https://digitalcrown.local:8005 VITE_ENABLE_HTTPS=false
export DATABASE_URL="sqlite:///$DC_LAB_ROOT/fresh-rehearsal.db"
export MEDIA_ROOT="$DC_LAB_ROOT/rehearsal-media"
export SECRET_KEY="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_hex(32))')"
export CABINET_MASTER_KEY_HEX="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_hex(32))')"
export SQLCIPHER_KEY_HEX="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_hex(32))')"
export MOBILE_PAIRING_KEY_HEX="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_hex(32))')"
export DIGITALCROWN_ISOLATED_RUNTIME=true TELEMETRY_ENABLED=false
export GOOGLE_CLIENT_ID='' GOOGLE_CLIENT_SECRET='' SMTP_HOST='' PATIENT_COMPANION_RELAY_URL='' PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET=''
export DIGITALCROWN_ISOLATION_DB_FINGERPRINT="$("$DC_PYTHON" -c 'import os; from backend.core.runtime_safety import database_target_fingerprint; print(database_target_fingerprint(os.environ["DATABASE_URL"]))')"
test ! -e "$DC_LAB_ROOT/fresh-rehearsal.db"
test "$(ip -o link show | wc -l)" -eq 3
ip link show dc-lab0 >/dev/null
ip link show dc-lab1 >/dev/null
test -z "$(ip -4 route show default)"
test -z "$(ip -6 route show default)"
if ip -4 route get 1.1.1.1 >/dev/null 2>&1; then echo LAB_EXTERNAL_ROUTE_BLOCKED; exit 1; fi
echo LAB_ISOLATED_VETH_NO_EXTERNAL_ROUTE
printf '%s\n' "$(git rev-parse HEAD)" > "$DC_EVIDENCE/head.txt"
printf '%s\n' "$(git write-tree)" > "$DC_EVIDENCE/tested-tree.txt"
printf '%s\n' '9d13f5ec7afc31af2f6a56ba2e178ff5c42fd6e7' > "$DC_EVIDENCE/convergence-main.txt"
echo LAB_TLS_BACKEND_LOOPBACK_ONLY
"$DC_PYTHON" -m backend.scripts.ci_fresh_backend_rehearsal
"$DC_PYTHON" -m backend.scripts.ci_v15_lot01_stock_seed seed
# Prepare only fresh synthetic PREMIUM fixture, with unchanged GOLD tenant.
"$DC_PYTHON" - < frontend/scripts/ci-v15-lot02-premium-seed.py
export DIGITAL_CROWN_ARABIC_FONT="$DC_LAB_ROOT/ci-validation-font.ttf"
cp "$DC_CHECKOUT/backend/static/assets/fonts/dc-latin-v1/DejaVuSans.ttf" "$DIGITAL_CROWN_ARABIC_FONT"
"$DC_PYTHON" - <<'PY'
from alembic.migration import MigrationContext
from alembic.operations import Operations
from backend import database, models
from backend.scripts import cpv2_02c_receipt_schema as schema, ci_v15_lot04_j4a_receipts as fixture
for name in ("neo000000034_document_drafts_v15", "neo000000035_document_validation_v15"):
    fixture._apply_migration(name)
with database.engine.begin() as conn:
    with Operations.context(MigrationContext.configure(conn)):
        schema.upgrade()
with database.SessionLocal() as db:
    actor=db.query(models.User).filter_by(email='ci-other@example.com').one()
    assert actor.role==models.UserRole.DENTISTE
    actor.nom_complet='CI Synthetic Other'
    db.commit()
PY
# Deterministic regression of the receive/deadline contract in the LAB.
"$DC_PYTHON" - <<'PY'
import asyncio
from backend.routers.ai_feedback import _ghost_wait_for_disconnect

class Socket:
    def __init__(self, messages=(), flood=False):
        self.messages = asyncio.Queue()
        for message in messages:
            self.messages.put_nowait(message)
        self.flood = flood
    async def receive(self):
        if self.flood:
            await asyncio.sleep(0)
            return {"type": "websocket.receive", "text": "synthetic"}
        return await self.messages.get()

async def check():
    disconnected = Socket([{"type": "websocket.disconnect", "code": 1001}])
    assert await asyncio.wait_for(_ghost_wait_for_disconnect(disconnected), 1)
    mixed = Socket([{"type": "websocket.receive", "text": "synthetic"},
                    {"type": "websocket.disconnect", "code": 1000}])
    assert await asyncio.wait_for(_ghost_wait_for_disconnect(mixed), 1)
    assert not await asyncio.wait_for(_ghost_wait_for_disconnect(Socket(), .03), 1)
    assert not await asyncio.wait_for(_ghost_wait_for_disconnect(Socket(flood=True), .03), 1)
    pending = asyncio.create_task(_ghost_wait_for_disconnect(Socket()))
    await asyncio.sleep(0)
    pending.cancel()
    try:
        await pending
    except asyncio.CancelledError:
        pass
    else:
        raise AssertionError("Cancellation swallowed")
    print("GHOST_DISCONNECT_DEADLINE_CANCELLATION_PASS")
asyncio.run(check())
PY
# Diagnostic launcher exists only in this isolated LAB.
cat > "$DC_LAB_ROOT/uvicorn-diagnostic.py" <<'PY'
import asyncio
import faulthandler
import os
import signal
import re
import uvicorn

active_requests = {}

def safe_name(value):
    return re.sub(r"[^a-zA-Z0-9_.<>-]", "_", str(value))[:120]

def await_chain(task):
    coro = task.get_coro()
    seen = set()
    frames = []
    while coro is not None and id(coro) not in seen and len(frames) < 30:
        seen.add(id(coro))
        code = getattr(coro, "cr_code", None) or getattr(coro, "gi_code", None)
        frame = getattr(coro, "cr_frame", None) or getattr(coro, "gi_frame", None)
        if code is not None:
            frames.append("%s:%s:%s" % (safe_name(os.path.basename(code.co_filename)),
                          frame.f_lineno if frame else 0, safe_name(code.co_name)))
        coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None) or getattr(coro, "ag_await", None)
    return ">".join(frames) or "unknown"

def observe_app(app):
    async def observed(scope, receive, send):
        task = asyncio.current_task()
        state = {"scope": scope, "disconnect": False, "response_complete": False}
        active_requests[task] = state
        async def observed_receive():
            message = await receive()
            if message["type"] in {"http.disconnect", "websocket.disconnect"}:
                state["disconnect"] = True
            return message
        async def observed_send(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                state["response_complete"] = True
        try:
            await app(scope, observed_receive, observed_send)
        finally:
            active_requests.pop(task, None)
            if getattr(scope.get("endpoint"), "__name__", "") == "websocket_ghost_insights":
                print("R02_GHOST_HANDLER_EXIT disconnect=%d" % int(state["disconnect"]), flush=True)
    return observed

class DiagnosticServer(uvicorn.Server):
    async def shutdown(self, sockets=None):
        print("R02_UVICORN_SHUTDOWN_ENTER", flush=True)
        async def monitor():
            while True:
                print("R02_UVICORN_STATE connections=%d tasks=%d" %
                      (len(self.server_state.connections), len(self.server_state.tasks)), flush=True)
                for pending in list(self.server_state.tasks):
                    state = active_requests.get(pending, {})
                    scope = state.get("scope", {})
                    endpoint = scope.get("endpoint")
                    print("R02_PENDING endpoint=%s method=%s disconnect=%s response_complete=%s chain=%s" %
                          (safe_name(getattr(endpoint, "__name__", "unresolved")),
                           scope.get("method") if scope.get("method") in {"GET","POST","PUT","PATCH","DELETE","OPTIONS","HEAD"} else "other",
                           int(state.get("disconnect", False)), int(state.get("response_complete", False)),
                           await_chain(pending)), flush=True)
                # Include child coroutines: Starlette task groups can hide the actual handler.
                if self.server_state.tasks:
                    for child in sorted(asyncio.all_tasks(), key=lambda t: t.get_name()):
                        if child is not asyncio.current_task() and not child.done():
                            print("R02_ASYNC_CHAIN " + await_chain(child), flush=True)
                await asyncio.sleep(2)
        task = asyncio.create_task(monitor())
        try:
            await super().shutdown(sockets=sockets)
            print("R02_UVICORN_SHUTDOWN_RETURN", flush=True)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

if __name__ == "__main__":
    with open(os.path.join(os.environ["DC_LAB_ROOT"], "shutdown-stacks.log"), "a") as stacks:
        faulthandler.register(signal.SIGUSR1, file=stacks, all_threads=True)
        from backend.main import app
        from backend.routers.mobile_documents_v15 import make_router, PREFIX
        assert not any(str(getattr(r,"path","")).startswith(PREFIX) for r in app.routes)
        app.include_router(make_router())
        config = uvicorn.Config(app, host="127.0.0.1", port=8008)
        config.load()
        config.loaded_app = observe_app(config.loaded_app)
        DiagnosticServer(config).run()
PY
export PYTHONPATH="$DC_CHECKOUT"
backend_log="$DC_LAB_ROOT/uvicorn.log"
"$DC_PYTHON" "$DC_LAB_ROOT/uvicorn-diagnostic.py" > "$backend_log" 2>&1 &
pid=$!
stop_lab_process() {
  local label="$1" child="$2" attempt
  echo "R02_STOP_BEGIN_$label"
  kill -TERM "$child" 2>/dev/null || true
  for attempt in $(seq 1 20); do
    if ! kill -0 "$child" 2>/dev/null; then
      local child_rc=0
      wait "$child" 2>/dev/null || child_rc=$?
      echo "R02_STOP_DONE_$label rc=$child_rc"
      if [ "$label" = BACKEND ]; then
        [ "$child_rc" -eq 0 ] || return 1
        grep -Fx 'R02_UVICORN_SHUTDOWN_RETURN' "$backend_log" || return 1
      fi
      return 0
    fi
    sleep 1
  done
  echo "R02_STOP_TIMEOUT_$label"
  if [ "$label" = BACKEND ]; then
    grep -E '^(R02_UVICORN_(SHUTDOWN_(ENTER|RETURN)|STATE connections=[0-9]+ tasks=[0-9]+)|INFO: +(Shutting down|Waiting for application shutdown[.]|Application shutdown complete[.]|Waiting for connections to close[.] \(CTRL\+C to force quit\)|Waiting for background tasks to complete[.] \(CTRL\+C to force quit\)))$' "$backend_log" | tail -n 25 || true
    grep -E '^R02_(PENDING endpoint=[a-zA-Z0-9_.<>-]+ method=(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD|other) disconnect=[01] response_complete=[01] chain=[a-zA-Z0-9_.:<>-]+|ASYNC_CHAIN [a-zA-Z0-9_.:<>-]+)$' "$backend_log" | sort -u | head -n 60 || true
    kill -USR1 "$child" 2>/dev/null || true
    sleep 1
    if [ -f "$DC_LAB_ROOT/shutdown-stacks.log" ]; then
      sed -nE 's@^  File "([^"]*/)?([^/" ]+)", line ([0-9]+) in ([[:alnum:]_<>.-]+)$@R02_STACK \2:\3 \4@p' "$DC_LAB_ROOT/shutdown-stacks.log" | head -n 60 || true
    fi
  fi
  kill -KILL "$child" 2>/dev/null || true
  return 1
}
vite_pid=
chrome_pid=
cleanup_lab() {
  local rc=$?
  trap - EXIT
  set +e
  if [ -n "$pid" ]; then stop_lab_process BACKEND "$pid" || rc=1; fi
  if [ -n "$vite_pid" ]; then stop_lab_process VITE "$vite_pid" || rc=1; fi
  if [ -n "$chrome_pid" ]; then stop_lab_process CHROME "$chrome_pid" || rc=1; fi
  echo "R02_CLEANUP_EXIT=$rc"
  exit "$rc"
}
trap cleanup_lab EXIT
"$DC_PYTHON" - <<'PY'
import json, time, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def get(path):
    with opener.open('http://127.0.0.1:8008' + path, timeout=2) as r:
        assert r.status == 200
        return json.load(r)
for attempt in range(60):
    try:
        root = get('/health')
        assert root['status'] == 'ok' and root['db'] == 'ok'
        break
    except (OSError, AssertionError, ValueError, KeyError):
        time.sleep(1)
else:
    raise SystemExit('BACKEND_HEALTH_BLOCKED')
result = get('/api/health')
assert result['status'] == 'ok' and result['database'] == 'ok'
assert result['environment'] == 'e2e_install_rehearsal'
assert get('/api/health/db')['status'] == 'ok'
assert get('/api/health/storage')['status'] == 'ok'
print('BACKEND_HTTP_PASS: /health, /api/health, /api/health/db, /api/health/storage')
PY
# Fresh ephemeral certificate for the synthetic hostname only.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=digitalcrown.local -addext subjectAltName=DNS:digitalcrown.local -keyout "$DC_LAB_ROOT/tls.key" -out "$DC_LAB_ROOT/tls.crt" >/dev/null 2>&1
export DC_TLS_SPKI="$(openssl x509 -in "$DC_LAB_ROOT/tls.crt" -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256 -binary | openssl base64 -A)"
export VITE_CB02_NATIVE_A11Y_LAB=true VITE_CPV2_DOCUMENTS_LAB=true
export __VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS=digitalcrown.local
(cd frontend && exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173) > "$DC_LAB_ROOT/vite.log" 2>&1 &
vite_pid=$!
# Synthetic solid-color images for existing PREMIUM agenda regression.
"$DC_PYTHON" - <<'PY'
import os
from pathlib import Path
from PIL import Image
for name,rgb in [('blue',(20,20,240)),('green',(20,240,20))]:
    Image.new('RGB',(768,768),rgb).save(Path(os.environ["DC_LAB_ROOT"],name+".png"))
PY
# Focused real Pocket FUE: retain the proven TLS proxy, desktop login API,
# real ECDH pairing, foreground readiness and patient cockpit from LOT02.
"$DC_PYTHON" - <<'PY'
import os
from pathlib import Path
source=Path('frontend/scripts/ci-v15-lot02-photo.mjs').read_text()
def part(a,b):
    assert source.count(a)==1 and source.count(b)==1
    return source[source.index(a):source.index(b)]
prefix=part("// Real Chromium/WebAuthn PRF", "try {\n stage='api-baseline';")
boot=part(" stage='browser-start';", " desktop=await browser.newContext")
assert boot.count('headless:true')==1
native=os.environ['DC_R5_MODE']=='native'
assert os.environ['DC_R5_MODE'] in ('mobile','native')
if native:
    boot=boot.replace('headless:true','headless:false')
pocket=part(" stage='pocket-photo-ui-baseline';", "  const listAvatar=result.locator")
if native:
    old="viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1"
    assert pocket.count(old)==1
    pocket=pocket.replace(old,"viewport:null,hasTouch:true")
    assert pocket.count("await nav.tap({timeout:30000});")==1
    pocket=pocket.replace("await nav.tap({timeout:30000});","await nav.click({timeout:30000});").replace("Pocket patients navigation selected by real touch","Pocket patients navigation selected by real mouse")
cockpit=part("  stage='pocket-ui-cockpit';", "  const avatar=cockpit.locator")
# Reuse only the exact previously failing PREMIUM agenda UI segment.
agenda_api=part(" stage='agenda-multi-premium-api';", " await read('GOLD tenant cannot read PREMIUM neighbor'")
agenda_ui=part(" stage='agenda-multi-premium-ui';", "  // Keep the actual agenda mounted")
agenda=agenda_api+agenda_ui+"""
 }catch(e){if(multiPage)await shot(multiPage,'cpv2-convergence-agenda-failure').catch(()=>{});throw e}
 finally{await premiumContext.close();}
 mark('CPV2_CONVERGENCE_PREMIUM_AGENDA_PASS');
"""
module=Path('frontend/scripts/ci-cpv2-02c-document-ui.mjs').resolve().as_uri()
driver="import {qualifyPocketDocuments} from "+repr(module)+";\n"+prefix+"""
try {
 stage='document-fixtures';
 const C=await login('ci-other@example.com');
 const c=await create(C,'FixtureC');
 const advanced=await create(C,'Fixtureadvanced');
 execFileSync(process.env.DC_PYTHON,['-c',`
import sys
from backend import database,models
from backend.services.document_draft_store_v15 import save_draft
with database.SessionLocal() as db:
    actor=db.query(models.User).filter_by(email='ci-other@example.com').one()
    save_draft(db,actor,int(sys.argv[1]),'libre',0,{'data':{'editor_schema':'libre-v1','title':'SYNTHETIC ADVANCED','content':'SYNTHETIC ONLY','custom_patient':'','custom_date':'','doc_date':'2000-01-01','hide_patient_header':False,'page_size':'A5','alignment':'center'}})
`,String(advanced.id)],{stdio:'pipe',timeout:20000});
"""+boot+pocket+cockpit+"""
  stage='cpv2-r2-documents';
  await qualifyPocketDocuments({pocket,cockpit,check,shot,mark});
 }catch(e){
  if(pocket){
   const state=await pocket.evaluate(()=>({sheet:!!document.querySelector('[data-cpv2-document-sheet]'),cockpit:!!document.querySelector('[data-mobile-patient-cockpit]'),ready:document.querySelector('[data-dc-mobile-shell]')?.getAttribute('data-pocket-read-status'),alert:[...document.querySelectorAll('[role=alert]')].map(x=>x.textContent).filter(x=>['Action non confirmée. Aucun nouvel envoi automatique.','Émission réservée ou incertaine. Ne pas relancer ; contrôle manuel requis.'].includes(x))}));
   fs.writeFileSync(path.join(evidence,'cpv2-ui-diagnostic.json'),JSON.stringify({stage,state,responses:pocketResponses.slice(-30)},null,2));
   await shot(pocket,'cpv2-ui-failure');
  }
  throw e;
 }finally{await pocketContext.close();}
 const today=new Date();today.setHours(0,0,0,0);
 const dayOffset=(8-today.getDay())%7||7;
 const monday=new Date(today);monday.setDate(today.getDate()+dayOffset);
 const dateKey=[monday.getFullYear(),String(monday.getMonth()+1).padStart(2,'0'),String(monday.getDate()).padStart(2,'0')].join('-');
 const multiPath='/api/appointments/multi-practitioner';
 await upload('CPV2 convergence C blue fixture',C,c,fixture('blue'),200);
"""+agenda+"""
 assert(rows.every(x=>x.pass));
 assert(rows.filter(x=>x.label.startsWith('CPV2 R2 ')).length===48);
 assert(rows.filter(x=>x.label.startsWith('CPV2 R5 ')).length===(process.env.DC_R5_MODE==='native'?4:0));
} catch(e){check('stage '+stage,false,{errorType:e?.name||'Error'});throw e;}
finally{
 if(browser)await browser.close().catch(()=>{});
 await new Promise(resolve=>proxy.close(()=>resolve()));
 fs.writeFileSync(path.join(evidence,'cpv2-document-results.json'),JSON.stringify(rows,null,2));
}
"""
Path(os.environ['DC_LAB_ROOT'],'cpv2-02c-driver.mjs').write_text(driver)
PY
node --check "$DC_LAB_ROOT/cpv2-02c-driver.mjs"
if [ "$DC_R5_MODE" = native ]; then
timeout --kill-after=10s 360s xvfb-run -a -s "-screen 0 1440x1080x24" bash -c '
  set -euo pipefail
  openbox --sm-disable >"$DC_LAB_ROOT/r5-window-manager.log" 2>&1 &
  wm=$!
  trap '\''kill "$wm" 2>/dev/null || true; wait "$wm" 2>/dev/null || true'\'' EXIT
  for i in $(seq 1 50); do
    if xprop -root _NET_SUPPORTING_WM_CHECK | grep -q "window id #"; then break; fi
    sleep .1
  done
  xprop -root _NET_SUPPORTING_WM_CHECK | grep -q "window id #"
  node "$DC_LAB_ROOT/cpv2-02c-driver.mjs"
'
else
  timeout --kill-after=10s 360s node "$DC_LAB_ROOT/cpv2-02c-driver.mjs"
fi
"$DC_PYTHON" - <<'PY'
import sqlalchemy as sa
from backend import database,models
from backend.services import document_issue_receipts_v15 as ledger,document_issue_recovery_v15 as recovery
from hashlib import sha256
with database.SessionLocal() as db:
    patient=db.query(models.Patient).filter_by(nom="CI-SYNTHETIC",prenom="Fixturec").one()
    table=ledger._table(db,ledger.TABLE_NAME)
    rows=db.execute(sa.select(table)).mappings().all()
    assert len(rows)==5 and {r["document_kind"] for r in rows}==ledger.KINDS
    assert len({r["mobile_device_id"] for r in rows})==1
    assert db.query(models.DocumentArchive).count()==5
    for r in rows:
        assert r["patient_id"]==patient.id and r["employer_id"]==patient.employer_id
        assert r["workstation_id"] is None and r["status"]=="COMPLETED" and r["document_version"]==2
        content=recovery._completed_bytes(db,r)
        assert content and sha256(content).hexdigest()==r["document_sha256"]
    from backend.services.document_draft_store_v15 import read_draft
    advanced=db.query(models.Patient).filter_by(nom="CI-SYNTHETIC",prenom="Fixtureadvanced").one()
    actor=db.query(models.User).filter_by(email="ci-other@example.com").one()
    draft=read_draft(db,actor,advanced.id,"libre")
    assert draft["revision"]==1 and draft["payload"]=={"data":{"editor_schema":"libre-v1","title":"SYNTHETIC ADVANCED","content":"SYNTHETIC ONLY","custom_patient":"","custom_date":"","doc_date":"2000-01-01","hide_patient_header":False,"page_size":"A5","alignment":"center"}}
    assert db.query(models.DocumentArchive).filter_by(patient_id=advanced.id).count()==0
    print("CPV2_R2_ADVANCED_DRAFT_UNCHANGED_PASS")
    print("CPV2_R2_FIVE_EXACT_ARCHIVES_PASS")
with database.engine.connect() as conn:
    assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
    assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one()=="ok"
    assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
print("CPV2_R2_SQLCIPHER_INTEGRITY_PASS")
PY
git diff --exit-code

LAB
