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
sudo ip netns exec "$ns" runuser -u "$USER" -- env -i PATH="$PATH" GITHUB_ACTIONS=true RUNNER_TEMP="$RUNNER_TEMP" DC_LAB_ROOT="$lab" DC_PYTHON="$DC_PYTHON" DC_CHECKOUT="$DC_CHECKOUT" DC_EVIDENCE="$DC_EVIDENCE" DC_BROWSER_TOOLS="$RUNNER_TEMP/dc-ui-tools" DC_CHROME="$(command -v google-chrome || command -v chromium)" DC_BUILT_REHEARSAL=true DC_TEST_SCOPE="${{ matrix.scope }}" DC_UI_TARGET="${{ matrix.target }}" bash -s <<'LAB'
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
    actor.nom_complet='CI Synthetic Pocket Practitioner'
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
# Only artificial solid-color images, never clinical files.
"$DC_PYTHON" - <<'PY'
import os
from pathlib import Path
from PIL import Image
for name, rgb in [('red',(240,20,20)),('green',(20,240,20)),('blue',(20,20,240))]:
    Image.new('RGB',(768,768),rgb).save(Path(os.environ['DC_LAB_ROOT'],name+'.png'))
root=Path(os.environ['DC_LAB_ROOT'])
img=Image.new('RGB',(96,48),(240,20,20))
img.paste((20,20,240),(48,0,96,48))
exif=Image.Exif()
exif[274]=6
exif[270]='CI-SYNTHETIC metadata'
img.save(root/'oriented.jpg',format='JPEG',exif=exif,quality=95)
Image.new('RGBA',(64,64),(20,240,20,0)).save(root/'transparent.webp',format='WEBP',lossless=True)
Image.new('RGB',(32,32),(20,20,240)).save(root/'unsupported.gif',format='GIF')
Image.new('1',(8000,6400)).save(root/'oversize-pixels.png',format='PNG')

PY
printf '%s\n' '89249d04f65257c5b9ff14698c3cf2fc0840aade' > "$DC_EVIDENCE/source-head.txt"
git merge-base --is-ancestor '89249d04f65257c5b9ff14698c3cf2fc0840aade' HEAD
test "$(git diff --name-only 89249d04f65257c5b9ff14698c3cf2fc0840aade HEAD | sort)" = "$(printf '%s\n' '.github/workflows/cpv2-02c-product-gap.yml' '.github/workflows/cpv2-02c-r1a.yml' '.github/workflows/cpv2-02c-r1b.yml' '.github/workflows/cpv2-02c-r2.yml' '.github/scripts/cpv2-02c-r2-fue.sh' 'backend/routers/mobile_documents_v15.py' 'backend/scripts/ci_cpv2_02c_mobile_documents.py' 'backend/scripts/ci_cpv2_02c_mobile_issue.py' 'backend/scripts/cpv2_02c_receipt_schema.py' 'backend/services/document_issue_persistence_v15.py' 'backend/services/document_issue_receipts_v15.py' 'frontend/scripts/ci-cpv2-02c-document-ui.mjs' 'frontend/src/features/mobile/Dashboard/views/MobilePatientsView.tsx' 'frontend/src/features/mobile/Dashboard/views/PocketDocumentV15.tsx' | sort)"
# Arrange an occupied public waiting board independently of the runner weekday.
cat > "$DC_LAB_ROOT/wall-fixture.py" <<'PY'
import os
from datetime import datetime
from backend import database, models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal'
assert os.environ['DC_TEST_SCOPE']=='ui-before'
with database.SessionLocal() as db:
    p=db.query(models.Patient).filter_by(nom='CI-SYNTHETIC',prenom='Fixtureb').one()
    appt=db.query(models.Appointment).filter_by(patient_id=p.id,employer_id=p.employer_id,motif='CI-SYNTHETIC').one()
    assert p.photo_url==f'/api/patients/{p.id}/photo'
    appt.datetime_start=datetime.now().replace(hour=10,minute=0,second=0,microsecond=0)
    appt.status=models.AppointmentStatus.EN_SALLE_ATTENTE
    appt.ticket_number=731
    db.commit()
