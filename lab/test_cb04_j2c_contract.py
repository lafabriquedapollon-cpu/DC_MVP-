"""CB04 J2-C synthetic lab snapshot oracle, real ORM model tables, FK enabled."""
import importlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from backend import models as m

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone(timedelta(hours=1)))
DAY = NOW.replace(tzinfo=None, hour=0)
S = m.LabJobStatus
FIELDS = {"date", "as_of", "source", "total_open_jobs", "status_counts",
          "unassigned_open_jobs", "remake_open_jobs"}
EXPECTED = {"PRESCRIPTION": 1, "SENT": 1, "IN_PROGRESS": 1, "TRY_IN": 1, "READY": 1}


def insert(db, model, **values):
    db.execute(model.__table__.insert().values(**values))


def job(db, i, patient, act, lab, status, remake=False, deadline=DAY):
    insert(db, m.LabJob, id=i, patient_id=patient, act_id=act, lab_id=lab, status=status,
           material="SYNTHETIC_PRIVATE", type="SYNTHETIC_PRIVATE", notes="SYNTHETIC_PRIVATE",
           shade="SYNTHETIC_PRIVATE", tooth_number="11", deadline=deadline, is_remake=remake)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    tables = {x.__table__ for x in (m.User, m.Patient, m.Acte, m.Lab, m.LabJob)}
    while True:
        expanded = tables | {f.column.table for t in tables for f in t.foreign_keys}
        if expanded == tables:
            break
        tables = expanded
    m.Base.metadata.create_all(engine, tables=list(tables))
    with Session(engine) as session:
        for i, owner in [(1,None),(2,None),(3,None),(4,1),(5,2)]:
            insert(session, m.User, id=i, employer_id=owner,
                   email=f"synthetic-{i}@example.invalid", hashed_password="fixture-not-credential")
        for i, owner, deleted in [(11,1,None),(12,1,None),(13,1,DAY),(21,2,None)]:
            insert(session, m.Patient, id=i, employer_id=owner, nom="SYNTHETIC_PRIVATE",
                   prenom="Fixture", date_naissance=DAY, sexe="F", deleted_at=deleted)
        for i, patient, practitioner, deleted in [(1,11,1,None),(2,11,4,DAY),
                (3,12,1,None),(4,13,1,None),(5,21,2,None)]:
            insert(session, m.Acte, id=i, patient_id=patient, praticien_id=practitioner,
                   type_acte=m.ActeType.SOIN, libelle="SYNTHETIC_PRIVATE", montant=100,
                   deleted_at=deleted)
        for i, owner in [(1,1),(2,2),(3,None)]:
            insert(session, m.Lab, id=i, employer_id=owner,
                   name=f"SYNTHETIC_PRIVATE-{i}", notes="SYNTHETIC_PRIVATE")
        job(session, 1, 11, 1, None, S.PRESCRIPTION, deadline=DAY-timedelta(days=2))
        job(session, 2, 11, 1, 1, S.SENT, True)
        job(session, 3, 11, 2, 1, S.IN_PROGRESS, deadline=DAY+timedelta(days=5))
        job(session, 4, 12, 3, 1, S.TRY_IN, True)
        job(session, 5, 12, 3, 1, S.READY)
        job(session, 6, 11, 1, 1, S.DELIVERED, True)
        job(session, 7, 13, 4, 1, S.SENT, True)
        job(session, 8, 21, 5, 2, S.READY)
        session.commit()
        yield session
    engine.dispose()


def candidate(db, owner=1, now=NOW):
    return importlib.import_module("backend.services.bot.daily_lab_cb04").build_daily_lab(
        db, employer_id=owner, now=now)


def expect(result, counts, unassigned, remakes, now=NOW):
    assert set(result) == FIELDS
    assert result["date"] == now.date().isoformat()
    assert datetime.fromisoformat(result["as_of"]) == now
    assert result["source"] == "lab_jobs"
    assert result["status_counts"] == counts
    assert result["total_open_jobs"] == sum(counts.values())
    assert result["unassigned_open_jobs"] == unassigned
    assert result["remake_open_jobs"] == remakes
    assert all(type(result[k]) is int for k in ("total_open_jobs","unassigned_open_jobs","remake_open_jobs"))
    assert all(type(v) is int for v in counts.values())
    assert "SYNTHETIC_PRIVATE" not in repr(result)


