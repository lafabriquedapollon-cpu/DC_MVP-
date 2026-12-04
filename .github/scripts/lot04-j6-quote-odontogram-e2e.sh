#!/usr/bin/env bash
set -euo pipefail
umask 077
case "${DC_TEST_SCOPE:-}" in
  cycle-ui-after) ;;
  *) echo INVALID_LAB_SCOPE >&2; exit 2 ;;
esac
test "${GITHUB_ACTIONS:-}" = true
lab=$(mktemp -d "$RUNNER_TEMP/dc-rehearsal.XXXXXXXX")
ns="dc-rehearsal-$GITHUB_RUN_ID"
trap 'sudo ip netns del "$ns" 2>/dev/null || true; rm -rf -- "$lab" "$RUNNER_TEMP/dc-ui-tools"' EXIT
sudo ip netns add "$ns"
sudo ip netns exec "$ns" ip link set lo up
# Both virtual endpoints are created inside the isolated namespace.
sudo ip netns exec "$ns" ip link add dcqa0 type veth peer name dcqa1
sudo ip netns exec "$ns" ip addr add 192.0.2.1/32 dev dcqa0
sudo ip netns exec "$ns" ip link set dcqa0 up
sudo ip netns exec "$ns" ip link set dcqa1 up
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
test "$(ip -o link show | wc -l)" -eq 3
ip -j link show > "$DC_EVIDENCE/netns-links.json"
ip -j -4 route show table all > "$DC_EVIDENCE/netns-routes-v4.json"
ip -j -6 route show table all > "$DC_EVIDENCE/netns-routes-v6.json"
"$DC_PYTHON" - <<'NET'
import json,os,pathlib
p=pathlib.Path(os.environ["DC_EVIDENCE"])
links=json.loads((p/"netns-links.json").read_text())
assert {x["ifname"] for x in links}=={"lo","dcqa0","dcqa1"}
peers={x["ifname"]:x for x in links}
assert all((("link_index" in peers[a] or "link" in peers[a]) and ("link_index" not in peers[a] or peers[a]["link_index"]==peers[b]["ifindex"]) and ("link" not in peers[a] or peers[a]["link"]==b)) for a,b in (("dcqa0","dcqa1"),("dcqa1","dcqa0")))
assert all("link_netnsid" not in x for x in links)
assert all(x.get("dst")!="default" for v in ("v4","v6") for x in json.loads((p/f"netns-routes-{v}.json").read_text()))
print("ISOLATED_VETH_NO_DEFAULT_ROUTE_PASS")
NET
printf '%s\n' "$(git rev-parse HEAD)" > "$DC_EVIDENCE/head.txt"
printf '%s\n' '857cff367130be780c5cecf2845b2178a6e6e74f' > "$DC_EVIDENCE/baseline-main.txt"
test "$(git rev-parse HEAD^)" = '34263e81555f7fc4b4eea37c744fe96af993f53b'
test "$(git diff --name-only HEAD^ HEAD | sort)" = "$(printf '%s\n' .github/workflows/lot04-j6-quote-odontogram-e2e.yml .github/scripts/lot04-j6-quote-odontogram-e2e.sh frontend/scripts/ci-lot04-j6-quote-odontogram.mjs frontend/src/features/patients/components/ClinicalHubCore.tsx frontend/src/features/patients/components/ClinicalHub.tsx frontend/src/features/patients/patientDocumentBoundary.ts frontend/src/features/patients/patientDraftNavigationGate.ts frontend/src/features/patients/PatientDraftRouteGuard.tsx frontend/src/features/patients/PatientDetails.tsx | sort)"
git diff --exit-code
echo J6_QUOTE_EXACT_SCOPE_PASS
echo LAB_ISOLATED_VETH
# Reuse the previously qualified independent browser oracle before application tests.
xvfb-run -a -s '-screen 0 1600x1200x24' node frontend/labs/odontogram-offline-layout/connectivity-probe.mjs
"$DC_PYTHON" -B -m backend.scripts.ci_v15_lot04_latin_fonts --lab-provision
"$DC_PYTHON" -m backend.scripts.ci_fresh_backend_rehearsal
"$DC_PYTHON" -m backend.scripts.ci_v15_lot01_stock_seed seed
"$DC_PYTHON" - < frontend/scripts/ci-v15-lot02-premium-seed.py
export PYTHONPATH="$DC_CHECKOUT"
export VITE_DOCUMENT_DRAFT_LAB=true
test -x "$DC_CHROME"
cat > "$DC_LAB_ROOT/server.py" <<'PY'
from backend.scripts.ci_v15_lot04_j4a_receipts import _install_candidate_schema
_install_candidate_schema()
import uvicorn
uvicorn.run("backend.main:app", host="127.0.0.1", port=8008, access_log=False)
PY
"$DC_PYTHON" "$DC_LAB_ROOT/server.py" > "$DC_LAB_ROOT/backend.log" 2>&1 &
backend_pid=$!
vite_pid=
cleanup() {
  rc=$?
  trap - EXIT
  if [ -n "$vite_pid" ]; then kill -TERM "$vite_pid" 2>/dev/null || true; fi
  kill -TERM "$backend_pid" 2>/dev/null || true
  for p in "$backend_pid" ${vite_pid:+"$vite_pid"}; do
    for i in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 1; done
    if kill -0 "$p" 2>/dev/null; then kill -KILL "$p" 2>/dev/null || true; rc=1; fi
    wait "$p" 2>/dev/null || true
  done
  exit "$rc"
}
trap cleanup EXIT
for i in $(seq 1 90); do
  if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null 2>&1; then break; fi
  kill -0 "$backend_pid" 2>/dev/null || { echo BACKEND_START_FAILED; exit 1; }
  sleep 1
