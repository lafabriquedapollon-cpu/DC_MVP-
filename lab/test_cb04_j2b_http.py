"""J2-B HTTP synthetic contract; positive identities overridden, actual RBAC/license.
No claims of real login or workstation FUE. No live DB, startup or external network.
"""
import os
from datetime import datetime, timedelta
from itertools import product
from zoneinfo import ZoneInfo

import pytest

if os.getenv("CB04_SYNTHETIC_HTTP_LAB") != "1":
    pytest.skip("Explicit isolated CB04 HTTP lab required", allow_module_level=True)
assert os.getenv("ENVIRONMENT") == "cb04_api_rehearsal"
assert os.getenv("DATABASE_URL") == "sqlite:///:memory:"

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from backend import database, models as m
from backend.routers.auth import get_current_user
from backend.routers import intelligence_cb04 as route

PATH="/api/intelligence/briefing-cb04-debts"
AGENDA="/api/intelligence/briefing-cb04"
MASTER="CROWN_BOT_CB04_READONLY_ENABLED"
FLAG="CROWN_BOT_CB04_DEBTS_READONLY_ENABLED"
NOW=datetime(2026,12,9,12,tzinfo=ZoneInfo("Africa/Casablanca"))
DAY=NOW.replace(tzinfo=None,hour=0)
KEYS=("agenda","accounting","patients")
FIELDS={"date","as_of","source","eligible_patients","patients_with_debt",
        "patients_without_billing_basis","total_known_due"}
REAL_CLOCK=route.cabinet_now

def ins(db,model,**kw):
    db.execute(model.__table__.insert().values(**kw))

@pytest.fixture
def lab(monkeypatch):
    engine=create_engine("sqlite:///:memory:",poolclass=StaticPool,
                         connect_args={"check_same_thread":False})
    @event.listens_for(engine,"connect")
    def fk(conn,_):
        conn.execute("PRAGMA foreign_keys=ON")
    tables={x.__table__ for x in (m.User,m.Patient,m.Appointment,m.Acte,m.Payment)}
    while True:
        expanded=tables|{f.column.table for t in tables for f in t.foreign_keys}
        if expanded==tables:break
        tables=expanded
    m.Base.metadata.create_all(engine,tables=list(tables))
    sql=[]
    @event.listens_for(engine,"before_cursor_execute")
    def capture(_conn,_cursor,statement,*_):
        sql.append(statement)
    with Session(engine) as db:
        full=dict.fromkeys(KEYS,True)
        for i,owner,licensed in [(1,None,True),(2,None,True),(3,None,False),
                                  (4,None,True),(11,1,False),(21,2,False),(31,3,True),(41,4,False)]:
            ins(db,m.User,id=i,employer_id=owner,is_licensed=licensed,
                role=m.UserRole.SECRETAIRE,permissions=full,
                email=f"synthetic-{i}@example.invalid",hashed_password="fixture-not-credential")
        for pid,owner in [(101,1),(102,1),(103,1),(201,2)]:
            ins(db,m.Patient,id=pid,employer_id=owner,nom="SYNTHETIC_PRIVATE",
                prenom="Fixture",date_naissance=DAY,sexe="F")
        for i,owner,pid,status in [(1,1,101,m.AppointmentStatus.PREVU),
                (2,1,101,m.AppointmentStatus.EN_SALLE_ATTENTE),(3,1,102,m.AppointmentStatus.PREVU),
                (4,1,103,m.AppointmentStatus.ANNULE),(5,2,201,m.AppointmentStatus.PREVU),
                (6,1,201,m.AppointmentStatus.PREVU),(7,2,103,m.AppointmentStatus.PREVU)]:
            ins(db,m.Appointment,id=i,employer_id=owner,patient_id=pid,status=status,
                datetime_start=DAY+timedelta(hours=10),motif="SYNTHETIC_PRIVATE")
        for i,pid,owner,amt in [(1,101,1,1000),(2,103,1,500),(3,201,2,250)]:
            ins(db,m.Acte,id=i,patient_id=pid,praticien_id=owner,type_acte=m.ActeType.SOIN,
                montant=amt,libelle="SYNTHETIC_PRIVATE")
        ins(db,m.Payment,id=1,patient_id=101,acte_id=1,amount=300)
        db.commit()
        app=FastAPI()
        app.include_router(route.router,prefix="/api/intelligence")
        app.dependency_overrides[database.get_db]=lambda:db
        def identify(i):
            app.dependency_overrides[get_current_user]=lambda:db.get(m.User,i)
        monkeypatch.setenv(MASTER,"1")
        monkeypatch.setenv(FLAG,"1")
        monkeypatch.setattr(route,"cabinet_now",lambda:NOW)
        with TestClient(app) as client:
            yield client,identify,db,sql
    engine.dispose()

def no_business_reads(sql):
    assert not any(any(k in s.lower() for k in ("appointments","actes","payments","patients"))
                   for s in sql)

def snapshot(db):
    return tuple(tuple(tuple(r) for r in db.execute(select(t.__table__).order_by(t.id)))
                 for t in (m.User,m.Patient,m.Appointment,m.Acte,m.Payment))