print('LOT02_WALL_FIXTURE_READY')
PY
# Existing real paired-browser driver + the candidate document journey.
"$DC_PYTHON" - <<'PY'
import os
from pathlib import Path
source=Path('frontend/scripts/ci-v15-lot02-photo.mjs').read_text()
anchor="  mark('Pocket real authorized cockpit visible');"
assert source.count(anchor)==1
source=source.replace(anchor,anchor+"\n  stage='cpv2-r2-documents'; await qualifyPocketDocuments({pocket,cockpit,check,shot,mark});")
module=Path('frontend/scripts/ci-cpv2-02c-document-ui.mjs').resolve().as_uri()
source="import {qualifyPocketDocuments} from "+repr(module)+";\n"+source
Path(os.environ['DC_LAB_ROOT'],'cpv2-02c-driver.mjs').write_text(source)
PY
node --check "$DC_LAB_ROOT/cpv2-02c-driver.mjs"
set +e
timeout --kill-after=10s 600s node "$DC_LAB_ROOT/cpv2-02c-driver.mjs"
test_rc=$?
set -e
"$DC_PYTHON" - <<'PY'
import os, json, hashlib
from pathlib import Path
from backend import database, models
from backend.models_media_core import ClinicalAsset
from backend.services.clinical_asset_storage import read_clinical_asset_bytes
root=Path(os.environ['MEDIA_ROOT']).resolve()
rows=[]
with database.SessionLocal() as db:
    patients=db.query(models.Patient).filter(models.Patient.nom=='CI-SYNTHETIC').all()
    assets=db.query(ClinicalAsset).filter(ClinicalAsset.source_ref=='PATIENT_PROFILE_PHOTO').all()
    rows.append(dict(label='three independently persisted patients',pass_=len(patients)==3))
    rows.append(dict(label='SQLCipher driver active',pass_=database.engine.dialect.driver=='pysqlcipher'))
    rows.append(dict(label='profile media assets exist',pass_=len(assets)>=4))
    for asset in assets:
        p=(root/asset.storage_key).resolve()
        content=read_clinical_asset_bytes(db,employer_id=asset.employer_id,patient_id=asset.patient_id,asset_id=asset.id)
        raw=p.read_bytes()
        ok=(p.is_relative_to(root) and asset.storage_format=='AESGCM_V1' and raw!=content and not raw.startswith(b'\xff\xd8') and hashlib.sha256(content).hexdigest()==asset.sha256)
        rows.append(dict(label='encrypted local asset integrity',pass_=ok))
    by={p.prenom:p for p in patients}
    rows.append(dict(label='exact fixture names',pass_=set(by)=={'Fixturea','Fixtureb','Fixturec'}))
    rows.append(dict(label='A removed in independent DB',pass_='Fixturea' in by and by['Fixturea'].photo_url is None))
    for name in ['Fixtureb','Fixturec']:
        p=by.get(name)
        rows.append(dict(label=name+' canonical binding in independent DB',pass_=p is not None and p.photo_url==f'/api/patients/{p.id}/photo'))
    rows.append(dict(label='A removed, B/C bindings preserved in independent DB',pass_=set(by)=={'Fixturea','Fixtureb','Fixturec'} and by['Fixturea'].photo_url is None and all(by[x].photo_url==f'/api/patients/{by[x].id}/photo' for x in ['Fixtureb','Fixturec'])))
output=[{'label':r['label'],'pass':r['pass_']} for r in rows]
Path(os.environ['DC_EVIDENCE'],'lot02-db-results.json').write_text(json.dumps(output))
for row in output: print('LOT02_DB_CASE '+json.dumps(row))
assert all(r['pass'] for r in output)
PY
test "$test_rc" -eq 0
"$DC_PYTHON" frontend/scripts/ci-v15-lot02-rollback-check.py
# J4: compare authenticated delivered bytes on both sides of a real backend restart.
cp frontend/scripts/ci-v15-lot02-restart-check.py "$DC_LAB_ROOT/photo-restart-check.py"
"$DC_PYTHON" "$DC_LAB_ROOT/photo-restart-check.py" before
stop_lab_process BACKEND "$pid"
pid=
"$DC_PYTHON" "$DC_LAB_ROOT/uvicorn-diagnostic.py" > "$backend_log" 2>&1 &
pid=$!
"$DC_PYTHON" - <<'PY'
import json,time,urllib.request
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(60):
    try:
        with opener.open('http://127.0.0.1:8008/health',timeout=2) as r:
            body=json.load(r)
            assert r.status==200 and body['status']=='ok' and body['db']=='ok'
        break
    except (OSError,AssertionError,ValueError,KeyError):
        time.sleep(1)
else:
    raise SystemExit('RESTART_HEALTH_BLOCKED')
print('LOT02_BACKEND_RESTART_HEALTH_PASS')
PY
"$DC_PYTHON" "$DC_LAB_ROOT/photo-restart-check.py" after
rm -f -- "$DC_LAB_ROOT/photo-restart-sessions.json"
LAB
