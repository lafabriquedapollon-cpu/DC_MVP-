#!/usr/bin/env bash
set -euo pipefail
umask 077
case "${DC_TEST_SCOPE:-}" in
  cycle-preview|cycle-ui-b03diag|cycle-ui-b02b2|cycle-ui-b02b1|cycle-ui-b02a|cycle-ui-b01|cycle-ui-after|cycle-ui-before|archive-boundary|stock-session) ;;
  *) echo INVALID_LAB_SCOPE >&2; exit 2 ;;
esac
test "${GITHUB_ACTIONS:-}" = true
lab=$(mktemp -d "$RUNNER_TEMP/dc-rehearsal.XXXXXXXX")
ns="dc-rehearsal-$GITHUB_RUN_ID"
trap 'sudo ip netns del "$ns" 2>/dev/null || true; rm -rf -- "$lab" "$RUNNER_TEMP/dc-ui-tools"' EXIT
sudo ip netns add "$ns"
sudo ip netns exec "$ns" ip link set lo up
export DC_LAB_ROOT="$lab"
export DC_PYTHON="$(command -v python)"
export DC_CHECKOUT="$GITHUB_WORKSPACE"
export DC_EVIDENCE="$RUNNER_TEMP/dc-integration-evidence"
mkdir -p "$DC_EVIDENCE"
sudo ip netns exec "$ns" runuser -u "$USER" -- env -i PATH="$PATH" GITHUB_ACTIONS=true RUNNER_TEMP="$RUNNER_TEMP" DC_LAB_ROOT="$lab" DC_PYTHON="$DC_PYTHON" DC_CHECKOUT="$DC_CHECKOUT" DC_EVIDENCE="$DC_EVIDENCE" DC_BROWSER_TOOLS="$RUNNER_TEMP/dc-ui-tools" DC_CHROME="$(command -v google-chrome || command -v chromium || true)" DC_BUILT_REHEARSAL=true DC_TEST_SCOPE="$DC_TEST_SCOPE" bash -s <<'LAB'
set -euo pipefail
umask 077
cd "$DC_CHECKOUT"
export HOME="$DC_LAB_ROOT/home"
export XDG_CONFIG_HOME="$HOME/config" XDG_RUNTIME_DIR="$HOME/runtime" XDG_DATA_HOME="$HOME/data"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_RUNTIME_DIR" "$XDG_DATA_HOME" "$DC_LAB_ROOT/rehearsal-media"
export ENVIRONMENT=e2e_install_rehearsal
export SUPERADMIN_EMAIL=ci-platform-admin@example.com
export ALLOWED_ORIGINS=http://127.0.0.1:5173
export DC_SYNTH_PASSWORD="$("$DC_PYTHON" -c 'import secrets; print(secrets.token_urlsafe(24))')"
export VITE_API_URL=http://127.0.0.1:8008 VITE_ENABLE_HTTPS=false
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
test "$(ip -o link show | wc -l)" -eq 1
printf '%s\n' "$(git rev-parse HEAD)" > "$DC_EVIDENCE/head.txt"
printf '%s\n' '857cff367130be780c5cecf2845b2178a6e6e74f' > "$DC_EVIDENCE/baseline-main.txt"
r12=$(git rev-parse HEAD^)
test "$r12" = '7ddef90c3d16900070632788d886680bc0ddba8c'
test "$(git diff --name-only "$r12" HEAD | sort)" = "$(printf '%s\n' backend/services/premium_document_headers.py backend/scripts/ci_v15_lot04_latin_fonts.py .github/scripts/v15-lot04-j3-lab.sh | sort)"
r11=$(git rev-parse "$r12^")
test "$r11" = 'b54adcf8dbd79712ce7c6273e65aee72e8e36f55'
test "$(git diff --name-only "$r11" "$r12" | sort)" = "$(printf '%s\n' backend/services/document_latin_fonts.py backend/services/document_validation_v15.py backend/services/premium_document_headers.py backend/scripts/ci_v15_lot04_latin_fonts.py frontend/scripts/ci-v15-lot04-j2-authority.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
r10=$(git rev-parse "$r11^")
test "$r10" = '13a5a9fb212771101335ab0f0e0f5f0cf6a541cf'
test "$(git diff --name-only "$r10" "$r11" | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
r9=$(git rev-parse "$r10^")
test "$r9" = '1035131e762d88132512aa86e419295758511114'
test "$(git diff --name-only "$r9" "$r10" | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
r8=$(git rev-parse "$r9^")
test "$r8" = 'f93e8285d59dfeef78e9a0877c2f6d9d44abcc98'
test "$(git diff --name-only "$r8" "$r9" | sort)" = "$(printf '%s\n' .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml frontend/scripts/ci-v15-lot04-draft-ui-after.mjs frontend/src/App.tsx frontend/src/components/mobile/OfflineQueueViewer.tsx frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx | sort)"
test "$(git rev-parse $r8^)" = 'ea5f4e95ce0ba7e4761abc9c0282e5017afa4690'
test "$(git rev-parse $r8^^)" = '6a55af1150fef43976fc6b35d56dc9cc1d0c30d2'
test "$(git rev-parse $r8^^^)" = '9dbb32e93d3cf178a48b01801fbe09b88d3d72bf'
test "$(git rev-parse $r8^^^^)" = '3ff7dc368a1c47901e8a8da97c0c9771dbe8956c'
test "$(git rev-parse $r8^^^^^)" = '5aca62023a0671b57b2ec013d892b83f54b3333d'
test "$(git rev-parse $r8^^^^^^)" = 'a6977ea637c71a479bf79062842dc2986effe3db'
test "$(git rev-parse $r8^^^^^^^)" = '99f3a7297fa8d4189ab220fe5cb515aa0bc6c07d'
test "$(git rev-parse $r8^^^^^^^^)" = 'af19eb57673b23f1348aaaeef30bdd7e332f0262'
test "$(git rev-parse $r8^^^^^^^^^)" = 'ba8bdfc23158e8f62ae78a0cf703de1acefbc0da'
test "$(git rev-parse $r8^^^^^^^^^^)" = '8b8ef77538d8286d8191e22e4245b774fccb0ef9'
test "$(git rev-parse $r8^^^^^^^^^^^)" = '6c30fca04db446de602e90c8c23c4802ca167a96'
test "$(git rev-parse $r8^^^^^^^^^^^^)" = '398b3a0a55bb8693127bf4e1095e0a9145f33e79'
test "$(git rev-parse $r8^^^^^^^^^^^^^)" = '94c3fe6aeeb315b7eef81e4c2dce7348b482a306'
test "$(git rev-parse $r8^^^^^^^^^^^^^^)" = 'ad56333cad539f6833e32403cb44229edb13f378'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^)" = 'd39d057a52ab3ac5e71349aa43a8a4545371c4f5'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^^)" = '3f50ace8dfb9e5feae90974bac18e5c716e1c8ce'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^^^)" = 'a5083dd322eb84de4d481b3b8bb1a1dc73cebcf4'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^^^^)" = '80fef5d133997e898e8dbb48900114aec6553584'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^^^^^)" = '3896bd33cf70b615922f916c33e844a4f38b6a38'
test "$(git rev-parse $r8^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^)" = '857cff367130be780c5cecf2845b2178a6e6e74f'
test "$(git rev-parse 857cff367130be780c5cecf2845b2178a6e6e74f^{tree})" = 'd9d37d707e41b69fb80191dfe10ab4407904b027'
test "$(git diff --name-only $r8^ $r8 | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^ $r8^ | sort)" = "$(printf '%s\n' .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^ $r8^^ | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentHub.tsx frontend/src/features/admin/DocumentStudio/StudioFooter.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^ $r8^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^ $r8^^^^ | sort)" = "$(printf '%s\n' frontend/src/components/mobile/OfflineQueueViewer.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^ $r8^^^^^ | sort)" = "$(printf '%s\n' .github/scripts/v15-lot04-j3-lab.sh | sort)"
test "$(git diff --name-only $r8^^^^^^^ $r8^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml frontend/src/features/admin/DocumentHub.tsx frontend/src/features/admin/DocumentStudio/StudioHeader.tsx | sort)"
test "$(git diff --name-only $r8^^^^^^^^ $r8^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^ $r8^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^ $r8^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^ $r8^^^^^^^^^^ | sort)" = "$(printf '%s\n' backend/routers/auth.py backend/routers/documents.py backend/services/document_validation_v15.py frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^ $r8^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^ $r8^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' .github/workflows/v15-lot04-j2-authority.yml .github/scripts/v15-lot04-j3-lab.sh | sort)"
test "$(git diff --name-only $r8^^^^^^^^^^^^^^^^^^^ $r8^^^^^^^^^^^^^^^^^^ | sort)" = "$(printf '%s\n' frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/src/features/admin/DocumentStudio/DocumentAuthorSelection.ts frontend/src/features/admin/DocumentStudio/StudioFooter.tsx frontend/src/features/admin/DocumentHub.tsx backend/services/generators/ordonnance_gen.py frontend/scripts/ci-v15-lot04-draft-ui-after.mjs .github/workflows/v15-lot04-j2-authority.yml | sort)"
test "$(git diff --name-only 857cff367130be780c5cecf2845b2178a6e6e74f $r8 | sort)" = "$(printf '%s\n' .github/scripts/v15-lot04-j3-lab.sh .github/workflows/v15-lot04-j2-authority.yml backend/alembic/versions/neo000000034_document_drafts_v15.py backend/alembic/versions/neo000000035_document_validation_v15.py backend/main.py backend/models_document_provenance_p3.py backend/routers/auth.py backend/routers/documents.py backend/routers/insurance_submissions.py backend/routers/mobile_legacy.py backend/routers/team.py backend/schemas/documents.py backend/scripts/ci_v15_lot04_draft_store.py backend/services/archive_service.py backend/services/certificate_signer_policy.py backend/services/cycle_preview_retention.py backend/services/document_draft_store_v15.py backend/services/document_signature_p3.py backend/services/document_validation_v15.py backend/services/generators/accounting_gen.py backend/services/generators/certificat_gen.py backend/services/generators/ordonnance_gen.py backend/services/insurance_validation.py backend/services/practitioner_policy.py backend/services/station_print_cabinet_clinical_gate_v15.py frontend/scripts/ci-v15-lot04-draft-restart.mjs frontend/scripts/ci-v15-lot04-draft-ui-after.mjs frontend/scripts/ci-v15-lot04-draft-ui-before.mjs frontend/scripts/ci-v15-lot04-j2-authority.mjs frontend/src/components/mobile/OfflineQueueViewer.tsx frontend/src/features/admin/DocumentHub.tsx frontend/src/features/admin/DocumentStudio/DocumentAuthorSelection.ts frontend/src/features/admin/DocumentStudio/DocumentHubContent.tsx frontend/src/features/admin/DocumentStudio/LibreDraftControlsV15.tsx frontend/src/features/admin/DocumentStudio/StudioFooter.tsx frontend/src/features/admin/DocumentStudio/StudioHeader.tsx | sort)"
echo LAB_LOOPBACK_ONLY
"$DC_PYTHON" -B -m backend.scripts.ci_v15_lot04_latin_fonts --lab-provision
if [ "$DC_TEST_SCOPE" = cycle-preview ] || [ "$DC_TEST_SCOPE" = cycle-ui-after ] || [ "$DC_TEST_SCOPE" = cycle-ui-b01 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02a ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02b1 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02b2 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b03diag ]; then
  export DIGITAL_CROWN_ARABIC_FONT="$DC_LAB_ROOT/ci-validation-font.ttf"
  cp "$DC_CHECKOUT/backend/static/assets/fonts/dc-latin-v1/DejaVuSans.ttf" "$DIGITAL_CROWN_ARABIC_FONT"
