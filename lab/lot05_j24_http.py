"""J2.4 qualification of existing product routes; isolated synthetic LAB only."""
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
import os
import secrets
import sqlite3
from contextlib import closing
import sqlalchemy as sa
from backend import database, models
from backend.main import app
from backend.config import settings
from backend.core.runtime_safety import assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
from backend.security import create_access_token
from backend.routers.workstation_mode import WORKSTATION_COOKIE
from backend.services.signup_email_otp_rehearsal import desktop_claims
from backend.services.legacy_migration_synthetic_file_v15 import MAX_FIXTURE_BYTES
from backend.scripts.ci_v15_lot04_j4_http import server, headers
from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user, _make_station, _make_patient

PREFIX = "/api/migration"
MEDIA = Path(os.environ["MEDIA_ROOT"])

def mark(name):
    print("J24_" + name + "_PASS", flush=True)

def check(response, code, label):
    assert response.status_code == code, (label,response.status_code,code)
    return response

def clinical_snapshot():
    # All rows in these tables are isolated synthetic fixtures. No row is printed.
    with database.engine.connect() as c:
        result = {}
        for name in ("users","patients","appointments","agenda_resources","alembic_version"):
            table = sa.Table(name,sa.MetaData(),autoload_with=c)
            result[name] = sorted(repr(tuple(row)) for row in c.execute(sa.select(table)))
        result["media"] = sorted((p.relative_to(MEDIA).as_posix(),sha256(p.read_bytes()).hexdigest())
                                 for p in MEDIA.rglob("*") if p.is_file())
        return result

def seed():
    password = secrets.token_urlsafe(24)
    with database.SessionLocal() as db:
        owner = _make_user(db,"j24-owner@example.com")
        other = _make_user(db,"j24-other@example.com")
        staff = _make_user(db,"j24-staff@example.com",owner.id)
        restricted = _make_user(db,"j24-restricted@example.com",owner.id)
        staff.permissions = {"settings":True}
        restricted.permissions = {"settings":False}
        for user in (owner,other,staff,restricted):
            user.hashed_password = database.pwd_context.hash(password)
        for user in (owner,other):
            db.add(models.CabinetConfig(owner_id=user.id,is_initialized=True,
                nom_cabinet="J24 SYNTHETIC",nom_praticien="J24 SYNTHETIC"))
            _make_patient(db,user.id,"J24-SYNTHETIC")
        stations = {}
        for user in (owner,other):
            raw = secrets.token_urlsafe(32)
            station = _make_station(db,user.id,"J24")
            station.token_hash = sha256(raw.encode()).hexdigest()
            stations[user.email] = raw
        db.commit()
        expired = create_access_token(desktop_claims(db,owner),timedelta(seconds=-60))
        return password,stations,expired

