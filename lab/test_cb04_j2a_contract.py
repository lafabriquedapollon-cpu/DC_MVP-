"""CB04 J2-A: new synthetic oracle, not historical evidence.
Run explicitly: python -m pytest -q lab/test_cb04_j2a_contract.py
No application startup, credentials, external database or network.
Candidate service is intentionally absent during the test-first pass.
"""
import importlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from backend import models

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone(timedelta(hours=1)))
DAY = NOW.replace(tzinfo=None, hour=0)
FIELDS = {"date", "as_of", "source", "total_appointments", "status_counts"}
STATES = {s.value for s in models.AppointmentStatus}


def appointment(i, owner, patient, status, start, deleted=None):
    return dict(id=i, employer_id=owner, patient_id=patient, status=status,
                datetime_start=start, deleted_at=deleted, motif="SYNTHETIC_PRIVATE",
                notes="SYNTHETIC_PRIVATE")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    @event.listens_for(engine, "connect")
    def foreign_keys(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    tables = [models.User.__table__, models.Patient.__table__,
              models.AgendaResource.__table__, models.Appointment.__table__]
    models.Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        session.execute(tables[0].insert(), [dict(id=i, email=f"synthetic-{i}@example.invalid", hashed_password="not-a-credential") for i in (1, 2, 3)])
        session.execute(tables[1].insert(), [dict(id=i, employer_id=o, nom="SYNTHETIC_PRIVATE", prenom="Fixture", date_naissance=DAY, sexe="M", deleted_at=d) for i, o, d in [(11, 1, None), (21, 2, None), (12, 1, DAY)]])
        s = models.AppointmentStatus
        rows = [appointment(1, 1, 11, s.PREVU, DAY),
                appointment(2, 1, 11, s.PREVU, DAY + timedelta(hours=10)),
                appointment(3, 1, 11, s.EN_SALLE_ATTENTE, DAY + timedelta(hours=11)),
                appointment(4, 1, 11, s.ANNULE, DAY + timedelta(hours=13)),
                appointment(5, 2, 21, s.PREVU, DAY + timedelta(hours=10)),
                appointment(6, 1, 21, s.PREVU, DAY + timedelta(hours=10)),
                appointment(7, 1, 12, s.PREVU, DAY + timedelta(hours=10)),
                appointment(8, 1, 11, s.PREVU, DAY + timedelta(hours=10), DAY),
                appointment(9, 1, 11, s.PREVU, DAY - timedelta(microseconds=1)),
                appointment(10, 1, 11, s.PREVU, DAY + timedelta(days=1)),
                appointment(11, 2, 11, s.PREVU, DAY + timedelta(hours=10))]
        session.execute(tables[3].insert(), rows)
        session.commit()
        yield session
    engine.dispose()


def candidate(db, owner=1, now=NOW):
    module = importlib.import_module("backend.services.bot.daily_briefing_cb04")
    return module.build_daily_briefing(db, employer_id=owner, now=now)


def snapshot(db):
    return tuple(tuple(tuple(row) for row in db.execute(select(t).order_by(t.c.id)))
                 for t in (models.User.__table__, models.Patient.__table__, models.Appointment.__table__))


def assert_payload(result, expected):
    assert set(result) == FIELDS
    assert result["date"] == NOW.date().isoformat()
    assert datetime.fromisoformat(result["as_of"]) == NOW
    assert result["source"] == "appointments"
    counts = result["status_counts"]
    assert set(counts) <= STATES
    assert all(type(n) is int and n >= 0 for n in counts.values())
    assert {k: v for k, v in counts.items() if v} == expected
    assert type(result["total_appointments"]) is int
    assert result["total_appointments"] == sum(expected.values())
    assert "SYNTHETIC_PRIVATE" not in repr(result)


def test_fixture_integrity(db):
    users, patients, appointments = snapshot(db)
    assert (len(users), len(patients), len(appointments)) == (3, 3, 11)
    assert db.connection().exec_driver_sql("PRAGMA foreign_key_check").all() == []
    # Cross-tenant rows 6 and 11 deliberately satisfy independent foreign keys.
    assert db.get(models.Appointment, 6).patient_id == 21
    assert db.get(models.Appointment, 11).patient_id == 11


def test_tenant_a_and_midnight_boundaries(db):
    assert_payload(candidate(db), {"PRÉVU": 2, "EN_S_ATTENTE": 1, "ANNULÉ": 1})


def test_tenant_b_isolation(db):
    assert_payload(candidate(db, 2), {"PRÉVU": 1})


def test_authorized_empty_tenant(db):
    assert_payload(candidate(db, 3), {})


def test_quick_appointment_counted_without_identity(db):
    row = appointment(20, 1, None, models.AppointmentStatus.PREVU, DAY + timedelta(hours=14))
    db.execute(models.Appointment.__table__.insert(), dict(row, patient_name="SYNTHETIC_PRIVATE"))
    db.commit()
    assert_payload(candidate(db), {"PRÉVU": 3, "EN_S_ATTENTE": 1, "ANNULÉ": 1})


def test_repeat_read_without_mutation(db):
    before = snapshot(db)
    a = candidate(db)
    b = candidate(db)
    assert a == b
    assert snapshot(db) == before


def test_local_midnight_not_utc_day(db):
    local_midnight = NOW.replace(hour=0)
    result = candidate(db, now=local_midnight)
    assert result["date"] == local_midnight.date().isoformat()
    assert datetime.fromisoformat(result["as_of"]) == local_midnight
    assert result["total_appointments"] == 4
    assert {k: v for k, v in result["status_counts"].items() if v} == {"PRÉVU": 2, "EN_S_ATTENTE": 1, "ANNULÉ": 1}


def test_all_canonical_statuses(db):
    rows = [appointment(30 + i, 3, None, s, DAY + timedelta(hours=15))
            for i, s in enumerate(models.AppointmentStatus)]
    db.execute(models.Appointment.__table__.insert(), [dict(row, patient_name="SYNTHETIC_PRIVATE") for row in rows])
    db.commit()
    assert_payload(candidate(db, 3), {s.value: 1 for s in models.AppointmentStatus})


def test_database_error_is_not_empty(db):
    from sqlalchemy.exc import OperationalError
    def unavailable(*_):
        raise OperationalError("synthetic read failure", {}, RuntimeError("unavailable"))
    conn = db.connection()
    event.listen(conn, "before_cursor_execute", unavailable)
    try:
        with pytest.raises(OperationalError):
            candidate(db)
    finally:
        event.remove(conn, "before_cursor_execute", unavailable)