fi
"$DC_PYTHON" -m backend.scripts.ci_fresh_backend_rehearsal
"$DC_PYTHON" -m backend.scripts.ci_v15_lot01_stock_seed seed
"$DC_PYTHON" - < frontend/scripts/ci-v15-lot02-premium-seed.py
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
    if os.environ.get("DC_TEST_SCOPE") in ("cycle-ui-after","cycle-ui-b01","cycle-ui-b02a"):
        # Explicitly fictional reference; do not imitate CNOPS or AMMPS provenance.
        import json
        from pathlib import Path
        from backend.services import medication_dict as md
        from backend.core.runtime_safety import is_explicitly_isolated
        assert os.environ.get("GITHUB_ACTIONS") == "true"
        assert os.environ.get("ENVIRONMENT") == "e2e_install_rehearsal"
        assert is_explicitly_isolated(os.environ["DATABASE_URL"])
        assert not md._LOADED
        paths = [md._DATA_PATH, md._AMMPS_DATA_PATH, md._AMMPS_CURRENT_DATA_PATH]
        assert all(not Path(p).exists() for p in paths), "Unexpected real source; refuse substitution"
        root = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
        assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
        fixture = root / "ci-synthetic-medications.json"
        with fixture.open("x", encoding="utf-8") as f:
            json.dump([{"nom":"CI-SYNTHETIC CATALOG PRODUCT","dci":"CI-SYNTHETIC SUBSTANCE","dosage":"TEST","unite":"","forme":"CI-SYNTHETIC FORM"}], f)
        md._DATA_PATH = str(fixture)
        md.CATALOG_SOURCE = {"id":"ci-synthetic-catalog","label":"CI SYNTHETIC ONLY — not a clinical source","license":"synthetic-test-only","source_url":"","snapshot_date":"2000-01-01","freshness":"synthetic_fixture","current_marketing_status_verified":False}
        # Use the actual JSON loader and API; never inject records into _MEDS or mock HTTP.
        proof = {"real_catalog_files_present":0,"fixture_only":True,"source_id":"ci-synthetic-catalog","clinical_qualification":False}
        with (Path(os.environ["DC_EVIDENCE"]) / "j3-catalog-fixture-scope.json").open("x",encoding="utf-8") as f:
            json.dump(proof,f)
    with open(os.path.join(os.environ["DC_LAB_ROOT"], "shutdown-stacks.log"), "a") as stacks:
        faulthandler.register(signal.SIGUSR1, file=stacks, all_threads=True)
        config = uvicorn.Config("backend.main:app", host="127.0.0.1", port=8008)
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
driver_pid=
cleanup_lab() {
  local rc=$?
  trap - EXIT
  set +e
  if [ -n "$driver_pid" ]; then
    kill -TERM "$driver_pid" 2>/dev/null || true
    wait "$driver_pid" 2>/dev/null || true
  fi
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
if [ "$DC_TEST_SCOPE" = cycle-ui-after ] || [ "$DC_TEST_SCOPE" = cycle-ui-b01 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02a ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02b1 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b02b2 ] || [ "$DC_TEST_SCOPE" = cycle-ui-b03diag ]; then
  "$DC_PYTHON" - <<'PY'
import importlib.util
from pathlib import Path
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from backend.scripts import ci_v15_lot04_draft_store
from backend import database
from backend.core.schema_runtime import assert_database_at_current_head
spec=importlib.util.spec_from_file_location("draft_migration",Path("backend/alembic/versions/neo000000034_document_drafts_v15.py"))
migration=importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)
assert_database_at_current_head(database.engine)
with database.engine.begin() as conn:
    assert "document_drafts_v15" not in sa.inspect(conn).get_table_names()
    with Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    validation_spec=importlib.util.spec_from_file_location("validation_migration",Path("backend/alembic/versions/neo000000035_document_validation_v15.py"))
    validation=importlib.util.module_from_spec(validation_spec)
    validation_spec.loader.exec_module(validation)
    assert "document_validation_v15" not in sa.inspect(conn).get_table_names()
    with Operations.context(MigrationContext.configure(conn)):
        validation.upgrade()
