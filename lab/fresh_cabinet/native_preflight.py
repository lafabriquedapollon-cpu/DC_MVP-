"""Real SQLCipher operator-baseline slice; synthetic schema, never a cabinet."""
from contextlib import closing
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import types

from sqlalchemy import Column, DateTime, ForeignKey, Integer, MetaData, Table, String, create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.pool import NullPool
from sqlcipher3 import dbapi2 as cipher
# Follow the existing source-slice rehearsal approach. Load actual schema files
# without executing backend/__init__.py's unrelated application registrations.
# No DB/model/auth functions are stubbed; this is deliberately not full runtime.
check_root = Path(__file__).resolve().parents[2] / 'backend'
if 'backend' in sys.modules or not (check_root / 'core/sqlite_alembic_baseline.py').is_file():
    raise RuntimeError('SCHEMA_SLICE_ROOT_REFUSED')
namespace = types.ModuleType('backend')
namespace.__path__ = [str(check_root)]
sys.modules['backend'] = namespace
from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
from backend.core.print_audit_ddl import PROTECTED_PRINT_AUDITS


def check(ok, label):
    if not ok:
        raise RuntimeError(label)
    print(label, flush=True)


def engine_for(path, key):
    engine = create_engine(URL.create('sqlite+pysqlcipher', password=key, database=str(path)),
                           module=cipher, poolclass=NullPool, hide_parameters=True)
    @event.listens_for(engine, 'connect')
    def fk(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')
    return engine


def main():
    check(os.name == 'nt' and os.getenv('GITHUB_ACTIONS') == 'true' and
          os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted' and
          os.getenv('GITHUB_REF_NAME') == 'qa/fresh-cabinet-setup-20261223', 'QA_WINDOWS_ONLY')
    check(not any(os.getenv(name) for name in ('DATABASE_URL','SQLCIPHER_KEY_HEX','SECRET_KEY',
          'DIGITALCROWN_USER_DATA_DIR','MEDIA_ROOT')), 'NO_INHERITED_RUNTIME')
    with tempfile.TemporaryDirectory(prefix='dc-fresh-synthetic-', dir=os.environ['RUNNER_TEMP']) as tmp:
        path = Path(tmp) / 'synthetic.db'
        key = secrets.token_hex(32)
        meta = MetaData()
        Table('users', meta, Column('id', Integer, primary_key=True), Column('email', String, unique=True))
        Table('patients', meta, Column('id', Integer, primary_key=True))
        Table('appointments', meta, Column('id', Integer, primary_key=True),
              Column('employer_id', Integer, ForeignKey('users.id')), Column('resource_id', Integer),
              Column('datetime_start', DateTime), Column('duration_minutes', Integer),
              Column('clinical_revision', Integer))
        for name in PROTECTED_PRINT_AUDITS:
            Table(name, meta, Column('id', Integer, primary_key=True))
        engine = engine_for(path, key)
        try:
            check(not path.exists(), 'FRESH_PATH_PASS')
            with engine.begin() as con:
                check(con.dialect.driver == 'pysqlcipher' and bool(con.execute(text('PRAGMA cipher_version')).scalar()), 'SQLCIPHER_DRIVER_PASS')
                check(con.execute(text('PRAGMA foreign_keys')).scalar() == 1, 'FK_ENABLED_PASS')
                check(bootstrap_empty_sqlite_to_head(con, meta, [CURRENT_ALEMBIC_HEAD]), 'EMPTY_BASELINE_PASS')
            assert_database_at_current_head(engine)
            print('SCHEMA_HEAD_READBACK_PASS', flush=True)
            with engine.begin() as con:
                check(con.execute(text('SELECT COUNT(*) FROM patients')).scalar() == 0 and
                      con.execute(text('SELECT COUNT(*) FROM users')).scalar() == 0, 'ZERO_REAL_ROWS_PASS')
                con.execute(text("INSERT INTO users(id,email) VALUES (1,'clinical@example.invalid')"))
                con.execute(text("INSERT INTO appointments(id,employer_id,resource_id,datetime_start,duration_minutes,clinical_revision) VALUES (1,1,1,'2026-01-01 09:00:00',30,1)"))
                con.execute(text('UPDATE appointments SET duration_minutes=45 WHERE id=1'))
                check(con.execute(text('SELECT clinical_revision FROM appointments WHERE id=1')).scalar() == 2, 'REVISION_TRIGGER_PASS')
                for name in PROTECTED_PRINT_AUDITS:
                    con.execute(text(f'INSERT INTO "{name}" (id) VALUES (1)'))
                check(not bootstrap_empty_sqlite_to_head(con, meta, [CURRENT_ALEMBIC_HEAD]), 'NONEMPTY_RESTAMP_DENIED')
            for name in PROTECTED_PRINT_AUDITS:
                for sql in (f'UPDATE "{name}" SET id=2 WHERE id=1',f'DELETE FROM "{name}" WHERE id=1'):
                    try:
                        with engine.begin() as con: con.execute(text(sql))
                    except IntegrityError as exc:
                        if 'DC_PRINT_AUDIT_APPEND_ONLY' not in str(exc.orig): raise
                    else: raise RuntimeError('AUDIT_MUTATION_ACCEPTED')
            print('AUDIT_8_MUTATIONS_DENIED', flush=True)
            with engine.connect() as con:
                check(con.execute(text('PRAGMA integrity_check')).scalar() == 'ok', 'INTEGRITY_PASS')
                check(not con.execute(text('PRAGMA foreign_key_check')).fetchall(), 'FK_INTEGRITY_PASS')
            engine.dispose()
            check(path.read_bytes()[:16] != b'SQLite format 3\x00', 'ENCRYPTED_HEADER_PASS')
            wrong = engine_for(path, secrets.token_hex(32))
            try:
                try:
                    with wrong.connect() as con: con.execute(text('SELECT name FROM sqlite_master')).fetchall()
                except DBAPIError: print('WRONG_KEY_DENIED_PASS', flush=True)
                else: raise RuntimeError('WRONG_KEY_ACCEPTED')
            finally: wrong.dispose()
            with closing(sqlite3.connect(path)) as plain:
                try: plain.execute('SELECT name FROM sqlite_master').fetchall()
                except sqlite3.DatabaseError: print('PLAINTEXT_DRIVER_DENIED_PASS', flush=True)
                else: raise RuntimeError('PLAINTEXT_DRIVER_ACCEPTED')
            assert_database_at_current_head(engine)
            print('CORRECT_KEY_REOPEN_PASS', flush=True)
        finally: engine.dispose()
    print('QA_SYNTHETIC_TEMP_CLEANUP_PASS', flush=True)


if __name__ == '__main__': main()
