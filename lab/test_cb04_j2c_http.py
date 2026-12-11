"""J2-C HTTP synthetic contract; positive identities overridden, actual RBAC/license.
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

PATH="/api/intelligence/briefing-cb04-lab"
DEBTS="/api/intelligence/briefing-cb04-debts"
AGENDA="/api/intelligence/briefing-cb04"
MASTER="CROWN_BOT_CB04_READONLY_ENABLED"
FLAG="CROWN_BOT_CB04_LAB_READONLY_ENABLED"
DEBT_FLAG="CROWN_BOT_CB04_DEBTS_READONLY_ENABLED"
NOW=datetime(2026,12,9,12,tzinfo=ZoneInfo("Africa/Casablanca"))
DAY=NOW.replace(tzinfo=None,hour=0)
KEYS=("agenda","patients")
FIELDS={"date","as_of","source","total_open_jobs","status_counts","unassigned_open_jobs","remake_open_jobs"}
S=m.LabJobStatus
A={"PRESCRIPTION":1,"SENT":1,"IN_PROGRESS":1,"TRY_IN":1,"READY":1}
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
    tables={x.__table__ for x in (m.User,m.Patient,m.Appointment,m.Acte,m.Payment,m.Lab,m.LabJob)}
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
        full=dict.fromkeys((*KEYS,"accounting"),True)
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
        ins(db,m.Patient,id=104,employer_id=1,nom="SYNTHETIC_PRIVATE",
            prenom="Fixture",date_naissance=DAY,sexe="F",deleted_at=DAY)
        ins(db,m.Acte,id=4,patient_id=104,praticien_id=1,type_acte=m.ActeType.SOIN,
            montant=100,libelle="SYNTHETIC_PRIVATE")
        for i,owner in [(1,1),(2,2),(3,None)]:
            ins(db,m.Lab,id=i,employer_id=owner,name=f"SYNTHETIC_PRIVATE-{i}")
        for i,pid,act,lab_id,status,remake in [
            (1,101,1,None,S.PRESCRIPTION,False),(2,101,1,1,S.SENT,True),
            (3,101,1,1,S.IN_PROGRESS,False),(4,103,2,1,S.TRY_IN,True),
            (5,103,2,1,S.READY,False),(6,101,1,1,S.DELIVERED,True),
            (7,104,4,1,S.SENT,True),(8,201,3,2,S.READY,False)]:
            ins(db,m.LabJob,id=i,patient_id=pid,act_id=act,lab_id=lab_id,
                status=status,is_remake=remake,deadline=DAY-timedelta(days=2),
                material="SYNTHETIC_PRIVATE",type="SYNTHETIC_PRIVATE",notes="SYNTHETIC_PRIVATE")
        db.commit()
        app=FastAPI()
        app.include_router(route.router,prefix="/api/intelligence")
        app.dependency_overrides[database.get_db]=lambda:db
        def identify(i):
            app.dependency_overrides[get_current_user]=lambda:db.get(m.User,i)
        monkeypatch.setenv(MASTER,"1")
        monkeypatch.setenv(FLAG,"1")
        monkeypatch.setenv(DEBT_FLAG,"1")
        monkeypatch.setattr(route,"cabinet_now",lambda:NOW)
        with TestClient(app) as client:
            yield client,identify,db,sql
    engine.dispose()

def no_business_reads(sql):
    assert not any(any(k in s.lower() for k in ("lab_jobs","labs","actes","patients"))
                   for s in sql)


def snapshot(db):
    return tuple(tuple(tuple(r) for r in db.execute(select(t.__table__).order_by(t.id)))
                 for t in (m.User,m.Patient,m.Appointment,m.Acte,m.Payment,m.Lab,m.LabJob))


def payload(r,counts,unassigned,remakes):
    assert r.status_code==200
    assert r.headers["cache-control"]=="no-store"
    assert set(r.json())==FIELDS
    assert r.json()==dict(date=NOW.date().isoformat(),as_of=NOW.isoformat(),
        source="lab_jobs",total_open_jobs=sum(counts.values()),status_counts=counts,
        unassigned_open_jobs=unassigned,remake_open_jobs=remakes)
    assert "SYNTHETIC_PRIVATE" not in r.text


def neutral(r):
    assert r.status_code==503 and r.json()=={"detail":"Briefing indisponible."}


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


@pytest.mark.parametrize("bits",list(product((False,True),repeat=2)))
def test_all_permission_combinations(lab,bits):
    c,identify,db,sql=lab
    db.get(m.User,11).permissions=dict(zip(KEYS,bits),accounting=False)
    db.commit()
    identify(11)
    sql.clear()
    r=c.get(PATH)
    if all(bits):
        payload(r,A,1,2)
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


def test_lab_off_independent(lab,monkeypatch):
    c,identify,_,_=lab
    identify(11)
    monkeypatch.delenv(FLAG,raising=False)
    assert c.get(PATH).status_code==404
    assert c.get(AGENDA).status_code==200
    assert c.get(DEBTS).status_code==200


def test_finance_off_independent(lab,monkeypatch):
    c,identify,_,_=lab
    identify(11)
    monkeypatch.delenv(DEBT_FLAG,raising=False)
    assert c.get(DEBTS).status_code==404
    payload(c.get(PATH),A,1,2)


def test_unlicensed_employer(lab):
    c,identify,_,sql=lab
    identify(31)
    sql.clear()
    assert c.get(PATH).status_code==403
    no_business_reads(sql)


def test_other_tenant(lab):
    c,identify,_,_=lab
    identify(21)
    payload(c.get(PATH),{"READY":1},0,0)


def test_empty_cabinet(lab):
    c,identify,_,_=lab
    identify(41)
    payload(c.get(PATH),{},0,0)


def test_repeat_read_no_mutation(lab):
    c,identify,db,sql=lab
    identify(11)
    before=snapshot(db)
    sql.clear()
    payload(c.get(PATH),A,1,2)
    payload(c.get(PATH),A,1,2)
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


@pytest.mark.parametrize("change",[{"lab_id":2},{"lab_id":3},{"act_id":3},{"act_id":2}])
def test_inconsistent_relation_neutral(lab,change):
    c,identify,db,_=lab
    identify(11)
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id==2).values(**change))
    db.commit()
    before=snapshot(db)
    neutral(c.get(PATH))
    assert snapshot(db)==before


def test_db_error_neutral(lab):
    c,identify,db,_=lab
    identify(11)
    def fail(_conn,_cursor,sql,*_):
        if "lab_jobs" in sql.lower():
            raise OperationalError("SYNTHETIC_PRIVATE",{},RuntimeError("unavailable"))
    conn=db.connection()
    event.listen(conn,"before_cursor_execute",fail)
    try:
        neutral(c.get(PATH))
    finally:
        event.remove(conn,"before_cursor_execute",fail)


def test_bad_timezone(lab,monkeypatch):
    c,identify,_,sql=lab
    identify(11)
    monkeypatch.setattr(route,"cabinet_now",REAL_CLOCK)
    monkeypatch.setattr(route.settings,"CROWN_BOT_CABINET_TIMEZONE","Invalid/Synthetic")
    sql.clear()
    neutral(c.get(PATH))
    no_business_reads(sql)


@pytest.mark.parametrize("extra",[
    {"patient_id":101},{"overdue_jobs":1},{"total_open_jobs":"5"},
    {"total_open_jobs":6},{"unassigned_open_jobs":6},{"remake_open_jobs":-1},
    {"status_counts":{"DELIVERED":5}},{"status_counts":dict(A,UNKNOWN=1)},
    {"status_counts":dict(A,READY=0)},{"status_counts":dict(A,READY=True)},
    {"date":"SYNTHETIC_PRIVATE"},{"as_of":"SYNTHETIC_PRIVATE"},
])
def test_output_validation_rejects_bad_service_result(lab,monkeypatch,extra):
    c,identify,_,_=lab
    identify(11)
    actual=route.build_daily_lab
    def bad(*args,**kw):
        return dict(actual(*args,**kw),**extra)
    monkeypatch.setattr(route,"build_daily_lab",bad)
    neutral(c.get(PATH))