def main():
    lab = Path(os.environ["DC_LAB_ROOT"]).resolve(strict=True)
    assert os.environ.get("GITHUB_ACTIONS")=="true"
    assert lab.parent == Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    assert settings.ENVIRONMENT=="e2e_install_rehearsal"
    assert settings.DATABASE_URL==f"sqlite:///{lab / 'fresh-rehearsal.db'}"
    assert assert_runtime_startup_allowed(settings)==REHEARSAL_MIGRATION_ONLY
    assert database.engine.dialect.driver=="pysqlcipher"
    assert_database_at_current_head(database.engine)
    assert not app.dependency_overrides
    routes = {(method,r.path) for r in app.routes for method in getattr(r,"methods",()) if getattr(r,"path","").startswith(PREFIX)}
    assert routes=={("GET",PREFIX+"/preflight"),("POST",PREFIX+"/synthetic-rehearsal"),
                    ("GET",PREFIX+"/synthetic-fixture"),("POST",PREFIX+"/synthetic-file-dryrun")}
    mark("EXACT_PRODUCT_ROUTES")
    password,stations,expired = seed()
    with server() as client:
        tokens = {}
        for name in ("owner","other","staff","restricted"):
            email = f"j24-{name}@example.com"
            body=check(client.post("/api/auth/login",data={"username":email,"password":password}),200,"login").json()
            tokens[name]=body
            client.cookies.clear()
        mark("REAL_LOGIN")
        owner_station=stations["j24-owner@example.com"]
        foreign_station=stations["j24-other@example.com"]
        owner=headers(tokens["owner"]["access_token"],owner_station)
        other=headers(tokens["other"]["access_token"],foreign_station)
        before=clinical_snapshot()
        for method,path in sorted(routes):
            for label,auth,code in (
                ("unauth",headers(None,owner_station),401),
                ("expired",headers(expired,owner_station),401),
                ("refresh",headers(tokens["owner"]["refresh_token"],owner_station),401),
                ("missing_station",headers(tokens["owner"]["access_token"],None),423),
                ("foreign_station",headers(tokens["owner"]["access_token"],foreign_station),423),
                ("staff_settings",headers(tokens["staff"]["access_token"],owner_station),403),
                ("staff_denied",headers(tokens["restricted"]["access_token"],owner_station),403),
            ):
                check(client.request(method,path,headers=auth),code,label)
        mark("AUTH_STATION_RBAC_ALL_ROUTES")
        for auth in (owner,other):
            pre=check(client.get(PREFIX+"/preflight",headers=auth),200,"preflight").json()
            assert pre["schema_revision_matches"] is True, "CANONICAL_REVISION_MISMATCH"
            assert pre["physical_subset_checked"] is True, "PHYSICAL_SUBSET_MISMATCH"
            assert pre["import_permitted"] is False and pre["full_schema_certified"] is False
            assert pre["dry_run_real_data_available"] is False
            assert pre["target_preview"]["schema_revision"]=="observed-read-only:"+CURRENT_ALEMBIC_HEAD
        mark("OWNER_PREFLIGHT")
        rehearsal=check(client.post(PREFIX+"/synthetic-rehearsal",headers=owner,json={}),200,"rehearsal").json()
        def result(r):
            assert (r["verified_patients"],r["verified_appointments"],r["verified_patient_links"])==(100,200,200)
            assert (r["orphan_appointments"],r["cross_tenant_links"],r["after_rollback_patients"],r["after_rollback_appointments"])==(0,0,0,0)
            assert r["cabinet_rows_written"] is False and r["import_permitted"] is False
        result(rehearsal)
        mark("FIXED_REHEARSAL_ROLLBACK")
        fixture=check(client.get(PREFIX+"/synthetic-fixture",headers=owner),200,"fixture")
        assert fixture.headers["content-type"]=="application/vnd.sqlite3"
        assert "no-store" in fixture.headers["cache-control"]
        assert fixture.content.startswith(b"SQLite format 3\x00")
        file_headers={**owner,"Content-Type":"application/vnd.sqlite3"}
        url=PREFIX+"/synthetic-file-dryrun"
        r=check(client.post(url,headers=file_headers,content=fixture.content),200,"exact fixture").json()
        result(r)
        assert r["source_sha256"]==sha256(fixture.content).hexdigest() and r["source_persisted"] is False
        mark("EXACT_FIXTURE_ROLLBACK")
        altered=bytearray(fixture.content); altered[-1]^=1
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE synthetic_arbitrary(id INTEGER)")
            arbitrary=db.serialize()
        for payload in (bytes(altered),arbitrary,b"not sqlite"):
            check(client.post(url,headers=file_headers,content=payload),422,"modified/arbitrary")
        assert check(client.post(url,headers=file_headers,content=b""),400,"empty").json()["detail"]=="EMPTY_SYNTHETIC_FILE"
        assert check(client.post(url,headers=file_headers,content=iter([b""])),400,"empty chunked").json()["detail"]=="EMPTY_SYNTHETIC_FILE"
        assert check(client.post(url,headers=file_headers,content=b"x"*(MAX_FIXTURE_BYTES+1)),413,"oversize").json()["detail"]=="SYNTHETIC_FILE_TOO_LARGE"
        assert check(client.post(url,headers=file_headers,content=iter([b"x"*MAX_FIXTURE_BYTES,b"x"])),413,"oversize chunked").json()["detail"]=="SYNTHETIC_FILE_TOO_LARGE"
        check(client.post(url,headers={**owner,"Content-Type":"text/plain"},content=fixture.content),415,"media type")
        check(client.post(PREFIX+"/synthetic-rehearsal",headers=owner,json={"tenant_id":99}),400,"forged tenant")
        check(client.post(PREFIX+"/import",headers=owner,json={}),404,"no import endpoint")
        mark("UNTRUSTED_PAYLOADS_DENIED")
        assert clinical_snapshot()==before, "CABINET_STATE_CHANGED"
        mark("CABINET_AND_MEDIA_UNCHANGED")
    database.engine.dispose()

if __name__=="__main__":
    main()
