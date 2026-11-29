import os, sys, json, hashlib, urllib.request, urllib.parse, urllib.error
from pathlib import Path
from backend import database, models
origin='http://127.0.0.1:8008'
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(path, method='GET', headers=None, body=None):
    request=urllib.request.Request(origin+path, data=body, headers=headers or {}, method=method)
    try:
        with opener.open(request, timeout=20) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
with database.SessionLocal() as db:
    fixtures={p.prenom:p.id for p in db.query(models.Patient).filter(models.Patient.nom=='CI-SYNTHETIC').all()}
assert set(fixtures)=={'Fixturea','Fixtureb','Fixturec'}
session_path=Path(os.environ['DC_LAB_ROOT'],'photo-restart-sessions.json')
assert session_path.stat().st_mode & 0o077 == 0
sessions=json.loads(session_path.read_text())
a,c=sessions['A'],sessions['C']
results=[]
digests={}
for label, owner, name, expected in [('A removed',a,'Fixturea',404),('B retained',a,'Fixtureb',200),('C retained',c,'Fixturec',200),('cross tenant C denied',a,'Fixturec',403),('cross tenant B denied',c,'Fixtureb',403)]:
    status, headers, data=call('/api/patients/'+str(fixtures[name])+'/photo',headers=owner)
    ok=status==expected
    if expected==200:
        ok=ok and headers.get('Content-Type')=='image/jpeg' and 'no-store' in headers.get('Cache-Control','') and data.startswith(bytes([255,216]))
        if ok: digests[name]=hashlib.sha256(data).hexdigest()
    results.append({'label':label,'pass':ok,'status':status})
phase=sys.argv[1]
baseline=Path(os.environ['DC_LAB_ROOT'],'photo-restart-digests.json')
if phase=='before':
    baseline.write_text(json.dumps(digests))
else:
    results.append({'label':'B/C exact served JPEG bytes after process restart','pass':digests==json.loads(baseline.read_text()) and len(digests)==2})
Path(os.environ['DC_EVIDENCE'],'lot02-restart-'+phase+'-results.json').write_text(json.dumps(results))
for row in results: print('LOT02_RESTART_CASE '+json.dumps(row))
assert all(row['pass'] for row in results)