assert_database_at_current_head(database.engine)
PY
  export VITE_DOCUMENT_DRAFT_LAB=true
  test -x "$DC_CHROME"
  (cd frontend && exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173) > "$DC_LAB_ROOT/vite.log" 2>&1 &
  vite_pid=$!
  cat > "$DC_LAB_ROOT/quote-business-oracle.py" <<'PY'
import os, json
from pathlib import Path
from hashlib import sha256
from sqlalchemy import MetaData,Table,select
from backend import database
assert os.environ.get('DC_TEST_SCOPE') in ('cycle-ui-after','cycle-ui-b01','cycle-ui-b02a','cycle-ui-b02b1','cycle-ui-b02b2','cycle-ui-b03diag')
assert os.environ.get('DIGITALCROWN_ISOLATED_RUNTIME')=='true'
assert os.environ.get('ENVIRONMENT')=='e2e_install_rehearsal'
names=['document_archives','actes','payments','installment_plans','installments','appointments','doctor_act_habits','cabinet_catalog_act_preferences']
with database.SessionLocal() as db:
    out={}
    for name in names:
        t=Table(name,MetaData(),autoload_with=db.get_bind())
        rows=sorted(json.dumps(dict(row),sort_keys=True,default=str) for row in db.execute(select(t)).mappings())
        out[name]={'count':len(rows),'hash':sha256(json.dumps(rows).encode()).hexdigest()}
    root=Path(os.environ['MEDIA_ROOT'])/'archives'
    out['archived_media']={str(x.relative_to(root)):sha256(x.read_bytes()).hexdigest() for x in sorted(root.rglob('*')) if x.is_file()}
    print(json.dumps(out,sort_keys=True))
