"""New CB04 J2-B finance oracle; synthetic model-only SQLite, no runtime auth."""
import importlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from backend import models as m
from backend.services.accounting_service import accounting_service

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone(timedelta(hours=1)))
DAY = NOW.replace(tzinfo=None, hour=0)
FIELDS = {"date", "as_of", "source", "eligible_patients", "patients_with_debt",
          "patients_without_billing_basis", "total_known_due"}


def insert(db, model, **values):
    db.execute(model.__table__.insert().values(**values))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    tables = {x.__table__ for x in (m.User, m.Patient, m.Appointment, m.Acte, m.Payment)}
    while True:
        expanded = tables | {f.column.table for t in tables for f in t.foreign_keys}
        if expanded == tables:
            break
        tables = expanded
    m.Base.metadata.create_all(engine, tables=list(tables))
    with Session(engine) as session:
        for i in (1, 2, 3):
            insert(session, m.User, id=i, email=f"synthetic-{i}@example.invalid", hashed_password="fixture-not-credential")
        for i, owner in [(11,1),(12,1),(13,1),(14,1),(15,1),(16,1),(17,1),(21,2)]:
            insert(session, m.Patient, id=i, employer_id=owner, nom="SYNTHETIC_PRIVATE",
                   prenom="Fixture", date_naissance=DAY, sexe="M", deleted_at=DAY if i==16 else None)
        for i, owner, patient, status, day, deleted in [
            (1,1,11,m.AppointmentStatus.PREVU,DAY,None),
            (2,1,11,m.AppointmentStatus.EN_SALLE_ATTENTE,DAY,None),
            (3,1,12,m.AppointmentStatus.PREVU,DAY,None),
            (4,1,13,m.AppointmentStatus.PREVU,DAY,None),
            (5,1,14,m.AppointmentStatus.ANNULE,DAY,None),
            (6,1,15,m.AppointmentStatus.PREVU,DAY+timedelta(days=1),None),
            (7,1,16,m.AppointmentStatus.PREVU,DAY,None),
            (8,1,17,m.AppointmentStatus.PREVU,DAY,DAY),
            (9,2,21,m.AppointmentStatus.PREVU,DAY,None),
            (10,1,21,m.AppointmentStatus.PREVU,DAY,None),
            (11,2,14,m.AppointmentStatus.PREVU,DAY,None),
            (12,1,None,m.AppointmentStatus.PREVU,DAY,None),
        ]:
            insert(session,m.Appointment,id=i,employer_id=owner,patient_id=patient,status=status,
                   datetime_start=day,deleted_at=deleted,patient_name="SYNTHETIC_PRIVATE")
        for i, patient, owner, amount, deleted in [(1,11,1,1000,None),(2,11,1,500,DAY),
                (3,12,1,100,None),(4,14,1,900,None),(5,15,1,800,None),
                (6,16,1,700,None),(7,17,1,600,None),(8,21,2,250,None)]:
            insert(session,m.Acte,id=i,patient_id=patient,praticien_id=owner,type_acte=m.ActeType.SOIN,
                   libelle="SYNTHETIC_PRIVATE",montant=amount,deleted_at=deleted)
        for i, patient, acte, amount, notes in [(1,11,1,200,None),(2,11,2,100,"manual"),
                (3,11,2,50,"Lien Doc ID: 1"),(4,11,1,60,"ANNULÉ — Lien Doc ID: 2"),
                (5,11,None,70,"CORBEILLE — Lien Doc ID: 3"),(6,12,3,150,None),(7,13,None,20,None)]:
            insert(session,m.Payment,id=i,patient_id=patient,acte_id=acte,amount=amount,notes=notes)
        session.commit()
        yield session
    engine.dispose()


def candidate(db, owner=1, now=NOW):
    module=importlib.import_module("backend.services.bot.daily_debts_cb04")
    return module.build_daily_debts(db, employer_id=owner, now=now)


def expect(result, eligible, debtors, unknown, due):
    assert set(result)==FIELDS
    assert result["date"]==NOW.date().isoformat()
    assert datetime.fromisoformat(result["as_of"])==NOW
    assert result["source"]=="active_acts_visible_payments"
    assert [result[k] for k in ("eligible_patients","patients_with_debt","patients_without_billing_basis")]==[eligible,debtors,unknown]
    assert all(type(result[k]) is int for k in ("eligible_patients","patients_with_debt","patients_without_billing_basis"))
    assert result["total_known_due"]==due
    assert "SYNTHETIC_PRIVATE" not in repr(result)


def test_fixture_and_canonical_payment_visibility(db):
    assert db.connection().exec_driver_sql("PRAGMA foreign_key_check").all()==[]
    ids=db.execute(select(m.Payment.id).outerjoin(m.Acte,m.Payment.acte_id==m.Acte.id)
                   .where(accounting_service._visible_payment_filter()).order_by(m.Payment.id)).scalars().all()
    assert ids==[1,2,6,7]


def test_today_deduplicated_known_balance_and_unknown_basis(db):
    expect(candidate(db),3,1,1,700.0)


def test_other_tenant(db):
    expect(candidate(db,2),1,1,0,250.0)


