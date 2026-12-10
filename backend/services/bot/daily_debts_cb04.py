"""Daily known patient balances, not an overdue-invoice or collection forecast.

Caller must authenticate, authorize and derive employer_id; no route here.
A single SELECT reads the eligible patients and accounting rows coherently.
Only aggregate output leaves the service; identifiers are internal grouping keys.
"""
from datetime import datetime, timedelta
from decimal import Decimal, DecimalException, ROUND_HALF_EVEN
from math import isfinite

from sqlalchemy import and_, case, literal, or_, select, union_all
from sqlalchemy.orm import Session, aliased

from backend import models as m
from backend.services.accounting_service import accounting_service

CENT = Decimal("0.01")


def _act_valid(act, patient_id, employer_id):
    practitioner_ok = select(m.User.id).where(
        m.User.id == act.praticien_id,
        or_(m.User.id == employer_id, m.User.employer_id == employer_id),
    ).exists()
    document_ok = select(m.DocumentArchive.id).where(
        m.DocumentArchive.id == act.document_archive_id,
        m.DocumentArchive.patient_id == patient_id,
    ).exists()
    return and_(act.id.is_not(None), act.patient_id == patient_id, practitioner_ok,
                or_(act.document_archive_id.is_(None), document_ok))


def build_daily_debts(db: Session, *, employer_id: int, now: datetime) -> dict:
    if type(employer_id) is not int or employer_id <= 0:
        raise ValueError("Invalid employer identifier")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Clinic-local offset-aware time required")
    start = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    end = start + timedelta(days=1)
    eligible = (
        select(m.Patient.id.label("pid")).join(m.Appointment, m.Appointment.patient_id == m.Patient.id)
        .where(m.Patient.employer_id == employer_id, m.Patient.deleted_at.is_(None),
               m.Appointment.employer_id == employer_id, m.Appointment.deleted_at.is_(None),
               m.Appointment.datetime_start >= start, m.Appointment.datetime_start < end,
               m.Appointment.status != m.AppointmentStatus.ANNULE)
        .distinct().cte("eligible_patients")
    )
    # Independent row streams avoid Cartesian multiplication of acts/payments.
    patients = select(eligible.c.pid, literal("patient"), literal(0.0), literal(True), literal(True))
    acts = (
        select(m.Acte.patient_id, literal("act"), m.Acte.montant,
               _act_valid(m.Acte, eligible.c.pid, employer_id), literal(True))
        .select_from(m.Acte).join(eligible, eligible.c.pid == m.Acte.patient_id)
        .where(m.Acte.deleted_at.is_(None))
    )
    plan_act = aliased(m.Acte)
    direct_ok = or_(m.Payment.acte_id.is_(None), _act_valid(m.Acte, eligible.c.pid, employer_id))
    plan_ok = or_(
        m.Payment.installment_id.is_(None),
        and_(m.Installment.id.is_not(None), m.InstallmentPlan.id.is_not(None),
             m.InstallmentPlan.patient_id == eligible.c.pid,
             or_(m.InstallmentPlan.acte_id.is_(None),
                 _act_valid(plan_act, eligible.c.pid, employer_id)),
             or_(m.Payment.acte_id.is_(None), m.InstallmentPlan.acte_id.is_(None),
                 m.Payment.acte_id == m.InstallmentPlan.acte_id)),
    )
    payments = (
        select(m.Payment.patient_id, literal("payment"), m.Payment.amount,
               and_(direct_ok, plan_ok),
               case((accounting_service._visible_payment_filter(), True), else_=False))
        .select_from(m.Payment).join(eligible, eligible.c.pid == m.Payment.patient_id)
        .outerjoin(m.Acte, m.Payment.acte_id == m.Acte.id)
        .outerjoin(m.Installment, m.Payment.installment_id == m.Installment.id)
        .outerjoin(m.InstallmentPlan, m.Installment.plan_id == m.InstallmentPlan.id)
        .outerjoin(plan_act, m.InstallmentPlan.acte_id == plan_act.id)
    )
    balances = {}
    try:
        with db.no_autoflush:
            for pid, kind, amount, valid, visible in db.execute(union_all(patients, acts, payments)):
                # Reject corrupt links even for hidden payments; never guess a balance.
                if not valid:
                    raise ValueError("Inconsistent accounting relationship")
                row = balances.setdefault(pid, {"acts": 0, "billed": Decimal(0), "paid": Decimal(0)})
                if kind == "patient":
                    continue
                if not visible:
                    continue
                value = Decimal(str(amount))
                if not value.is_finite():
                    raise ValueError("Invalid accounting amount")
                if kind == "act":
                    row["acts"] += 1
                    row["billed"] += value
                elif kind == "payment":
                    row["paid"] += value
                else:
                    raise ValueError("Unknown accounting row")
        unknown = sum(row["acts"] == 0 for row in balances.values())
        debts = []
        for row in balances.values():
            if row["acts"]:
                due = row["billed"] - row["paid"]
                if due > CENT:
                    debts.append(due.quantize(CENT, rounding=ROUND_HALF_EVEN))
        total = float(sum(debts, Decimal(0)))
        if not isfinite(total):
            raise ValueError("Invalid aggregate amount")
    except DecimalException:
        raise ValueError("Invalid accounting amount") from None
    return {
        "date": now.date().isoformat(),
        "as_of": now.isoformat(),
        "source": "active_acts_visible_payments",
        "eligible_patients": len(balances),
        "patients_with_debt": len(debts),
        "patients_without_billing_basis": unknown,
        "total_known_due": total,
    }
