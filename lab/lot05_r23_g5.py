"""G5 inert audit/Bot/licence/print evidence; no execution or device contact."""
import hashlib
from datetime import datetime,timedelta,timezone
from lab.lot05_r23_ef import need,mark
from lab.lot05_r22_iam import uid
from lab.lot05_r23_extensions import check_queries,negative_cases
TABLES=tuple(sorted("""
ai_feedback audit_logs bot_messages bot_pending_actions bot_sessions ghost_memory_logs proactive_alerts
license_history trial_activation_codes station_print_device_evidence station_print_uncertain_reviews
station_print_claim_events station_print_config_audit station_print_config_printers station_print_config_stations
station_print_configurations station_print_held_claims station_print_printer_drafts
""".split()))
DEPS=set()
COUNTS={"station_print_claim_events":4}
SEMANTIC=("BOT_HISTORY_READ","PRINT_BLOCKED_READ","PRINT_DRAFT_UNTRUSTED","PRINT_SCOPE_NEGATIVES",
          "EFFECT_RELATIONS","EFFECT_NEGATIVE_ROLLBACK","QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")

def seed(db):
    from backend import models
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    register_operator_baseline_metadata(models.Base.metadata)
    now=datetime(2026,1,2,12)
    past=now-timedelta(days=1)
    stamp=now.replace(tzinfo=timezone.utc)
    previous=past.replace(tzinfo=timezone.utc)
    owners=[]
    def insert(table,**v):
        db.execute(models.Base.metadata.tables[table].insert().values(**v))
    for i in (1,2):
        owner=_make_user(db,f"r23-effects-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R23-EFFECTS-{i}")
        t,p=owner.id,patient.id
        tag=f"SYNTHETIC-{i}"
        session,action,printer,station=uid(),uid(),"LAB-PRINTER-"+str(i),"LAB-STATION-"+str(i)
        delivery=hashlib.sha256(("delivery-"+tag).encode()).hexdigest()
        evidence=hashlib.sha256(("evidence-"+tag).encode()).hexdigest()
        owners.append({"tenant":t,"patient":p,"row":i,"tag":tag,"session":session,"action":action,"printer":printer,"delivery":delivery})
        insert("ai_feedback",id=i,patient_id=p,employer_id=t,insight_type="SYNTHETIC",insight_content=tag,action="reject",created_at=now)
        insert("audit_logs",id=i,user_id=t,employer_id=t,action="ACCESS_DENIED",resource_type="Synthetic",resource_id=tag,severity="INFO",timestamp=now)
        insert("bot_sessions",id=session,employer_id=t,user_id=t,patient_id=p,title=tag,is_archived=True,created_at=past,updated_at=now)
        insert("bot_messages",id=uid(),session_id=session,sender="user",text=tag,created_at=past)
        insert("bot_pending_actions",id=action,session_id=session,user_id=t,employer_id=t,action_type="SYNTHETIC_UNKNOWN",params_json={},
               status="expired",expires_at=past+timedelta(minutes=30),created_at=past)
        insert("ghost_memory_logs",id=i,patient_id=p,employer_id=t,insight_type="SYNTHETIC",content=tag,context_hash=evidence,is_read=True,created_at=past)
        insert("proactive_alerts",id=i,employer_id=t,patient_id=p,alert_type="SYNTHETIC",title=tag,message=tag,action="",priority=2,
               is_read=True,created_at=past,expires_at=now)
        insert("license_history",id=i,user_id=t,action="SYNTHETIC_HISTORY",duration=0,timestamp=past)
        insert("trial_activation_codes",id=i,code="SYNTHETIC-EXPIRED-"+str(i),email=f"trial-{i}@example.invalid",trial_days=1,expires_at=past,revoked_at=now,created_at=past-timedelta(days=1))
        # Stale allowlist with disabled policy is an intentional historical invalid
        # configuration: the real read consumer must fail closed, not activate.
        insert("station_print_configurations",tenant_id=t,mode="disabled",revision=1,updated_by_user_id=t,updated_at=stamp)
        insert("station_print_config_stations",tenant_id=t,station_id=station)
        insert("station_print_config_printers",tenant_id=t,printer_id=printer)
        insert("station_print_config_audit",tenant_id=t,revision=1,actor_user_id=t,mode="disabled",changed_at=stamp)
        insert("station_print_printer_drafts",tenant_id=t,printer_id=printer,location="reception",station_id=None,revision=1,updated_by=t,updated_at=stamp)
        insert("station_print_held_claims",tenant_id=t,delivery_key=delivery,first_printer_id=printer,state="uncertain",revision=2,created_at=previous,updated_at=stamp)
        insert("station_print_claim_events",tenant_id=t,delivery_key=delivery,revision=1,transition="held_reserved",created_at=previous)
        insert("station_print_claim_events",tenant_id=t,delivery_key=delivery,revision=2,transition="marked_uncertain",created_at=stamp)
        insert("station_print_device_evidence",tenant_id=t,printer_id=printer,evidence_sha256=evidence,recorded_by=t,status="pending_field_verification",recorded_at=stamp)
        insert("station_print_uncertain_reviews",tenant_id=t,delivery_key=delivery,reviewed_by=t,finding="investigating",evidence_sha256=evidence,recorded_at=stamp)
    db.commit()
    return owners

