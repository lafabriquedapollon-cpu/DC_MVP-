"""Candidate external-actor audit ledger; no migration or product mount.
Cabinet is context, not actor. Store no token, signature, key or patient data.
"""
from sqlalchemy import Table, Column, Integer, String, DateTime, ForeignKey, insert
from backend.services.pocket_external_store_candidate import metadata,principals
from backend.services.pocket_external_device_candidate import devices,now_utc

external_audit=Table("pocket_external_actor_audit_candidate",metadata,
    Column("id",Integer,primary_key=True),
    Column("principal_id",String(36),ForeignKey(principals.c.id),nullable=False),
    Column("device_id",String(36),ForeignKey(devices.c.id),nullable=False),
    Column("cabinet_id",Integer,nullable=False),
    Column("action",String(48),nullable=False),
    Column("resource_type",String(16),nullable=False),
    Column("resource_id",Integer,nullable=False),
    Column("occurred_at",DateTime,nullable=False))

def stage_external_audit(db,*,principal_id,device_id,cabinet_id,action,resource_id):
    kinds={"ENROLLMENT_COMPLETED":"Lab","SESSION_ISSUED":"Lab","ORDER_READ":"LabJob"}
    if action not in kinds:raise ValueError("invalid external audit action")
    db.execute(insert(external_audit).values(principal_id=principal_id,device_id=device_id,
        cabinet_id=cabinet_id,action=action,resource_type=kinds[action],resource_id=resource_id,occurred_at=now_utc()))
