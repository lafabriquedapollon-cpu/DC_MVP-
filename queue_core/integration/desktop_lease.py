"""Opt-in, synthetic DEV-only Desktop Queue composition; no automatic schema or mount.

Process revocation lock -> SQLite IAM write reservation -> Queue transaction.
The reservation serializes durable account, Station and grant changes (including
other SQLite connections); the shared process lock also covers the real
TokenBlacklist's pre-persistence in-memory revocation. Only the single-process
Desktop DEV host is qualified. No production provisioning or migration here.
"""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import os
import time

from jose import JWTError, jwt

from fastapi import HTTPException, Request
from sqlalchemy import Column, ForeignKey, Integer, JSON, MetaData, String, Table, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import QueuePool, StaticPool, SingletonThreadPool

from backend import database, models, security
from backend.config import settings
from backend.routers import auth, workstation_mode
from backend.services.station_print_admin_boundary import (
    StationPrintAdminDenied, require_same_origin_mutation,
)
from queue_core.api.staff import create_staff_router
from queue_core.integration.desktop_authority import DesktopQueueBinding, project_desktop_authority

# Not attached to backend Base: creation is explicitly external to runtime.
grant_metadata = MetaData()
tenants = Table('queue_dev_tenant_binding', grant_metadata,
    Column('owner_id', Integer, ForeignKey(models.User.id), primary_key=True),
    Column('tenant_id', String(36), nullable=False, unique=True))
grants = Table('queue_dev_actor_grant', grant_metadata,
    Column('user_id', Integer, ForeignKey(models.User.id), primary_key=True),
    Column('owner_id', Integer, ForeignKey(tenants.c.owner_id), nullable=False),
    Column('actor_ref', String(64), nullable=False, unique=True),
    Column('role', String(16), nullable=False),
    Column('queue_grants', JSON, nullable=False),
    Column('resource_grants', JSON, nullable=False))


def _deny():
    raise HTTPException(403, 'QUEUE_AUTHORITY_DENIED')


def _tuples(raw, width):
    if type(raw) is not list or any(type(x) is not list or len(x) != width or
                                    any(type(v) is not str for v in x) for x in raw):
        _deny()
    values = frozenset(tuple(x) for x in raw)
    if len(values) != len(raw):
        _deny()
    return values


def _private_root(value):
    root = Path(value)
    try:
        if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
            raise ValueError('QUEUE_DEV_ROOT_REQUIRED')
        marker = root / '.queue-synthetic-only'
        if marker.is_symlink() or not marker.is_file():
            raise ValueError('QUEUE_DEV_ROOT_REQUIRED')
        if os.name == 'posix' and root.stat().st_mode & 0o077:
            raise ValueError('QUEUE_DEV_ROOT_MUST_BE_PRIVATE')
    except OSError:
        raise ValueError('QUEUE_DEV_ROOT_REQUIRED') from None
    return root


def _file(engine, root, *, iam=False):
    """Validate a real, local file. Only the actual IAM engine may be SQLCipher."""
    driver = engine.dialect.driver
    encrypted_iam = False
    if iam and engine is database.engine and driver == 'pysqlcipher' and isinstance(engine.pool, QueuePool):
        try:
            import sqlcipher3
        except ImportError:
            pass
        else:
            encrypted_iam = (engine.dialect.dbapi is sqlcipher3
                             or engine.dialect.dbapi is sqlcipher3.dbapi2)
    if (engine.dialect.name != 'sqlite' or (driver != 'pysqlite' and not encrypted_iam)
            or isinstance(engine.pool, (StaticPool, SingletonThreadPool))):
        raise ValueError('QUEUE_DEV_FILE_SQLITE_REQUIRED')
    url = engine.url
    if (not url.database or url.database == ':memory:' or url.query or url.host or url.port
            or url.username or (encrypted_iam and not url.password)
            or (not encrypted_iam and url.password)):
        raise ValueError('QUEUE_DEV_FILE_SQLITE_REQUIRED')
    path = Path(url.database)
    try:
        if (not path.is_absolute() or path.resolve(strict=True) != path
                or path.is_symlink() or not path.is_file() or not path.is_relative_to(root)):
            raise ValueError('QUEUE_DEV_FILE_SCOPE_INVALID')
    except OSError:
        raise ValueError('QUEUE_DEV_FILE_SCOPE_INVALID') from None
    return path


def _file_identity(path):
    """Reject aliases, missing files and symlink replacements in the private lab."""
    if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('QUEUE_DEV_FILE_SCOPE_INVALID')
    state = path.stat()
    if state.st_nlink != 1:
        raise ValueError('QUEUE_DEV_FILE_SCOPE_INVALID')
    return state.st_dev, state.st_ino