def payload(r,eligible,debtors,unknown,amount):
    assert r.status_code==200
    assert r.headers["cache-control"]=="no-store"
    assert set(r.json())==FIELDS
    assert r.json()==dict(date=NOW.date().isoformat(),as_of=NOW.isoformat(),
        source="active_acts_visible_payments",eligible_patients=eligible,patients_with_debt=debtors,
        patients_without_billing_basis=unknown,total_known_due=amount)
    assert "SYNTHETIC_PRIVATE" not in r.text

def test_no_token(lab):
    c,_,_,sql=lab
    sql.clear()
    assert c.get(PATH).status_code==401
    no_business_reads(sql)

def test_bad_token(lab):
    c,_,_,sql=lab
    sql.clear()
    assert c.get(PATH,headers={"Authorization":"Bearer invalid.synthetic.token"}).status_code==401
    no_business_reads(sql)

@pytest.mark.parametrize("bits",list(product((False,True),repeat=3)))
def test_all_permission_combinations(lab,bits):
    c,identify,db,sql=lab
    db.get(m.User,11).permissions=dict(zip(KEYS,bits))
    db.commit()
    identify(11)
    sql.clear()
    r=c.get(PATH)
    if all(bits):
        payload(r,2,1,1,700.0)
    else:
        assert r.status_code==403
        no_business_reads(sql)

@pytest.mark.parametrize("flag",[MASTER,FLAG])
@pytest.mark.parametrize("value",[None,"0","true"," 1",""])
def test_each_flag_fail_closed(lab,monkeypatch,flag,value):
    c,identify,_,sql=lab
    identify(11)
    if value is None:monkeypatch.delenv(flag,raising=False)
    else:monkeypatch.setenv(flag,value)
    sql.clear()
    assert c.get(PATH).status_code==404
    no_business_reads(sql)

def test_finance_off_does_not_disable_agenda(lab,monkeypatch):
    c,identify,_,_=lab
    identify(11)
    monkeypatch.delenv(FLAG,raising=False)
    assert c.get(PATH).status_code==404
    assert c.get(AGENDA).status_code==200

def test_unlicensed_employer(lab):
    c,identify,_,sql=lab
    identify(31)
    sql.clear()
    assert c.get(PATH).status_code==403
    no_business_reads(sql)

def test_other_tenant(lab):
    c,identify,_,_=lab
    identify(21)
    payload(c.get(PATH),1,1,0,250.0)

def test_empty_cabinet(lab):
    c,identify,_,_=lab
    identify(41)
    payload(c.get(PATH),0,0,0,0.0)

def test_repeat_read_no_mutation(lab):
    c,identify,db,sql=lab
    identify(11)
    before=snapshot(db)
    sql.clear()
    payload(c.get(PATH),2,1,1,700.0)
    payload(c.get(PATH),2,1,1,700.0)
    assert sql and all(s.lstrip().upper().startswith(("SELECT","WITH")) for s in sql)
    assert snapshot(db)==before

def test_scope_parameters_rejected(lab):
    c,identify,_,sql=lab
    identify(11)
    sql.clear()
    assert c.get(PATH,params={"employer_id":2,"date":"2026-12-10"}).status_code==422
    no_business_reads(sql)

def test_no_post(lab):
    c,identify,_,sql=lab
    identify(11)
    sql.clear()
    assert c.post(PATH,json={}).status_code==405
    no_business_reads(sql)

def test_inconsistent_payment_neutral(lab):
    c,identify,db,_=lab
    identify(11)
    ins(db,m.Payment,id=2,patient_id=101,acte_id=3,amount=25)
    db.commit()
    before=snapshot(db)
    r=c.get(PATH)
    assert r.status_code==503 and r.json()=={"detail":"Briefing indisponible."}
    assert snapshot(db)==before

def test_db_error_neutral(lab):
    c,identify,db,_=lab
    identify(11)
    def fail(_conn,_cursor,sql,*_):
        if "appointments" in sql.lower():
            raise OperationalError("SYNTHETIC_PRIVATE",{},RuntimeError("unavailable"))
    conn=db.connection()
    event.listen(conn,"before_cursor_execute",fail)
    try:
        r=c.get(PATH)
        assert r.status_code==503 and r.json()=={"detail":"Briefing indisponible."}
    finally:
        event.remove(conn,"before_cursor_execute",fail)

def test_bad_timezone(lab,monkeypatch):
    c,identify,_,sql=lab
    identify(11)
    monkeypatch.setattr(route,"cabinet_now",REAL_CLOCK)
    monkeypatch.setattr(route.settings,"CROWN_BOT_CABINET_TIMEZONE","Invalid/Synthetic")
    sql.clear()
    assert c.get(PATH).status_code==503
    no_business_reads(sql)

@pytest.mark.parametrize("extra",[
    {"patient_id":101},{"total_known_due":float("inf")},{"patients_with_debt":3},
    {"total_known_due":0.0},{"eligible_patients":"2"},
])
def test_output_validation_rejects_bad_service_result(lab,monkeypatch,extra):
    # Only this explicit fault-injection test substitutes the service output.
    c,identify,_,_=lab
    identify(11)
    actual=route.build_daily_debts
    def bad(*args,**kw):
        return dict(actual(*args,**kw),**extra)
    monkeypatch.setattr(route,"build_daily_debts",bad)
    r=c.get(PATH)
    assert r.status_code==503 and r.json()=={"detail":"Briefing indisponible."}
