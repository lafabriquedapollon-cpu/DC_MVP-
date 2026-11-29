import os
from pathlib import Path
from backend import database, models
assert os.environ['ENVIRONMENT']=='e2e_install_rehearsal'
assert os.environ['GITHUB_ACTIONS']=='true'
assert os.environ['DIGITALCROWN_ISOLATED_RUNTIME']=='true'
assert os.environ['DATABASE_URL']=='sqlite:///'+str(Path(os.environ['DC_LAB_ROOT'],'fresh-rehearsal.db'))
assert database.engine.dialect.driver=='pysqlcipher'
with database.SessionLocal() as db:
    assert db.query(models.Patient).count()==0
    gold=db.query(models.User).filter_by(email='ci-owner@example.com').one()
    premium=db.query(models.User).filter_by(email='ci-other@example.com').one()
    assert gold.subscription_plan=='GOLD' and premium.subscription_plan=='GOLD'
    assert gold.employer_id is None and premium.employer_id is None and gold.id!=premium.id
    assert db.query(models.User).filter_by(employer_id=premium.id).count()==0
    premium.subscription_plan=models.SubscriptionPlan.PREMIUM.value
    db.add(models.User(email='ci-multi-dentist@example.com',
        hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),
        role=models.UserRole.DENTISTE, employer_id=premium.id, is_active=True,
        approval_status=models.ApprovalStatus.APPROVED.value,
        nom_complet='CI Synthetic Second Dentist', permissions={'agenda':True,'patients':True}))
    db.add(models.User(email='ci-pocket-agenda-only@example.com',
        hashed_password=database.pwd_context.hash(os.environ['DC_SYNTH_PASSWORD']),
        role=models.UserRole.SECRETAIRE, employer_id=premium.id, is_active=True,
        approval_status=models.ApprovalStatus.APPROVED.value,
        nom_complet='CI Synthetic Pocket Agenda Only', permissions={'agenda':True,'patients':False}))
    db.commit()
    assert gold.subscription_plan=='GOLD' and premium.subscription_plan=='PREMIUM'
print('LOT02_PREMIUM_SYNTHETIC_FIXTURE_READY')
