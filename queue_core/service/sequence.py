"""Candidate durable per-queue high-water mark; provision only on fresh DEV DB.
Existing databases with prior purges require a verified high-water import.
No implicit schema changes or deletion of counter rows.
"""
from sqlalchemy import Table, Column, String, Integer, ForeignKeyConstraint, CheckConstraint, MetaData, select, func
from sqlalchemy.dialects.sqlite import insert
from queue_core.persistence.models import QueueVisitRecord, QueueLine

counter = Table('queue_sequence_counter', MetaData(),
    Column('tenant_id', String(36), primary_key=True),
    Column('queue_id', String(36), primary_key=True),
    Column('last_sequence', Integer, nullable=False),
    ForeignKeyConstraint(['tenant_id','queue_id'], [QueueLine.__table__.c.tenant_id,QueueLine.__table__.c.id], ondelete='RESTRICT'),
    CheckConstraint('last_sequence >= 0'))


def next_sequence(conn, tenant_id, queue_id):
    """Caller owns BEGIN IMMEDIATE; counter and visit changes commit together."""
    v = QueueVisitRecord.__table__
    live_max = conn.execute(select(func.coalesce(func.max(v.c.queue_sequence),0)).where(
        v.c.tenant_id==tenant_id,v.c.queue_id==queue_id)).scalar_one()
    stmt = insert(counter).values(tenant_id=tenant_id,queue_id=queue_id,last_sequence=live_max+1)
    stmt = stmt.on_conflict_do_update(index_elements=['tenant_id','queue_id'],
        set_={'last_sequence':func.max(counter.c.last_sequence,live_max)+1})
    conn.execute(stmt)
    return conn.execute(select(counter.c.last_sequence).where(counter.c.tenant_id==tenant_id,
        counter.c.queue_id==queue_id)).scalar_one()