def test_fixture_fk_and_canonical_states(db):
    assert db.connection().exec_driver_sql("PRAGMA foreign_key_check").all() == []
    assert {s.value for s in S} == set(EXPECTED) | {"DELIVERED"}
    assert db.get(m.Acte,2).deleted_at is not None
    assert db.get(m.Patient,13).deleted_at is not None


def test_open_snapshot_all_five_states(db):
    expect(candidate(db), EXPECTED, 1, 2)


def test_other_cabinet(db):
    expect(candidate(db,2), {"READY":1}, 0, 0)


def test_empty_cabinet(db):
    expect(candidate(db,3), {}, 0, 0)


def test_accounting_trash_does_not_hide_clinical_job(db):
    db.execute(m.Acte.__table__.update().where(m.Acte.id==1).values(deleted_at=DAY))
    db.commit()
    expect(candidate(db), EXPECTED, 1, 2)


def test_no_deadline_claim_and_no_date_filter(db):
    tomorrow=NOW+timedelta(days=1)
    expect(candidate(db,now=tomorrow), EXPECTED, 1, 2, tomorrow)


@pytest.mark.parametrize("status",list(S))
def test_status_transition(db,status):
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id==1).values(status=status))
    db.commit()
    counts=dict(EXPECTED)
    del counts["PRESCRIPTION"]
    if status != S.DELIVERED:
        counts[status.value]=counts.get(status.value,0)+1
    expect(candidate(db),counts,0 if status==S.DELIVERED else 1,2)


@pytest.mark.parametrize("lab_id",[2,3])
def test_foreign_or_unscoped_lab_refused(db,lab_id):
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id==2).values(lab_id=lab_id))
    db.commit()
    with pytest.raises(ValueError):
        candidate(db)


@pytest.mark.parametrize("act_id",[3,5])
def test_act_other_patient_refused(db,act_id):
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id==2).values(act_id=act_id))
    db.commit()
    with pytest.raises(ValueError):
        candidate(db)


def test_foreign_practitioner_refused(db):
    db.execute(m.Acte.__table__.update().where(m.Acte.id==1).values(praticien_id=5))
    db.commit()
    with pytest.raises(ValueError):
        candidate(db)


def test_unrelated_corruption_does_not_leak_or_block_other_tenant(db):
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id==8).values(lab_id=1))
    db.commit()
    expect(candidate(db),EXPECTED,1,2)
    with pytest.raises(ValueError):
        candidate(db,2)


def test_delivered_and_deleted_patient_not_in_active_scope(db):
    db.execute(m.LabJob.__table__.update().where(m.LabJob.id.in_([6,7])).values(lab_id=2))
    db.commit()
    expect(candidate(db),EXPECTED,1,2)


def test_count_distinct_jobs_not_patients(db):
    job(db,9,11,1,None,S.SENT,True)
    db.commit()
    expect(candidate(db),dict(EXPECTED,SENT=2),2,3)


@pytest.mark.parametrize("owner",[0,-1,True,None])
def test_invalid_owner(db,owner):
    with pytest.raises(ValueError):
        candidate(db,owner)


def test_naive_clock_refused(db):
    with pytest.raises(ValueError):
        candidate(db,now=NOW.replace(tzinfo=None))


def test_single_read_no_implicit_flush_or_mutation(db):
    tables=(m.User,m.Patient,m.Acte,m.Lab,m.LabJob)
    def snapshot():
        return tuple(tuple(tuple(r) for r in db.execute(select(t.__table__).order_by(t.id))) for t in tables)
    before=snapshot()
    sql=[]
    conn=db.connection()
    def observe(_c,_cursor,statement,*_):
        sql.append(statement)
    event.listen(conn,"before_cursor_execute",observe)
    pending=m.Lab(name="SYNTHETIC_PRIVATE",employer_id=1)
    db.add(pending)
    try:
        expect(candidate(db),EXPECTED,1,2)
        assert len(sql)==1 and sql[0].lstrip().upper().startswith("SELECT")
        assert pending in db.new
    finally:
        event.remove(conn,"before_cursor_execute",observe)
        db.expunge(pending)
    assert snapshot()==before
    assert candidate(db)==candidate(db)


def test_database_failure_not_empty(db):
    def unavailable(*_):
        raise OperationalError("synthetic read failure",{},RuntimeError("unavailable"))
    conn=db.connection()
    event.listen(conn,"before_cursor_execute",unavailable)
    try:
        with pytest.raises(OperationalError):
            candidate(db)
    finally:
        event.remove(conn,"before_cursor_execute",unavailable)