PY
  "$DC_PYTHON" - < "$DC_LAB_ROOT/quote-business-oracle.py" > "$DC_LAB_ROOT/quote-before.json"
  ui_rc=0
  if [ "$DC_TEST_SCOPE" = cycle-ui-b02b1 ]; then
    timeout --kill-after=10s 480s node frontend/scripts/ci-v15-lot04-draft-ui-after.mjs &
    driver_pid=$!
    for phase in expire stop restart; do
      signal="$DC_LAB_ROOT/b02b1-$phase"
      for attempt in $(seq 1 120); do
        if [ -f "$signal-request" ]; then break; fi
        kill -0 "$driver_pid" 2>/dev/null || { wait "$driver_pid"; exit 1; }
        sleep 1
      done
      test -f "$signal-request"
      if [ "$phase" = expire ]; then
        "$DC_PYTHON" - <<'PY'
import os,time,uuid
from pathlib import Path
import sqlalchemy as sa
from backend import database
assert os.environ["DC_TEST_SCOPE"]=="cycle-ui-b02b1"
assert os.environ["DIGITALCROWN_ISOLATED_RUNTIME"]=="true"
root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
proof_id=(root/"b02b1-expire-request").read_text()
assert str(uuid.UUID(proof_id))==proof_id
with database.SessionLocal() as db:
    t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
    row=db.execute(sa.select(t).where(t.c.id==proof_id)).mappings().one()
    assert row["kind"]=="libre" and row["confirmed_at"] is None and row["expires_at"]>int(time.time())
    assert db.execute(t.update().where(t.c.id==proof_id,t.c.confirmed_at.is_(None)).values(expires_at=int(time.time())-1)).rowcount==1
    db.commit()
    assert db.execute(sa.select(t.c.expires_at).where(t.c.id==proof_id)).scalar_one()<int(time.time())
