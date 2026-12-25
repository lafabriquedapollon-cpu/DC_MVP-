"""R4B.3 explicit, OFF-by-default synthetic Desktop mount; no schema creation.

The main app uses this composition hook, with its existing startup policy and
middleware. Only pre-provisioned local test databases are accepted. No clinical
migration, production provisioning or real feature enablement. SQLCipher IAM
remains synthetic DEV-only.
"""
import os

from sqlalchemy import create_engine, event, inspect

from backend import database
from backend.config import settings
from queue_core.integration.desktop_lease import (
    DESKTOP_DEV_ORIGINS, _file, _private_root, create_desktop_queue_router, grant_metadata,
)
from queue_core.persistence.base import QueueBase
from queue_core.service.sequence import counter

FLAG = 'DC_LOT08_QUEUE_SYNTHETIC_DEV'
ROOT = 'DC_LOT08_QUEUE_SYNTHETIC_ROOT'
ORIGIN = 'DC_LOT08_QUEUE_SYNTHETIC_ORIGIN'
QUEUE_FILENAME = 'queue-synthetic.sqlite'


def mount_desktop_queue_dev(app):
    """Only called on explicit opt-in. Mount `/api/v1/queues` or fail startup."""
    if os.environ.get(FLAG) != 'true':
        return False
    if settings.ENVIRONMENT.lower() != 'test' or database.ENVIRONMENT != 'test':
        raise ValueError('QUEUE_DEV_ONLY')
    origin = os.environ.get(ORIGIN)
    if origin not in DESKTOP_DEV_ORIGINS:
        raise ValueError('QUEUE_DEV_ORIGIN_REQUIRED')
    root = _private_root(os.environ.get(ROOT, ''))
    iam_path = _file(database.engine, root, iam=True)
    path = root / QUEUE_FILENAME
    if path.is_symlink() or not path.is_file() or os.path.samefile(path, iam_path):
        raise ValueError('QUEUE_DEV_PREPROVISIONED_FILE_REQUIRED')
    if getattr(app.state, 'queue_dev_engine', None) is not None:
        raise ValueError('QUEUE_DEV_ALREADY_MOUNTED')
    engine = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread': False})
    @event.listens_for(engine, 'connect')
    def enforce_fk(conn, _):
        conn.execute('PRAGMA foreign_keys=ON')
        if conn.execute('PRAGMA foreign_keys').fetchone() != (1,):
            raise ValueError('QUEUE_DEV_FOREIGN_KEYS_REQUIRED')
    try:
        router = create_desktop_queue_router(engine, synthetic_root=root,
                                             enabled=True, expected_origin=origin)
        # Read-only schema presence gate. No create_all, seed, migration or
        # implicit rights here; fail before the route is exposed.
        if not set(grant_metadata.tables).issubset(inspect(database.engine).get_table_names()):
            raise ValueError('QUEUE_DEV_GRANTS_NOT_PROVISIONED')
        if not (set(QueueBase.metadata.tables) | {counter.name}).issubset(inspect(engine).get_table_names()):
            raise ValueError('QUEUE_DEV_SCHEMA_NOT_PROVISIONED')
        app.include_router(router, prefix='/api')
        app.state.queue_dev_engine = engine
    except BaseException:
        engine.dispose()
        raise
    return True
