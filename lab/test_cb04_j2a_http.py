"""Isolated synthetic HTTP/RBAC contract; not workstation/login FUE.
Authenticated personas override identity only; real auth handles absent/bad tokens.
"""
import os
import ast
from pathlib import Path
from datetime import datetime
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
from backend import database, models
from backend.routers.auth import get_current_user
from backend.routers import intelligence_cb04 as route

PATH = "/api/intelligence/briefing-cb04"
FLAG = "CROWN_BOT_CB04_READONLY_ENABLED"
NOW = datetime(2026, 12, 9, 12, tzinfo=ZoneInfo("Africa/Casablanca"))
DAY = NOW.replace(tzinfo=None, hour=9)
FIELDS = {"date", "as_of", "source", "total_appointments", "status_counts"}
REAL_CLOCK = route.cabinet_now


@pytest.fixture
def lab(monkeypatch):
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    tables = [models.User.__table__, models.Patient.__table__,
              models.AgendaResource.__table__, models.Appointment.__table__]
    models.Base.metadata.create_all(engine, tables=tables)
    statements = []
    @event.listens_for(engine, "before_cursor_execute")
    def capture(_conn, _cursor, sql, *_):
        statements.append(sql)
    with Session(engine) as db:
        for i, owner, licensed, perms in [
            (1, None, True, {"agenda": True}),
            (2, None, True, {"agenda": True}),
            (3, None, False, {"agenda": True}),
            (11, 1, False, {"agenda": True, "patients": False}),
            (12, 1, False, {"agenda": False, "accounting": True}),
            (21, 2, False, {"agenda": True, "patients": False}),
            (31, 3, True, {"agenda": True}),
        ]:
            db.execute(tables[0].insert(), dict(id=i, employer_id=owner,
                email=f"synthetic-{i}@example.invalid", hashed_password="not-a-credential",
                role=models.UserRole.SECRETAIRE, is_licensed=licensed, permissions=perms))
        for i, owner in [(101, 1), (201, 2)]:
            db.execute(tables[1].insert(), dict(id=i, employer_id=owner, nom="SYNTHETIC_PRIVATE",
                prenom="Fixture", date_naissance=DAY, sexe="M"))
        for i, owner, patient, status in [
            (1, 1, 101, models.AppointmentStatus.PREVU),
            (2, 1, 101, models.AppointmentStatus.EN_SALLE_ATTENTE),
            (3, 2, 201, models.AppointmentStatus.PREVU),
            (4, 1, 201, models.AppointmentStatus.PREVU),
        ]:
            db.execute(tables[3].insert(), dict(id=i, employer_id=owner, patient_id=patient,
                status=status, datetime_start=DAY, motif="SYNTHETIC_PRIVATE"))
        db.commit()
        app = FastAPI()
        app.include_router(route.router, prefix="/api/intelligence")
        app.dependency_overrides[database.get_db] = lambda: db
        def identify(i):
            app.dependency_overrides[get_current_user] = lambda: db.get(models.User, i)
        monkeypatch.setenv(FLAG, "1")
        monkeypatch.setattr(route, "cabinet_now", lambda: NOW)
        with TestClient(app) as client:
            yield client, identify, db, statements
    engine.dispose()


def no_appointment_reads(statements):
    assert not any("appointments" in sql.lower() for sql in statements)


def test_static_production_wiring():
    root = Path(__file__).resolve().parents[1]
    parent = (root / "backend/routers/intelligence.py").read_text(encoding="utf-8")
    main = (root / "backend/main.py").read_text(encoding="utf-8")
    tree = ast.parse(parent)
    assert any(isinstance(n, ast.ImportFrom) and n.module == "backend.routers.intelligence_cb04"
               and any(a.name == "router" and a.asname == "_cb04_router" for a in n.names)
               for n in tree.body)
    assert "router.include_router(_cb04_router)" in parent
    assert 'app.include_router(intelligence.router, prefix="/api/intelligence"' in main


def test_anonymous_real_auth(lab):
    client, _, _, statements = lab
    statements.clear()
    assert client.get(PATH).status_code == 401
    no_appointment_reads(statements)


def test_invalid_bearer_real_auth(lab):
    client, _, _, statements = lab
    statements.clear()
    assert client.get(PATH, headers={"Authorization": "Bearer invalid.synthetic.token"}).status_code == 401
    no_appointment_reads(statements)


@pytest.mark.parametrize("value", [None, "0", "true", " 1", ""])
def test_disabled_flag(lab, monkeypatch, value):
    client, identify, _, statements = lab
    identify(11)
    if value is None:
        monkeypatch.delenv(FLAG, raising=False)
    else:
        monkeypatch.setenv(FLAG, value)
    statements.clear()
    assert client.get(PATH).status_code == 404
    no_appointment_reads(statements)


def test_agenda_only_and_no_writes(lab):
    client, identify, db, statements = lab
    identify(11)
    before = tuple(db.execute(select(models.Appointment.__table__)).all())
    statements.clear()
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert set(payload) == FIELDS
    assert payload["date"] == NOW.date().isoformat()
    assert datetime.fromisoformat(payload["as_of"]) == NOW
    assert payload["source"] == "appointments"
    assert payload["total_appointments"] == 2
    assert payload["status_counts"] == {"PRÉVU": 1, "EN_S_ATTENTE": 1}
    assert "SYNTHETIC_PRIVATE" not in response.text
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
    assert tuple(db.execute(select(models.Appointment.__table__)).all()) == before


def test_accounting_without_agenda_denied(lab):
    client, identify, _, statements = lab
    identify(12)
    statements.clear()
    assert client.get(PATH).status_code == 403
    no_appointment_reads(statements)


def test_unlicensed_owner_denied_even_if_member_licensed(lab):
    client, identify, _, statements = lab
    identify(31)
    statements.clear()
    assert client.get(PATH).status_code == 403
    no_appointment_reads(statements)


def test_other_cabinet(lab):
    client, identify, _, _ = lab
    identify(21)
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json()["total_appointments"] == 1
    assert response.json()["status_counts"] == {"PRÉVU": 1}


def test_caller_scope_parameters_rejected(lab):
    client, identify, _, statements = lab
    identify(11)
    statements.clear()
    assert client.get(PATH, params={"employer_id": 2, "date": "2026-12-10"}).status_code == 422
    no_appointment_reads(statements)


def test_no_post(lab):
    client, identify, _, statements = lab
    identify(11)
    statements.clear()
    assert client.post(PATH, json={}).status_code == 405
    no_appointment_reads(statements)


def test_database_error_neutral(lab):
    client, identify, db, _ = lab
    identify(11)
    def fail(_conn, _cursor, sql, *_):
        if "appointments" in sql.lower():
            raise OperationalError("SYNTHETIC_PRIVATE", {}, RuntimeError("unavailable"))
    conn = db.connection()
    event.listen(conn, "before_cursor_execute", fail)
    try:
        response = client.get(PATH)
        assert response.status_code == 503
        assert response.json() == {"detail": "Briefing indisponible."}
        assert "SYNTHETIC_PRIVATE" not in response.text
    finally:
        event.remove(conn, "before_cursor_execute", fail)


def test_bad_timezone_fails_closed(lab, monkeypatch):
    client, identify, _, statements = lab
    identify(11)
    monkeypatch.setattr(route, "cabinet_now", REAL_CLOCK)
    monkeypatch.setattr(route.settings, "CROWN_BOT_CABINET_TIMEZONE", "Invalid/Synthetic")
    statements.clear()
    assert client.get(PATH).status_code == 503
    no_appointment_reads(statements)