print("B02B1_ISOLATED_EXPIRED_PROOF_FIXTURE_PASS")
PY
      elif [ "$phase" = stop ]; then
        test "$(cat "$signal-request")" = READY
        old_pid="$pid"
        stop_lab_process BACKEND "$pid"
        pid=
        if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null 2>&1; then exit 1; fi
        printf '%s\n' BACKEND_GRACEFUL_STOP_AND_HEALTH_UNREACHABLE > "$DC_EVIDENCE/j3-b02b1-stop.txt"
      else
        test "$(cat "$signal-request")" = READY
        test -z "$pid"
        "$DC_PYTHON" "$DC_LAB_ROOT/uvicorn-diagnostic.py" > "$backend_log" 2>&1 &
        pid=$!
        test "$pid" != "$old_pid"
        for attempt in $(seq 1 60); do
          if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null; then break; fi
          sleep 1
        done
        curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null
        printf '%s\n' BACKEND_RESTART_DIFFERENT_PID_HEALTH_PASS > "$DC_EVIDENCE/j3-b02b1-restart.txt"
      fi
      printf '%s' READY > "$signal-ready.tmp"
      mv "$signal-ready.tmp" "$signal-ready"
    done
    wait "$driver_pid" || ui_rc=$?
    driver_pid=
  else
    if [ "$DC_TEST_SCOPE" = cycle-ui-after ] || [ "$DC_TEST_SCOPE" = cycle-ui-b03diag ]; then
      xvfb-run -a --server-args="-screen 0 1920x1200x24 -nolisten tcp" timeout --kill-after=10s 600s node frontend/scripts/ci-v15-lot04-draft-ui-after.mjs || ui_rc=$?
    else
      timeout --kill-after=10s 480s node frontend/scripts/ci-v15-lot04-draft-ui-after.mjs || ui_rc=$?
    fi
  fi
  "$DC_PYTHON" - < "$DC_LAB_ROOT/quote-business-oracle.py" > "$DC_LAB_ROOT/quote-after.json"
  cmp "$DC_LAB_ROOT/quote-before.json" "$DC_LAB_ROOT/quote-after.json"
  printf '%s\n' '{"business_tables_and_archived_media_unchanged":true}' > "$DC_EVIDENCE/j3-quote-business-proof.json"
  test "$ui_rc" -eq 0
  "$DC_PYTHON" - <<'PY'