done
curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:8008/health >/dev/null
cat > "$DC_LAB_ROOT/oracle.py" <<'PY'
import json, os, sys
from pathlib import Path
from hashlib import sha256
import sqlalchemy as sa
from backend import database
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
root=Path(os.environ['DC_LAB_ROOT'])
names=['document_archives','actes','payments','installment_plans','installments','appointments','doctor_act_habits','cabinet_catalog_act_preferences']
with database.SessionLocal() as db:
    assert db.connection().dialect.driver=='pysqlcipher'
    snapshot={}
    for name in names:
        t=sa.Table(name,sa.MetaData(),autoload_with=db.connection())
        rows=sorted(json.dumps(dict(r),sort_keys=True,default=str) for r in db.execute(sa.select(t)).mappings())
        snapshot[name]={'count':len(rows),'hash':sha256(json.dumps(rows).encode()).hexdigest()}
    archive=Path(os.environ['MEDIA_ROOT'])/'archives'
    snapshot['archived_media']={str(p.relative_to(archive)):sha256(p.read_bytes()).hexdigest() for p in sorted(archive.rglob('*')) if p.is_file()}
    if sys.argv[1]=='before':
        (root/'before.json').write_text(json.dumps(snapshot,sort_keys=True))
    else:
        assert snapshot==json.loads((root/'before.json').read_text()), 'Unexpected financial, appointment or archive side effect'
        expected=json.loads((root/'expected.json').read_text())
        t=sa.Table('document_drafts_v15',sa.MetaData(),autoload_with=db.connection())
        row=db.execute(sa.select(t).where(t.c.patient_id==expected['patient'],t.c.kind=='devis')).mappings().one()
        assert row['revision']==1
        assert sha256(row['payload_json'].encode()).hexdigest()==row['payload_sha256']
        assert json.loads(row['payload_json'])==expected['draft']
        from backend.models_clinical_p3 import PatientOdontogram
        clinical=db.query(PatientOdontogram).all()
        expected_rows={expected['patient']:(expected.get('clinical_revision',1),'ADULT',expected['clinical'])}
        if 'child' in expected:
            child=expected['child']
            expected_rows[child['patient']]=(child['revision'],'PEDIATRIC',child['state'])
        assert len(clinical)==len(expected_rows)
        assert {r.patient_id:(r.revision,r.dentition_type,r.state) for r in clinical}==expected_rows
        assert db.connection().exec_driver_sql('PRAGMA integrity_check').scalar_one()=='ok'
        assert not db.connection().exec_driver_sql('PRAGMA foreign_key_check').fetchall()
        (Path(os.environ['DC_EVIDENCE'])/'db-proof.json').write_text(json.dumps({'sqlcipher':True,'draft_exact':True,'clinical_exact':True,'business_unchanged':True,'integrity_ok':True}))
        print('J6_QUOTE_SQLCIPHER_DB_ORACLE_PASS')
PY
"$DC_PYTHON" "$DC_LAB_ROOT/oracle.py" before
(cd frontend && exec node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173) > "$DC_LAB_ROOT/vite.log" 2>&1 &
vite_pid=$!
# Preserve business/SQLCipher proof independently of the subsequent UI connectivity probe.
driver_rc=0
timeout --kill-after=10s 480s node frontend/scripts/ci-lot04-j6-quote-odontogram.mjs || driver_rc=$?
oracle_rc=0
if test -f "$DC_LAB_ROOT/expected.json"; then
  "$DC_PYTHON" "$DC_LAB_ROOT/oracle.py" after || oracle_rc=$?
else
  echo J6_QUOTE_SQLCIPHER_ORACLE_NOT_REACHED
  oracle_rc=1
fi
test "$driver_rc" -eq 0 && test "$oracle_rc" -eq 0
LAB