def _verify_iam_connection(conn, path, *, encrypted):
    """Read-only verification on the exact IAM connection, never log its URL/key."""
    rows = conn.exec_driver_sql('PRAGMA database_list').all()
    main = [row[2] for row in rows if row[1] == 'main']
    if main != [str(path)] or any(row[1] not in ('main', 'temp') for row in rows):
        raise ValueError('QUEUE_DEV_IAM_CONNECTION_SCOPE_INVALID')
    if conn.exec_driver_sql('PRAGMA foreign_keys').scalar_one() != 1:
        raise ValueError('QUEUE_DEV_IAM_FOREIGN_KEYS_REQUIRED')
    if encrypted:
        cipher_version = conn.exec_driver_sql('PRAGMA cipher_version').scalar_one_or_none()
        if not isinstance(cipher_version, str) or not cipher_version.strip():
            raise ValueError('QUEUE_DEV_IAM_ENCRYPTION_REQUIRED')
        # A cipher-capable driver alone is insufficient: the real file must be
        # readable with the actual configured key, and must not be plaintext.
        conn.exec_driver_sql('SELECT count(*) FROM sqlite_master').scalar_one()
        with path.open('rb') as stream:
            header = stream.read(16)
        if len(header) != 16 or header == b'SQLite format 3\x00':
            raise ValueError('QUEUE_DEV_IAM_ENCRYPTION_REQUIRED')


def _check_iam_engine(engine, path):
    try:
        with engine.connect() as conn:
            _verify_iam_connection(conn, path, encrypted=engine.dialect.driver == 'pysqlcipher')
    except (SQLAlchemyError, OSError):
        # Do not include driver URLs, SQLCipher keys or SQL parameters.
        raise ValueError('QUEUE_DEV_IAM_CONNECTION_UNAVAILABLE') from None


# Same-origin packaged Desktop, not the cross-origin Vite/LAN development server.
DESKTOP_DEV_ORIGINS = frozenset({'http://127.0.0.1:8005', 'https://127.0.0.1:8005'})


def _request_token(request: Request, expected_origin: str | None) -> tuple[str, str | None]:
    """Bind exact credential to real IAM; reject ambiguous browser credentials."""
    headers = request.headers.getlist('authorization')
    bearer = headers[0].split() if len(headers) == 1 else []
    valid_bearer = len(bearer) == 2 and bearer[0].lower() == 'bearer'
    if expected_origin is None:
        # Preserve R4B.2 bearer-only harness contract.
        if 'access_token' in request.cookies:
            raise HTTPException(403, 'QUEUE_COOKIE_AUTH_NOT_QUALIFIED')
        if not valid_bearer:
            raise HTTPException(401, 'QUEUE_AUTH_REQUIRED')
        return bearer[1], bearer[1]

    # Starlette's cookie parser is last-wins. Count security-sensitive names
    # before accessing it, with the same semicolon/key whitespace semantics.
    sensitive = {'access_token', workstation_mode.WORKSTATION_COOKIE,
                 workstation_mode.ESCAPE_COOKIE}
    names = [chunk.split('=', 1)[0].strip()
             for header in request.headers.getlist('cookie')
             for chunk in header.split(';') if '=' in chunk]
    if any(names.count(name) > 1 for name in sensitive):
        raise HTTPException(403, 'QUEUE_AMBIGUOUS_CREDENTIALS')
    has_cookie = 'access_token' in request.cookies
    if len(headers) > 1 or (has_cookie and headers):
        raise HTTPException(403, 'QUEUE_AMBIGUOUS_CREDENTIALS')
    if (has_cookie and not request.cookies['access_token']) or (not has_cookie and not valid_bearer):
        raise HTTPException(401, 'QUEUE_AUTH_REQUIRED')
    origins = request.headers.getlist('origin')
    sites = request.headers.getlist('sec-fetch-site')
    # Expected origin is fixed by the host, never derived from request Host,
    # forwarded headers, the CORS allowlist or a client-supplied configuration.
    if (request.headers.getlist('host') != [expected_origin.split('://', 1)[1]]
            or f'{request.url.scheme}://{request.url.netloc}' != expected_origin
            or len(origins) > 1 or len(sites) > 1
            or (origins and origins[0] != expected_origin)):
        raise HTTPException(403, 'QUEUE_ORIGIN_DENIED')
    try:
        require_same_origin_mutation(expected_base=expected_origin,
            origin=origins[0] if origins else None,
            fetch_site=sites[0] if sites else None,
            has_auth_cookie=has_cookie, has_bearer_token=valid_bearer)
    except StationPrintAdminDenied:
        raise HTTPException(403, 'QUEUE_ORIGIN_DENIED') from None
    return (request.cookies['access_token'], None) if has_cookie else (bearer[1], bearer[1])