import os,json
from pathlib import Path
import sqlalchemy as sa
from backend import database
root=Path(os.environ["DC_EVIDENCE"]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
assert os.environ["DC_TEST_SCOPE"] in ("cycle-ui-after","cycle-ui-b01","cycle-ui-b02a","cycle-ui-b02b1","cycle-ui-b02b2","cycle-ui-b03diag")
scope=os.environ["DC_TEST_SCOPE"]
expected=1 if scope=="cycle-ui-b03diag" else 4 if scope=="cycle-ui-b02b2" else 3 if scope=="cycle-ui-b02b1" else 8 if scope=="cycle-ui-b02a" else 5 if scope=="cycle-ui-b01" else 6
confirmed_expected=1 if scope in ("cycle-ui-b02a","cycle-ui-b02b1","cycle-ui-b02b2","cycle-ui-b03diag") else 5
proofs=json.loads((root/"j3-d4b-proof-ids.json").read_text())
if scope=="cycle-ui-b02b2":
    race=json.loads((root/"j3-b02b2-race.json").read_text())
    assert race["logoutStatus"]==204 and race["confirmStatus"] in (200,401)
    race_rows=[p for p in proofs if p.get("reason")=="race"]
    assert len(race_rows)==1 and race_rows[0]["id"]==race["proofId"]
    assert race_rows[0]["stale"]==(race["confirmStatus"]==401)
    confirmed_expected=1+int(race["confirmStatus"]==200)
assert len(proofs)==expected and len({p["id"] for p in proofs})==expected
with database.SessionLocal() as db:
    t=sa.Table("document_validation_v15",sa.MetaData(),autoload_with=db.connection())
    rows={r["id"]:r for r in db.execute(sa.select(t).where(t.c.id.in_([p["id"] for p in proofs]))).mappings()}
    assert len(rows)==expected
    for p in proofs:
        r=rows[p["id"]]
        assert r["kind"]==p["kind"] and r["patient_id"]==p["patientId"]
        assert r["revision"]==p["revision"] and r["preview_sha256"]==p["hash"]
        assert (r["confirmed_at"] is not None)==(not p.get("stale",False))
    assert {p["kind"] for p in proofs if not p.get("stale")}==({"libre"} if scope in ("cycle-ui-b02a","cycle-ui-b02b1","cycle-ui-b02b2","cycle-ui-b03diag") else {"libre","certificat","ordonnance","devis","honoraires"})
    if scope=="cycle-ui-b02a":
        assert {p.get("reason","stale") for p in proofs if p.get("stale")}=={"edit-revert","author","close","browser-expiry","type","patient","stale"}
    if scope=="cycle-ui-b02b1":
        assert {p.get("reason") for p in proofs if p.get("stale")}=={"server-expiry","backend-stop"}
        assert (root/"j3-b02b1-stop.txt").is_file() and (root/"j3-b02b1-restart.txt").is_file()
    if scope=="cycle-ui-b02b2":
        assert {p.get("reason") for p in proofs if p.get("stale")}==({"session","patient-spa","race"} if race["confirmStatus"]==401 else {"session","patient-spa"})
    (root/"j3-d4b-db-proof.json").write_text(json.dumps({"exact_confirmed":confirmed_expected,"stale_unconfirmed":expected-confirmed_expected,"business_unchanged":True}))
PY
elif [ "$DC_TEST_SCOPE" = cycle-ui-before ]; then
  test -x "$DC_CHROME"
  (cd frontend && exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173) > "$DC_LAB_ROOT/vite.log" 2>&1 &
  vite_pid=$!
  timeout --kill-after=10s 300s node frontend/scripts/ci-v15-lot04-draft-ui-before.mjs
elif [ "$DC_TEST_SCOPE" = cycle-preview ]; then
  test ! -e "$DC_LAB_ROOT/draft-restart-request"
  test ! -e "$DC_LAB_ROOT/draft-restart-ready"
  timeout --kill-after=10s 480s node frontend/scripts/ci-v15-lot04-j2-authority.mjs &
  driver_pid=$!
  for phase in draft validation; do
    signal="$DC_LAB_ROOT/$phase-restart"
    for attempt in $(seq 1 180); do
      if [ -f "$signal-request" ]; then break; fi
      kill -0 "$driver_pid" 2>/dev/null || { wait "$driver_pid"; exit 1; }
      sleep 1
    done
    test "$(cat "$signal-request")" = READY
    old_pid="$pid"
    stop_lab_process BACKEND "$pid"
    pid=
    "$DC_PYTHON" "$DC_LAB_ROOT/uvicorn-diagnostic.py" > "$backend_log" 2>&1 &
    pid=$!
    test "$pid" != "$old_pid"
    for attempt in $(seq 1 60); do
      if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null; then break; fi
      sleep 1
    done
    curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null
    evidence=j3-b2-restart-process.txt
    if [ "$phase" = validation ]; then evidence=j3-d4-validation-restart-process.txt; fi
    printf '%s\n' BACKEND_RESTART_DIFFERENT_PID_GRACEFUL_STOP_PASS > "$DC_EVIDENCE/$evidence"
    printf '%s' READY > "$signal-ready.tmp"
    mv "$signal-ready.tmp" "$signal-ready"
  done
  wait "$driver_pid"
  driver_pid=
elif [ "$DC_TEST_SCOPE" != stock-session ]; then
  timeout --kill-after=10s 180s node frontend/scripts/ci-v15-lot04-j2-authority.mjs
else
  timeout --kill-after=10s 1800s node frontend/scripts/ci-v15-lot04-j2-authority.mjs
fi
LAB
