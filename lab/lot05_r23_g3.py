"""G3 agenda/Pocket: historical records, no publication, reminders or sends."""
import json
from datetime import datetime,timedelta
from lab.lot05_r23_ef import need,mark
from lab.lot05_r22_iam import uid
from lab.lot05_r23_extensions import check_queries,negative_cases
TABLES=tuple(sorted("""
agenda_exceptions agenda_resources appointments practitioner_agenda_exceptions
practitioner_agenda_settings patient_companion_agenda_slots patient_companion_appointment_refs
patient_companion_practitioner_refs patient_companion_questionnaire_definitions
patient_companion_questionnaire_assignments patient_companion_questionnaire_submissions
patient_companion_messages patient_companion_notification_preferences
""".split()))
DEPS={"patient_companion_identities","patient_companion_accesses"}
SEMANTIC=("AGENDA_REFERENCE_READ","QUESTIONNAIRE_READ","MESSAGE_READ","AGENDA_NEGATIVES",
          "AGENDA_RELATIONS","AGENDA_NEGATIVE_ROLLBACK","QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")

def seed(db):
    from backend import models
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    from backend.routers.patient_companion_common import LOCAL_BRIDGE_PROVIDER
    from backend.routers.patient_companion_questionnaires import QuestionnaireQuestion
    from backend.schemas.agenda import PractitionerWeeklySchedule
    now=datetime(2026,1,2,12)
    past=now-timedelta(days=1)
    schedule=PractitionerWeeklySchedule.model_validate({d:{"intervals":[{"start":"09:00","end":"12:00"}]} for d in
       ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")}).model_dump_json()
    owners=[]
    def insert(table,**v):
        db.execute(models.Base.metadata.tables[table].insert().values(**v))
    for i in (1,2):
        owner=_make_user(db,f"r23-agenda-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R23-AGENDA-{i}")
        t,p=owner.id,patient.id
        tag=f"SYNTHETIC-{i}"
        d={"tenant":t,"patient":p,"row":i,"tag":tag,"appointment_ref":uid(),"slot":uid()}
        owners.append(d)
        insert("agenda_resources",id=i,employer_id=t,name=tag,resource_type="CHAIR",is_active=False,created_at=past,updated_at=now)
        insert("agenda_exceptions",id=i,employer_id=t,start_date=now,end_date=now+timedelta(hours=1),reason=tag,is_holiday=False,created_at=past)
        insert("practitioner_agenda_settings",id=i,employer_id=t,practitioner_id=t,weekly_schedule_json=schedule,updated_at=now)
        insert("practitioner_agenda_exceptions",id=i,employer_id=t,practitioner_id=t,start_date=now,end_date=now+timedelta(hours=1),reason=tag,created_at=past)
        insert("appointments",id=i,employer_id=t,patient_id=p,resource_id=i,datetime_start=now,duration_minutes=30,
               status=models.AppointmentStatus.ANNULE,scheduling_type=models.SchedulingType.EXACT_TIME,reminder_sent=False,created_at=past)
        insert("patient_companion_identities",id=i,provider=LOCAL_BRIDGE_PROVIDER,subject="synthetic:"+uid(),created_at=past,revoked_at=now)
        insert("patient_companion_accesses",id=i,public_id=uid(),identity_id=i,employer_id=t,patient_id=p,relationship_type="SELF",created_at=past,revoked_at=now)
        insert("patient_companion_appointment_refs",id=i,public_id=d["appointment_ref"],employer_id=t,patient_id=p,appointment_id=i,created_at=past)
        insert("patient_companion_practitioner_refs",id=i,public_id=uid(),employer_id=t,practitioner_id=t,created_at=past,revoked_at=now)
        insert("patient_companion_agenda_slots",id=i,public_id=d["slot"],employer_id=t,practitioner_id=t,resource_id=i,
               datetime_start=now,duration_minutes=30,created_at=past,expires_at=past+timedelta(minutes=15),revoked_at=now)
        q=QuestionnaireQuestion(id="synthetic",label=tag,type="yes_no",required=True).model_dump()
        insert("patient_companion_questionnaire_definitions",id=i,public_id=uid(),employer_id=t,lineage_key=uid(),version=1,title=tag,
               questions_json=json.dumps([q]),status="RETIRED",created_at=past,published_at=past,retired_at=now)
        insert("patient_companion_questionnaire_assignments",id=i,public_id=uid(),employer_id=t,patient_id=p,questionnaire_id=i,
               created_by_user_id=t,status="SUBMITTED",assigned_at=past,expires_at=now+timedelta(days=1))
        insert("patient_companion_questionnaire_submissions",id=i,public_id=uid(),assignment_id=i,access_id=i,employer_id=t,patient_id=p,
               questionnaire_id=i,answers_json=json.dumps({"synthetic":bool(i%2)}),status="PENDING_REVIEW",submitted_at=now)
        insert("patient_companion_messages",id=i,public_id=uid(),access_id=i,employer_id=t,patient_id=p,client_message_id=uid(),
               sender_kind="PATIENT",body=tag,created_at=past)
        insert("patient_companion_notification_preferences",id=i,access_id=i,employer_id=t,patient_id=p,
               appointments=False,documents=False,questionnaires=False,consents=False,created_at=past,updated_at=now)
    db.commit()
    return owners

def relations(c):
    check_queries(c,{
       "APPOINTMENT_SCOPE":"SELECT 1 FROM appointments a JOIN patients p ON a.patient_id=p.id JOIN agenda_resources r ON a.resource_id=r.id WHERE a.employer_id<>p.employer_id OR a.employer_id<>r.employer_id OR a.duration_minutes<=0 OR a.reminder_sent<>0",
       "EXCEPTION_TIME":"SELECT 1 FROM agenda_exceptions WHERE end_date<=start_date UNION ALL SELECT 1 FROM practitioner_agenda_exceptions WHERE end_date<=start_date",
       "REF_SCOPE":"SELECT 1 FROM patient_companion_appointment_refs r JOIN appointments a ON r.appointment_id=a.id WHERE r.employer_id<>a.employer_id OR r.patient_id<>a.patient_id",
       "SLOT_SCOPE":"SELECT 1 FROM patient_companion_agenda_slots s JOIN agenda_resources r ON s.resource_id=r.id WHERE s.employer_id<>r.employer_id OR s.duration_minutes<=0 OR s.revoked_at IS NULL OR s.expires_at<=s.created_at",
       "ASSIGN_SCOPE":"SELECT 1 FROM patient_companion_questionnaire_assignments a JOIN patient_companion_questionnaire_definitions q ON a.questionnaire_id=q.id JOIN patients p ON a.patient_id=p.id WHERE a.employer_id<>q.employer_id OR a.employer_id<>p.employer_id",
       "SUBMISSION_SCOPE":"SELECT 1 FROM patient_companion_questionnaire_submissions s JOIN patient_companion_questionnaire_assignments a ON s.assignment_id=a.id JOIN patient_companion_accesses x ON s.access_id=x.id WHERE s.employer_id<>a.employer_id OR s.patient_id<>a.patient_id OR s.questionnaire_id<>a.questionnaire_id OR s.employer_id<>x.employer_id OR s.patient_id<>x.patient_id OR s.submitted_at<a.assigned_at OR s.status<>'PENDING_REVIEW'",
       "MESSAGE_SCOPE":"SELECT 1 FROM patient_companion_messages m JOIN patient_companion_accesses a ON m.access_id=a.id WHERE m.employer_id<>a.employer_id OR m.patient_id<>a.patient_id",
       "NOTIFY_SCOPE":"SELECT 1 FROM patient_companion_notification_preferences n JOIN patient_companion_accesses a ON n.access_id=a.id WHERE n.employer_id<>a.employer_id OR n.patient_id<>a.patient_id OR n.appointments<>0 OR n.documents<>0 OR n.questionnaires<>0 OR n.consents<>0",
       "ACCESS_REVOKED":"SELECT 1 FROM patient_companion_accesses WHERE revoked_at IS NULL UNION ALL SELECT 1 FROM patient_companion_identities WHERE revoked_at IS NULL",
    })

def consumer_checks(db,owners):
    from backend.models_patient_companion import PatientCompanionAccess,PatientCompanionQuestionnaireDefinition,PatientCompanionQuestionnaireSubmission
    from backend.services.patient_companion_agenda import _appointment_for_ref,_slot_for_ref
    from backend.services.patient_companion_messages import recent_messages
    from backend.routers.patient_companion_questionnaires import _validate_answers
    from backend.models_agenda_a3 import PractitionerAgendaSettings
    from backend.routers.agenda_settings import _parse_practitioner_schedule
    from fastapi import HTTPException
    for d,other in ((owners[0],owners[1]),(owners[1],owners[0])):
        i=d["row"]
        access=db.get(PatientCompanionAccess,i)
        appointment=_appointment_for_ref(db,access,d["appointment_ref"])
        need(appointment is not None and appointment.id==i and appointment.patient_id==d["patient"],"G3_REF")
        need(_appointment_for_ref(db,access,other["appointment_ref"]) is None and _slot_for_ref(db,access,d["slot"]) is None,"G3_CROSS_OR_REVOKED")
        settings=db.get(PractitionerAgendaSettings,i)
        need(_parse_practitioner_schedule(settings.weekly_schedule_json).monday.intervals[0].end=="12:00","G3_SCHEDULE")
        definition=db.get(PatientCompanionQuestionnaireDefinition,i)
        submission=db.get(PatientCompanionQuestionnaireSubmission,i)
        need(_validate_answers(definition,json.loads(submission.answers_json))=={"synthetic":bool(i%2)},"G3_ANSWERS")
        for bad in ({},{"synthetic":"yes"},{"unknown":True}):
            try:
                _validate_answers(definition,bad)
            except HTTPException as exc:
                need(exc.status_code==422,"G3_ANSWER_REJECTION")
            else:
                raise AssertionError("R23_G3_INVALID_ANSWER_ACCEPTED")
        rows=recent_messages(db,access)
        need(len(rows)==1 and rows[0].body==d["tag"] and rows[0].patient_id==d["patient"],"G3_MESSAGE")
    for label in ("AGENDA_REFERENCE_READ","QUESTIONNAIRE_READ","MESSAGE_READ","AGENDA_NEGATIVES"):
        mark(label)

def negative_scope(root,restored,key,owners):
    negative_cases(root,restored,key,relations,(
       ("UPDATE appointments SET resource_id=2 WHERE id=1",(),"APPOINTMENT_SCOPE"),
       ("UPDATE agenda_exceptions SET end_date=start_date WHERE id=1",(),"EXCEPTION_TIME"),
       ("UPDATE patient_companion_appointment_refs SET appointment_id=2 WHERE id=1",(),"REF_SCOPE"),
       ("UPDATE patient_companion_agenda_slots SET revoked_at=NULL WHERE id=1",(),"SLOT_SCOPE"),
       ("UPDATE patient_companion_questionnaire_submissions SET access_id=2 WHERE id=1",(),"SUBMISSION_SCOPE"),
       ("UPDATE patient_companion_messages SET access_id=2 WHERE id=1",(),"MESSAGE_SCOPE"),
       ("UPDATE patient_companion_notification_preferences SET appointments=1 WHERE id=1",(),"NOTIFY_SCOPE"),
    ),"AGENDA_NEGATIVE_ROLLBACK")
