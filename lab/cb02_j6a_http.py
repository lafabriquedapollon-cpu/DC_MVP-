"""CB02 J6A: real loopback HTTP, real auth/Station/SQLCipher, synthetic only.

Reuse the established fresh rehearsal and loopback server. No dependency
overrides, no mock DB, no changes to production middleware or route flags.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import time
import statistics

import sqlalchemy as sa
from sqlalchemy import event

from backend import database, models
from backend.config import settings
from backend.main import app
from backend.routers.bot_workflows import cabinet_day_context
from backend.scripts.ci_v15_lot04_j4_http import server, token, headers
from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user, _make_patient, _make_station
from backend.security import create_access_token, create_refresh_token, token_blacklist
from backend.services.signup_email_otp_rehearsal import desktop_claims

PATH = "/api/bot/guided/preview"
CASES = []
FAILURES = []

def case(name, run):
    try:
        run()
    except Exception as exc:
        FAILURES.append(name)
        # Synthetic test labels only. Never emit response bodies, SQL or tokens.
        print("CB02_J6A_FAIL", name, type(exc).__name__, flush=True)
    else:
        print("CB02_J6A_PASS", name, flush=True)
    CASES.append(name)

def expect(value, expected):
    if value != expected:
        raise AssertionError("unexpected value")

def seed():
    with database.SessionLocal() as db:
        owner = _make_user(db,"cb02-owner@example.test")
        other = _make_user(db,"cb02-other@example.test")
        actor = _make_user(db,"cb02-actor@example.test",owner.id)
        actor.permissions={"agenda":True,"patients":True}
        agenda_only = _make_user(db,"cb02-agenda@example.test",owner.id)
        agenda_only.permissions={"agenda":True,"patients":False}
        patient_only = _make_user(db,"cb02-patients@example.test",owner.id)
        patient_only.permissions={"agenda":False,"patients":True}
        inactive = _make_user(db,"cb02-inactive@example.test",owner.id)
        inactive.is_active=False
        pending = _make_user(db,"cb02-pending@example.test",owner.id)
        pending.approval_status="pending"
        def patient(tenant, name, suffix, dossier=None, deleted=False):
            row=_make_patient(db,tenant,suffix)
            row.nom=name
            row.numero_dossier=dossier
            if deleted:
                row.deleted_at=datetime.now(timezone.utc).replace(tzinfo=None)
            db.flush()
            return row
        first=patient(owner.id,"FICTIF","Alpha","900001")
        second=patient(owner.id,"FICTIF","Beta",str(first.id))
        h1=patient(owner.id,"HOMONYME","Gamma","900002")
        h2=patient(owner.id,"HOMONYME","Delta","900003")
        foreign=patient(other.id,"HOMONYME","Epsilon","900001")
        deleted=patient(owner.id,"HOMONYME","Deleted","900004",True)
        for i in range(6):
            patient(owner.id,"MULTIPLE",f"Fixture{i}",str(910000+i))
        accent=patient(owner.id,"ACCENTÉ","Accent","900005")
        plain=patient(owner.id,"ACCENTE","Plain","900006")
        single_accent=patient(owner.id,"SEULÉ","Single","900007")
        accent_foreign=patient(other.id,"ACCENTÉ","Foreign","900008")
        accent_deleted=patient(owner.id,"ACCENTÉ","Deleted","900009",True)
        dossier_only=patient(owner.id,"AUTREFICTIF","Dossier","SEULÉ")
        name_only=patient(owner.id,"SEULÉTEST","Name","900010")
        # The dossier value must not become a name candidate.
        name_collision=patient(owner.id,"AUTRENOM","Collision","SEULETEST")
        # Synthetic volume, inserted before snapshots. Target at the end of scan.
        db.execute(sa.insert(models.Patient), [
            dict(nom="VOLUMEFICTIF", prenom=f"Fixture{i}", numero_dossier=str(1000000+i),
                 date_naissance=datetime(2000,1,1), sexe="M", employer_id=owner.id)
            for i in range(10000)
        ])
        db.execute(sa.insert(models.Patient), [
            dict(nom="SEULÉTEST", prenom=f"Foreign{i}", numero_dossier=str(2000000+i),
                 date_naissance=datetime(2000,1,1), sexe="M", employer_id=other.id)
            for i in range(1000)
        ])
        last=patient(owner.id,"CIBLEFIN","Volume","900011")
        def station(user,label,mode=None):
            raw=secrets.token_urlsafe(32)
            row=_make_station(db,user.id,label)
            row.token_hash=sha256(raw.encode()).hexdigest()
            row.default_experience=mode
            return row,raw
        st,raw=station(owner,"CB02")
        _,locked=station(owner,"CB02-LOCK","station")
        _,foreign_raw=station(other,"CB02-FOREIGN")
        db.commit()
        return dict(first=first.id,second=second.id,h1=h1.id,h2=h2.id,
                    foreign=foreign.id,deleted=deleted.id,accent=accent.id,
                    plain=plain.id,single_accent=single_accent.id,accent_foreign=accent_foreign.id,
                    accent_deleted=accent_deleted.id,name_only=name_only.id,name_collision=name_collision.id,
                    last=last.id,station=st.id,
                    raw=raw,locked=locked,foreign_raw=foreign_raw,
                    actor=actor.id,tok=token(db,actor),fresh=token(db,actor),
                    agenda_tok=token(db,agenda_only),patient_tok=token(db,patient_only),
                    inactive_tok=token(db,inactive),pending_tok=token(db,pending),
                    other_tok=token(db,other),
                    refresh=create_refresh_token(desktop_claims(db,actor)),
                    expired=create_access_token(desktop_claims(db,actor),timedelta(seconds=-60)))

def snapshot():
    # Compare every application table, not just counts of appointments.
    # Hash only in memory; no patient records or DB are exported.
    with database.engine.connect() as conn:
        names=sa.inspect(conn).get_table_names()
        out={}
        for name in sorted(names):
            table=sa.Table(name,sa.MetaData(),autoload_with=conn)
            rows=sorted(repr(tuple(row)) for row in conn.execute(sa.select(table)))
            out[name]=(len(rows),sha256("\n".join(rows).encode()).hexdigest())
        return out

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or settings.ENVIRONMENT!="e2e_install_rehearsal":
        raise RuntimeError("CI isolated rehearsal only")
    root=Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    if Path(os.environ["DATABASE_URL"].removeprefix("sqlite:///")).resolve()!=root/"fresh-rehearsal.db":
        raise RuntimeError("unexpected database target")
    assert database.engine.url.drivername=="sqlite+pysqlcipher"
    assert sum(getattr(r,"path",None)==PATH for r in app.routes)==1
    assert settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED is False
    assert settings.CROWN_BOT_GUIDED_NLU_ENABLED is False
    assert not settings.CROWN_BOT_CB03_PREPARATION_ENABLED
    assert not settings.CROWN_BOT_CB03_STATUS_PREPARATION_ENABLED
    assert not settings.CROWN_BOT_CB03_CONFIRMATION_ENABLED
    ids=seed()
    auth=headers(ids["tok"],ids["raw"])
    agenda=headers(ids["agenda_tok"],ids["raw"])
    patients=headers(ids["patient_tok"],ids["raw"])
    before=snapshot()
    dml=[]
    def observe(conn,cursor,statement,parameters,context,executemany):
        verb=statement.lstrip().split(None,1)[0].upper() if statement.strip() else ""
        if verb in {"INSERT","UPDATE","DELETE","REPLACE","CREATE","DROP","ALTER"}:
            dml.append(verb)
    event.listen(database.engine,"before_cursor_execute",observe)
    try:
        with server() as client:
            def post(text="Agenda demain",code=200,h=auth,**extra):
                r=client.post(PATH,headers=h,json={"utterance":text,**extra})
                expect(r.status_code,code)
                data=r.json()
                if code==200:
                    expect(data.get("executable"),False)
                    assert "proposal" in data and data["proposal"] is None
                    assert not ({"action_id","pending_action_id","bound_scope","employer_id","raw_utterance"} & data.keys())
                return data
            def status(text,status,**kwargs):
                p=post(text,**kwargs)
                expect(p["status"],status)
                return p
            case("both_flags_off",lambda:post(code=404))
            settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=True
            case("guided_flag_off",lambda:post(code=404))
            settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=False
            settings.CROWN_BOT_GUIDED_NLU_ENABLED=True
            case("parent_flag_off",lambda:post(code=404))
            settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=True
            case("no_token",lambda:post(code=401,h=headers(None,ids["raw"])))
            for name in ("expired","refresh","inactive_tok","pending_tok"):
                case("auth_"+name,lambda name=name:post(code=401,h=headers(ids[name],ids["raw"])))
            for name,raw in (("missing",None),("foreign",ids["foreign_raw"]),("locked",ids["locked"])):
                case("station_"+name,lambda raw=raw:post(code=423,h=headers(ids["tok"],raw)))
            tomorrow=(datetime.fromisoformat(cabinet_day_context()["day"]).date()+timedelta(days=1)).isoformat()
            def agenda_ok():
                data=status("Agenda demain","requires_server_authorization",h=agenda)
                expect(data["fields"]["date"]["value"],tomorrow)
                assert "patient" not in data and "appointments" not in data
            case("agenda_authorized_preview_only",agenda_ok)
            case("agenda_denied",lambda:post(code=403,h=patients))
            case("patient_denied",lambda:post(f"Recherche patient {ids['first']}",code=403,h=agenda))
            for name,h in (("agenda_only",agenda),("patient_only",patients)):
                case("rdv_denied_"+name,lambda h=h:post(f"Prépare RDV patient {ids['first']} demain 10h contrôle",code=403,h=h))
            def patient_ok(text,expected,h=auth):
                data=status(text,"read",h=h)
                expect(data["patient"]["id"],expected)
                expect(data["fields"]["patient"]["source"],"server_verified")
            case("patient_explicit_id",lambda:patient_ok(f"Recherche patient {ids['first']}",ids["first"],patients))
            case("patient_explicit_dossier",lambda:patient_ok("Recherche dossier 900001",ids["first"]))
            case("id_dossier_collision_explicit",lambda:patient_ok(f"Recherche dossier {ids['first']}",ids["second"]))
            def draft():
                data=status(f"Prépare RDV patient {ids['first']} demain 10h contrôle","preview_only")
                expect(data["patient"]["id"],ids["first"])
                expect(data["fields"]["time"]["value"],"10:00")
            case("rdv_authorized_nonexecuting",draft)
            case("rdv_clarification",lambda:status("Prépare RDV demain 10h contrôle","clarification"))
            case("refuse_direct_write",lambda:status("Confirme le RDV","refused"))
            case("refuse_mixed_intent",lambda:status("Agenda patient 101 demain","refused"))
            for k,v in (("execute",True),("previous",{}),("pending_action_id","synthetic"),("employer_id",0),("cabinet_today","2026-01-01"),("principal_scope","other")):
                case("forbid_"+k,lambda k=k,v=v:post(code=422,**{k:v}))
            case("invalid_choice_zero",lambda:post(code=422,chosen_patient_id=0))
            case("choice_on_agenda",lambda:post(code=422,chosen_patient_id=ids["first"]))
            case("length_limit",lambda:post("x"*161,code=422))
            def hidden():
                foreign=post(f"Recherche patient {ids['foreign']}",code=404)
                deleted=post(f"Recherche patient {ids['deleted']}",code=404)
                unknown=post("Recherche patient 999999999",code=404)
                expect(foreign,deleted)
                expect(deleted,unknown)
            case("foreign_deleted_unknown_identical",hidden)
            def homonyms():
                data=status("Recherche Mme Homonyme","disambiguation")
                expect({p["id"] for p in data["candidates"]},{ids["h1"],ids["h2"]})
                assert "patient" not in data
            case("homonym_tenant_soft_delete",homonyms)
            def choose():
                data=status("Recherche Mme Homonyme","read",chosen_patient_id=ids["h2"])
                expect(data["patient"]["id"],ids["h2"])
            case("homonym_revalidate_choice",choose)
            for name in ("foreign","deleted","first"):
                case("stale_choice_"+name,lambda name=name:post("Recherche Mme Homonyme",code=409,chosen_patient_id=ids[name]))
            def overflow():
                data=status("Recherche Mme Multiple","clarification")
                assert "patient" not in data["fields"] and "candidates" not in data
            case("candidate_cap_no_partial_selection",overflow)
            # Safety oracle: normalization must never silently identify the
            # unaccented homonym in place of an accented request.
            def accent_collision():
                r=client.post(PATH,headers=auth,json={"utterance":"Recherche Mme Accenté"})
                if r.status_code==404:
                    return
                expect(r.status_code,200)
                data=r.json()
                expect(data["executable"],False)
                assert data["status"] in ("clarification","disambiguation","refused") or (
                    data["status"]=="read" and data.get("patient",{}).get("id")==ids["accent"])
            case("accent_collision_no_wrong_identity",accent_collision)
            def accent_unique():
                patient_ok("Recherche Mme Seulé",ids["single_accent"])
            case("accent_unique_supported",accent_unique)
            def exact_accent_candidates():
                for phrase in ("Recherche Mme Accenté","Recherche Mme Accente","Recherche Mme ACCENTE"):
                    data=status(phrase,"disambiguation")
                    expect({p["id"] for p in data["candidates"]},{ids["accent"],ids["plain"]})
                    expect(len(data["candidates"]),2)
                    assert "patient" not in data
                    expect(data["fields"]["patient"]["source"],"explicit_unverified")
            case("accent_exact_candidate_set",exact_accent_candidates)
            def select_each_variant():
                for name in ("accent","plain"):
                    data=status("Recherche Mme Accenté","read",chosen_patient_id=ids[name])
                    expect(data["patient"]["id"],ids[name])
                    expect(data["fields"]["patient"]["value"],f"id:{ids[name]}")
                    expect(data["fields"]["patient"]["source"],"server_verified")
            case("accent_both_choices_revalidated",select_each_variant)
            for name in ("accent_foreign","accent_deleted","first"):
                case("accent_choice_denied_"+name,lambda name=name:post(
                    "Recherche Mme Accenté",code=409,chosen_patient_id=ids[name]))
            case("name_not_dossier",lambda:patient_ok("Recherche Mme Seulétest",ids["name_only"]))
            case("name_choice_not_dossier",lambda:post("Recherche Mme Seulétest",code=409,
                                                       chosen_patient_id=ids["name_collision"]))
            case("rdv_accent_ambiguous",lambda:status("Prépare RDV Mme Accenté demain 10h contrôle","disambiguation"))
            def volume_benchmark():
                workloads=[
                    ("name_last",lambda:patient_ok("Recherche Mme Ciblefin",ids["last"])),
                    ("name_absent",lambda:post("Recherche Mme Inexistant",code=404)),
                    ("name_collision",exact_accent_candidates),
                    ("explicit_id",lambda:patient_ok(f"Recherche patient {ids['last']}",ids["last"])),
                ]
                results={}
                for label,run in workloads:
                    run()
                    durations=[]
                    for _ in range(20):
                        start=time.perf_counter()
                        run()
                        durations.append((time.perf_counter()-start)*1000)
                    ordered=sorted(durations)
                    results[label]={"n":len(ordered),"p50_ms":round(statistics.median(ordered),3),
                                    "p95_ms":round(ordered[18],3),"max_ms":round(ordered[-1],3),
                                    "http_requests_per_sample":3 if label=="name_collision" else 1}
                print("CB02_J6A_VOLUME="+json.dumps({"synthetic_owner_bulk":10000,
                      "synthetic_foreign_bulk":1000,"measure":"warm HTTP loopback client wall time, sequential",
                      "results":results}),flush=True)
            case("volume_correctness_and_latency",volume_benchmark)
            case("no_db_mutations",lambda:expect(dml,[]))
            case("all_tables_unchanged",lambda:expect(snapshot(),before))
            case("no_db_mutations_after_snapshot",lambda:expect(dml,[]))
    finally:
        settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=False
        settings.CROWN_BOT_GUIDED_NLU_ENABLED=False
        event.remove(database.engine,"before_cursor_execute",observe)
    # Deliberate fixture revocations only, outside no-write observation.
    with database.SessionLocal() as db:
        token_blacklist.revoke(ids["tok"],db)
    with database.SessionLocal() as db:
        db.get(models.WorkstationMode,ids["station"]).revoked_at=datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
    settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=True
    settings.CROWN_BOT_GUIDED_NLU_ENABLED=True
    try:
        with server() as client:
            case("revoked_token",lambda:expect(client.post(PATH,headers=auth,json={"utterance":"Agenda demain"}).status_code,401))
            case("revoked_station",lambda:expect(client.post(PATH,headers=headers(ids["fresh"],ids["raw"]),json={"utterance":"Agenda demain"}).status_code,423))
    finally:
        settings.CROWN_BOT_DETERMINISTIC_WORKFLOWS_ENABLED=False
        settings.CROWN_BOT_GUIDED_NLU_ENABLED=False
    def integrity():
        with database.engine.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA cipher_version").scalar_one()
            expect(conn.exec_driver_sql("PRAGMA integrity_check").scalar_one(),"ok")
            expect(conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(),[])
    case("sqlcipher_integrity",integrity)
    print("CB02_J6A_REPORT="+json.dumps({"cases":len(CASES),"passed":len(CASES)-len(FAILURES),"failed":FAILURES,"db_mutation_statements":len(dml),"backend":"actual product FastAPI; lifespan off; real auth and Station; real encrypted SQLCipher; synthetic DB only"}),flush=True)
    if FAILURES:
        raise SystemExit(1)

if __name__=="__main__":
    main()