def relations(c):
    check_queries(c,{
       "BOT_SCOPE":"SELECT 1 FROM bot_pending_actions a JOIN bot_sessions s ON a.session_id=s.id WHERE a.employer_id<>s.employer_id OR a.user_id<>s.user_id OR a.status<>'expired' OR a.executed_at IS NOT NULL",
       "BOT_PATIENT":"SELECT 1 FROM bot_sessions s JOIN patients p ON s.patient_id=p.id WHERE s.employer_id<>p.employer_id OR s.is_archived<>1",
       "ALERT_INERT":"SELECT 1 FROM proactive_alerts WHERE is_read<>1 OR expires_at IS NULL OR action<>''",
       "TRIAL_INERT":"SELECT 1 FROM trial_activation_codes WHERE revoked_at IS NULL OR expires_at>=revoked_at",
       "PRINT_DISABLED":"SELECT 1 FROM station_print_configurations WHERE mode<>'disabled'",
       "PRINT_UNCERTAIN":"SELECT 1 FROM station_print_held_claims WHERE state<>'uncertain' OR revision<>2",
       "PRINT_HISTORY":"SELECT 1 FROM station_print_held_claims h WHERE (SELECT count(*) FROM station_print_claim_events e WHERE e.tenant_id=h.tenant_id AND e.delivery_key=h.delivery_key)<>2 OR NOT EXISTS (SELECT 1 FROM station_print_claim_events e WHERE e.tenant_id=h.tenant_id AND e.delivery_key=h.delivery_key AND e.revision=2 AND e.transition='marked_uncertain')",
       "PRINT_EVIDENCE":"SELECT 1 FROM station_print_device_evidence WHERE status<>'pending_field_verification' UNION ALL SELECT 1 FROM station_print_uncertain_reviews WHERE finding<>'investigating'",
    })

def consumer_checks(db,owners):
    from backend import models
    from backend.services.station_document_print_store import load_effective_configuration
    from backend.services.station_print_held_claims_lab import get_claim
    from backend.services.station_print_printer_draft_lab import list_unverified_drafts,unverified_drafts_are_never_trusted
    from backend.services.station_print_attestation_recovery_v15 import inspect_uncertain_reviews,PrintReviewRejected
    engine=db.get_bind()
    for d,other in ((owners[0],owners[1]),(owners[1],owners[0])):
        t=d["tenant"]
        session=db.get(models.BotSession,d["session"])
        action=db.get(models.BotPendingAction,d["action"])
        need(session.is_archived and session.employer_id==t and action.status=="expired" and action.executed_at is None,"G5_BOT")
        policy=load_effective_configuration(engine,tenant_id=t,trusted_stations={},trusted_printers={})
        need(not policy.enabled and policy.reason=="configuration_invalid","G5_PRINT_POLICY")
        claim=get_claim(engine,tenant_id=t,delivery_key=d["delivery"])
        need(claim is not None and claim.state=="uncertain" and claim.revision==2,"G5_CLAIM")
        drafts=list_unverified_drafts(engine,tenant_id=t)
        need(len(drafts)==1 and drafts[0].printer_id==d["printer"] and not drafts[0].enabled and
             not unverified_drafts_are_never_trusted(drafts)[d["printer"]].enabled,"G5_DRAFT")
        need(get_claim(engine,tenant_id=other["tenant"],delivery_key=d["delivery"]) is None,"G5_CROSS_CLAIM")
        reviews=inspect_uncertain_reviews(engine,tenant_id=t,actor_user_id=t,actor_employer_id=None,delivery_key=d["delivery"])
        need(len(reviews)==1 and reviews[0].finding=="investigating","G5_REVIEW")
        try:
            inspect_uncertain_reviews(engine,tenant_id=t,actor_user_id=other["tenant"],actor_employer_id=None,delivery_key=d["delivery"])
        except PrintReviewRejected:
            pass
        else:
            raise AssertionError("R23_G5_REVIEW_SCOPE")
    for label in ("BOT_HISTORY_READ","PRINT_BLOCKED_READ","PRINT_DRAFT_UNTRUSTED","PRINT_SCOPE_NEGATIVES"):
        mark(label)

def negative_scope(root,restored,key,owners):
    a,b=owners
    negative_cases(root,restored,key,relations,(
       ("UPDATE bot_pending_actions SET session_id=? WHERE id=?",(b["session"],a["action"]),"BOT_SCOPE"),
       ("UPDATE proactive_alerts SET is_read=0 WHERE id=1",(),"ALERT_INERT"),
       ("UPDATE trial_activation_codes SET revoked_at=NULL WHERE id=1",(),"TRIAL_INERT"),
       ("UPDATE station_print_configurations SET mode='reception' WHERE tenant_id=?",(a["tenant"],),"PRINT_DISABLED"),
       ("UPDATE station_print_held_claims SET state='held' WHERE tenant_id=?",(a["tenant"],),"PRINT_UNCERTAIN"),
    ),"EFFECT_NEGATIVE_ROLLBACK",protected=(
       ("station_print_config_audit","id"),("station_print_claim_events","event_id"),
       ("station_print_device_evidence","evidence_sha256"),("station_print_uncertain_reviews","review_id"),
    ))