def create_desktop_queue_router(queue_engine, *, synthetic_root: Path,
                                enabled: bool = False, clock=None,
                                expected_origin: str | None = None):
    """Explicit test-host mount, OFF by default; optional exact local origin.

    The caller supplies a pre-provisioned synthetic IAM grant schema and Queue
    database. Never auto-create or migrate a table on a request. No fallback to
    has_permission. SQLCipher IAM is permitted only in the isolated synthetic host.
    A separate release gate is required for native Windows, encrypted Queue
    persistence and multi-process deployment. Cookie access requires the
    explicit same-origin local Desktop boundary.
    """
    if enabled is not True or settings.ENVIRONMENT.lower() != 'test' or database.ENVIRONMENT != 'test':
        raise ValueError('QUEUE_DEV_ONLY')
    if expected_origin is not None and expected_origin not in DESKTOP_DEV_ORIGINS:
        raise ValueError('QUEUE_DEV_ORIGIN_REQUIRED')
    root = _private_root(synthetic_root)
    iam_engine = database.engine
    iam_path, queue_path = _file(iam_engine, root, iam=True), _file(queue_engine, root)
    if os.path.samefile(iam_path, queue_path):
        raise ValueError('QUEUE_DATABASE_MUST_BE_SEPARATE')
    iam_identity, queue_identity = _file_identity(iam_path), _file_identity(queue_path)
    encrypted = iam_engine.dialect.driver == 'pysqlcipher'
    _check_iam_engine(iam_engine, iam_path)

    def check_files():
        try:
            if (database.engine is not iam_engine or _private_root(root) != root
                    or _file_identity(iam_path) != iam_identity
                    or _file_identity(queue_path) != queue_identity):
                raise ValueError('QUEUE_DEV_FILE_SCOPE_INVALID')
        except (OSError, ValueError):
            raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE') from None
    active = ContextVar('queue_authority_commit_check', default=None)

    def before_commit():
        check = active.get()
        if check is None:
            raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE')
        check()

    @contextmanager
    def lease(request: Request):
        credential, bearer_token = _request_token(request, expected_origin)
        if not security.desktop_revocation_lock.acquire(timeout=5):
            raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE')
        try:
            check_files()
            with database.SessionLocal() as db:
                # Reserve IAM writer BEFORE any authority read. ORM reads use
                # this exact connection. All authorization data stays stable
                # until Queue commit, including direct SQL grant revocation.
                iam_connection = db.connection()
                if iam_connection.engine is not iam_engine:
                    raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE')
                iam_connection.exec_driver_sql('BEGIN IMMEDIATE')
                try:
                    _verify_iam_connection(iam_connection, iam_path, encrypted=encrypted)
                except (OSError, ValueError):
                    raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE') from None
                def reserved():
                    check_files()
                    if (not db.in_transaction() or db.connection() is not iam_connection
                            or not iam_connection.connection.driver_connection.in_transaction):
                        raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE')

                def resolve():
                    reserved()
                    # get_current_user is the real async dependency, currently
                    # synchronous DB work with no awaits. Run in this worker,
                    # not the server event loop (logout may wait for our lock).
                    user = asyncio.run(auth.get_current_user(request=request, token_header=bearer_token, db=db))
                    jti = getattr(request.state, 'authenticated_access_jti', None)
                    # Claims are inspected only AFTER real signature/identity validation.
                    # Legacy tokens lacking expiry/JTI are never Queue credentials.
                    try:
                        claims = jwt.get_unverified_claims(credential)
                        exp = claims.get('exp')
                    except JWTError:
                        raise HTTPException(401, 'QUEUE_AUTH_REQUIRED') from None
                    if (not isinstance(jti, str) or not jti or len(jti) > 255
                            or type(exp) is not int or exp <= time.time()):
                        raise HTTPException(401, 'QUEUE_AUTH_REQUIRED')
                    owner_id = user.employer_id if user.employer_id is not None else user.id
                    owner = db.get(models.User, owner_id)
                    row = db.execute(select(grants, tenants.c.tenant_id).join(tenants,
                        grants.c.owner_id == tenants.c.owner_id).where(grants.c.user_id == user.id)).mappings().one_or_none()
                    binding = None if row is None else DesktopQueueBinding(
                        row['user_id'], row['owner_id'], row['tenant_id'], row['actor_ref'], row['role'],
                        _tuples(row['queue_grants'], 2), _tuples(row['resource_grants'], 3))
                    result = project_desktop_authority(user, owner, binding), jti
                    reserved()
                    if exp <= time.time():
                        raise HTTPException(401, 'QUEUE_AUTH_REQUIRED')
                    return result
                identity, jti = resolve()
                def check():
                    # Re-check JWT expiry, real Station access and authority at
                    # the immediate pre-commit boundary while both locks hold.
                    if resolve() != (identity, jti):
                        _deny()
                token = active.set(check)
                try:
                    yield identity
                finally:
                    active.reset(token)
                    db.rollback()  # read-only IAM reservation; no IAM mutation
        except SQLAlchemyError:
            raise HTTPException(503, 'QUEUE_AUTHORITY_UNAVAILABLE') from None
        finally:
            security.desktop_revocation_lock.release()

    return create_staff_router(queue_engine, authority_lease=lease, clock=clock, before_commit=before_commit)