def test_empty_tenant(db):
    expect(candidate(db,3),0,0,0,0.0)


def test_canonical_cent_threshold(db):
    db.execute(m.Acte.__table__.update().where(m.Acte.id==3).values(montant=150.01))
    db.commit()
    expect(candidate(db),3,1,1,700.0)
    db.execute(m.Acte.__table__.update().where(m.Acte.id==3).values(montant=150.02))
    db.commit()
    expect(candidate(db),3,2,1,700.02)


@pytest.mark.parametrize("patient,acte", [(11,8),(11,3)])
def test_inconsistent_link_fails_closed(db,patient,acte):
    insert(db,m.Payment,id=20,patient_id=patient,acte_id=acte,amount=25)
    db.commit()
    with pytest.raises(ValueError):
        candidate(db)


def test_repeat_read_has_no_writes(db):
    tables=(m.User,m.Patient,m.Appointment,m.Acte,m.Payment)
    def snapshot():
        return tuple(tuple(tuple(r) for r in db.execute(select(t.__table__).order_by(t.id))) for t in tables)
    before=snapshot()
    assert candidate(db)==candidate(db)
    assert snapshot()==before


def test_invalid_clock_rejected(db):
    with pytest.raises(ValueError):
        candidate(db,now=NOW.replace(tzinfo=None))


def test_database_failure_not_zero(db):
    def unavailable(*_):
        raise OperationalError("synthetic read failure",{},RuntimeError("unavailable"))
    conn=db.connection()
    event.listen(conn,"before_cursor_execute",unavailable)
    try:
        with pytest.raises(OperationalError):
            candidate(db)
    finally:
        event.remove(conn,"before_cursor_execute",unavailable)


@pytest.mark.parametrize("status", list(m.AppointmentStatus))
def test_appointment_status_scope(db, status):
    # Preserve the existing non-cancelled briefing contract, not a new queue state machine.
    db.execute(m.Appointment.__table__.update().where(m.Appointment.id==5).values(status=status))
    db.commit()
    if status == m.AppointmentStatus.ANNULE:
        expect(candidate(db),3,1,1,700.0)
    else:
        expect(candidate(db),4,2,1,1600.0)


@pytest.mark.parametrize("foreign", [False, True])
def test_practitioner_cabinet(db, foreign):
    insert(db,m.User,id=4,employer_id=2 if foreign else 1,
           email="synthetic-employee@example.invalid",hashed_password="fixture-not-credential")
    db.execute(m.Acte.__table__.update().where(m.Acte.id==1).values(praticien_id=4))
    db.commit()
    if foreign:
        with pytest.raises(ValueError):
            candidate(db)
    else:
        expect(candidate(db),3,1,1,700.0)


@pytest.mark.parametrize("patient", [11,12,21])
def test_document_relation(db, patient):
    insert(db,m.DocumentArchive,id=101,patient_id=patient,document_type=m.DocumentType.NOTE_HONORAIRES,
           filename="synthetic.pdf",original_filename="synthetic.pdf",document_group_id="synthetic-101",
           file_hash="0"*64,file_size=0,file_path="synthetic/absent.pdf")
    db.execute(m.Acte.__table__.update().where(m.Acte.id==1).values(document_archive_id=101))
    db.commit()
    if patient==11:
        expect(candidate(db),3,1,1,700.0)
    else:
        with pytest.raises(ValueError):
            candidate(db)


@pytest.mark.parametrize("plan_patient,plan_act,direct,valid", [
    (11,1,None,True),(11,1,1,True),(11,2,1,False),(21,8,None,False),(12,3,None,False),
])
def test_installment_relation(db, plan_patient, plan_act, direct, valid):
    insert(db,m.InstallmentPlan,id=100,patient_id=plan_patient,acte_id=plan_act,
           title="SYNTHETIC_PRIVATE",total_amount=25)
    insert(db,m.Installment,id=100,plan_id=100,label="SYNTHETIC_PRIVATE",amount=25,due_date=DAY)
    insert(db,m.Payment,id=100,patient_id=11,acte_id=direct,installment_id=100,amount=25)
    db.commit()
    if valid:
        expect(candidate(db),3,1,1,675.0)
    else:
        with pytest.raises(ValueError):
            candidate(db)


@pytest.mark.parametrize("value", [float("inf"),float("-inf")])
def test_nonfinite_amount_refused(db,value):
    db.execute(m.Acte.__table__.update().where(m.Acte.id==1).values(montant=value))
    db.commit()
    with pytest.raises(ValueError):
        candidate(db)


def test_one_statement_and_no_implicit_flush(db):
    statements=[]
    conn=db.connection()
    def observe(_c,_cursor,sql,*_):
        statements.append(sql)
    event.listen(conn,"before_cursor_execute",observe)
    pending=m.Payment(patient_id=11,amount=100)
    db.add(pending)
    try:
        expect(candidate(db),3,1,1,700.0)
        assert len(statements)==1 and statements[0].lstrip().upper().startswith(("WITH","SELECT"))
        assert pending in db.new
    finally:
        event.remove(conn,"before_cursor_execute",observe)
        db.expunge(pending)
