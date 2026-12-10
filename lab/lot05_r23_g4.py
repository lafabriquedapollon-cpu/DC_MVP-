"""G4 finance/stock/partners: inert historical synthetic ledger, no dispatch."""
import json
import hashlib
from datetime import datetime,timedelta
from lab.lot05_r23_ef import need,mark
from lab.lot05_r23_extensions import check_queries,negative_cases
TABLES=tuple(sorted("""
installment_plans installments payments labs lab_jobs stock_items marketplace_governance_events
marketplace_stock_movements marketplace_stock_lots marketplace_stock_mappings partner_catalog_products
partner_order_events partner_order_procurement partner_order_receipts partner_orders partner_order_dispatches
partner_supplier_agreements partner_supplier_invoices partner_supplier_sync_audits partner_supplier_sync_states partner_suppliers
""".split()))
DEPS={"actes"}
SEMANTIC=("FINANCE_READ","PARTNER_REVENUE_READ","RECEIPT_PROGRESS_READ","PARTNER_NEGATIVES",
          "FINANCE_RELATIONS","FINANCE_NEGATIVE_ROLLBACK","QUERY_ONLY","EVIDENCE_UNCHANGED","NO_NETWORK")

def seed(db):
    from backend import models
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    now=datetime(2026,1,2,12)
    past=now-timedelta(days=1)
    owners=[]
    def insert(table,**v):
        db.execute(models.Base.metadata.tables[table].insert().values(**v))
    for i in (1,2):
        owner=_make_user(db,f"r23-finance-{i}@example.invalid")
        patient=_make_patient(db,owner.id,f"R23-FINANCE-{i}")
        t,p=owner.id,patient.id
        tag=f"SYNTHETIC-{i}"
        unit=25.0+i
        total=2*unit
        owners.append({"tenant":t,"patient":p,"row":i,"tag":tag,"total":total})
        insert("actes",id=i,patient_id=p,praticien_id=t,type_acte=models.ActeType.PROTHESE,libelle=tag,montant=total,
               date_debut=past,statut_paiement=models.PaiementStatut.PAYE,is_accounted=True,is_collected=True)
        insert("installment_plans",id=i,patient_id=p,acte_id=i,title=tag,total_amount=total,created_at=past,updated_at=now)
        insert("installments",id=i,plan_id=i,label=tag,amount=total,due_date=now,paid_date=now,status="PAYE")
        insert("payments",id=i,patient_id=p,acte_id=i,installment_id=i,amount=total,payment_method=models.PaymentMethod.ESPECES,payment_date=now)
        insert("labs",id=i,employer_id=t,name=tag,created_at=past)
        insert("lab_jobs",id=i,patient_id=p,act_id=i,lab_id=i,type=tag,material=tag,deadline=now,status=models.LabJobStatus.DELIVERED,created_at=past,updated_at=now)
        insert("stock_items",id=i,employer_id=t,nom=tag,categorie=models.StockCategorie.CONSOMMABLE,quantite=2,seuil_alerte=1,unite="unite",prix_unitaire=unit,created_at=past,updated_at=now)
        insert("partner_suppliers",id=i,employer_id=t,supplier_key=tag,name=tag,sync_mode="manual",is_active=False,created_at=past,updated_at=now)
        insert("partner_catalog_products",id=i,employer_id=t,supplier_id=i,name=tag,sku=tag,dental_category=tag,dental_specialty=tag,
               price=unit,availability=models.PartnerProductAvailability.DISCONTINUED,created_at=past,updated_at=now)
        line={"productId":str(i),"name":tag,"sku":tag,"quantity":2,"unitPrice":unit,"lineTotal":total}
        order_no="R23-"+tag
        customer={"fullName":tag,"clinic":tag,"phone":"SYNTHETIC","email":f"fixture-{i}@example.invalid","city":tag,"note":None}
        insert("partner_orders",id=i,employer_id=t,order_number=order_no,partner_id=tag,partner_name=tag,
               status=models.PartnerOrderStatus.FULFILLED,settlement_basis=models.PartnerSettlementBasis.FULFILLED,
               revenue_model=models.PartnerRevenueModel.COMMISSION_PERCENT,commission_rate=10,customer_full_name=tag,
               customer_clinic=tag,customer_phone="SYNTHETIC",customer_email=customer["email"],customer_city=tag,
               lines_json=[line],estimated_total=total,sent_total=total,current_total=total,recognized_base_amount=total,
               recognized_revenue_amount=round(total/10,2),revenue_delta_amount=round(total/10,2),partner_reference=tag,
               sent_at=past,last_partner_update_at=now,created_at=past,updated_at=now)
        insert("partner_order_events",id=i,order_id=i,event_type="RECEIPT_COMPLETED",previous_status="CONFIRMED",
               new_status="FULFILLED",previous_total=total,new_total=total,revenue_before=0,revenue_after=round(total/10,2),
               delta_amount=round(total/10,2),created_at=now)
        insert("partner_order_procurement",id=i,employer_id=t,order_id=i,supplier_reference=tag,expected_delivery_at=now,
               backorder_json=[],acknowledged_at=past,updated_at=now)
        receipt={"productId":str(i),"name":tag,"sku":tag,"quantityOrdered":2,"quantityPreviouslyReceived":0,
                 "quantityReceived":2,"unitPrice":unit,"lotNumber":tag,"expiresAt":None}
        insert("partner_order_receipts",id=i,employer_id=t,order_id=i,receipt_key=tag,received_by_user_id=t,lines_json=[receipt],received_at=now,created_at=now)
        dispatch={"orderNumber":order_no,"supplierId":tag,"customer":customer,"lines":[line],"total":total,"currency":"MAD"}
        digest=hashlib.sha256(json.dumps(dispatch,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        insert("partner_order_dispatches",id=i,employer_id=t,order_id=i,supplier_id=i,idempotency_key=tag,transport="HTTP_API",
               endpoint="https://example.invalid/orders",request_sha256=digest,outcome="SUCCEEDED",attempt_count=1,response_status=200,
               supplier_reference=tag,attempted_at=past,completed_at=past)
        insert("partner_supplier_agreements",id=i,employer_id=t,supplier_id=i,status="SUSPENDED",reference=tag,effective_at=past,expires_at=now,created_at=past,updated_at=now)
        insert("partner_supplier_invoices",id=i,employer_id=t,order_id=i,invoice_key=tag,invoice_reference=tag,amount_total=total,currency="MAD",issued_at=now,created_by_user_id=t,created_at=now)
        insert("partner_supplier_sync_states",id=i,employer_id=t,supplier_id=i,last_attempt_at=now,last_outcome="FAILED",last_error_code="NETWORK_ERROR",
               consecutive_failures=1,last_product_count=0,created_at=past,updated_at=now)
        insert("partner_supplier_sync_audits",id=i,employer_id=t,supplier_id=i,actor_user_id=t,event_type="SUPPLIER_SYNC_FAILED",
               outcome="FAILED",error_code="NETWORK_ERROR",product_count=0,created_at=now)
        insert("marketplace_governance_events",id=i,employer_id=t,entity_type="SUPPLIER",entity_id=str(i),action="SUPPLIER_GOVERNANCE_UPDATED",
               payload_json={"before":{"status":"ACTIVE"},"after":{"status":"SUSPENDED"}},created_at=now)
        insert("marketplace_stock_mappings",id=i,employer_id=t,product_id=i,stock_item_id=i,stock_units_per_product_unit=1,
               min_quantity=1,target_quantity=2,is_active=False,created_at=past,updated_at=now)
        insert("marketplace_stock_lots",id=i,employer_id=t,stock_item_id=i,product_id=i,lot_key=tag+"|NO_EXPIRY",lot_number=tag,
               quantity=2,first_received_at=now,updated_at=now)
        insert("marketplace_stock_movements",id=i,employer_id=t,stock_item_id=i,product_id=i,receipt_id=i,
               movement_key=f"marketplace-receipt:{i}:product:{i}",movement_type="RECEIPT",quantity_delta=2,
               stock_quantity_after=2,lot_number=tag,allocations_json=[],created_by_user_id=t,created_at=now)
    db.commit()
    return owners

def relations(c):
    check_queries(c,{
       "PAYMENT_SCOPE":"SELECT 1 FROM payments p JOIN installments i ON p.installment_id=i.id JOIN installment_plans n ON i.plan_id=n.id WHERE p.patient_id<>n.patient_id OR p.acte_id<>n.acte_id OR p.amount<>i.amount OR p.amount<>n.total_amount",
       "LAB_SCOPE":"SELECT 1 FROM lab_jobs j JOIN labs l ON j.lab_id=l.id JOIN patients p ON j.patient_id=p.id JOIN actes a ON j.act_id=a.id WHERE l.employer_id<>p.employer_id OR a.patient_id<>p.id",
       "PRODUCT_SCOPE":"SELECT 1 FROM partner_catalog_products p JOIN partner_suppliers s ON p.supplier_id=s.id WHERE p.employer_id<>s.employer_id",
       "ORDER_RECEIPT_SCOPE":"SELECT 1 FROM partner_order_receipts r JOIN partner_orders o ON r.order_id=o.id WHERE r.employer_id<>o.employer_id",
       "ORDER_INVOICE_SCOPE":"SELECT 1 FROM partner_supplier_invoices i JOIN partner_orders o ON i.order_id=o.id WHERE i.employer_id<>o.employer_id OR i.amount_total<>o.current_total OR i.currency<>'MAD'",
       "DISPATCH_SCOPE":"SELECT 1 FROM partner_order_dispatches d JOIN partner_orders o ON d.order_id=o.id JOIN partner_suppliers s ON d.supplier_id=s.id WHERE d.employer_id<>o.employer_id OR d.employer_id<>s.employer_id",
       "STOCK_SCOPE":"SELECT 1 FROM marketplace_stock_mappings m JOIN stock_items s ON m.stock_item_id=s.id JOIN partner_catalog_products p ON m.product_id=p.id WHERE m.employer_id<>s.employer_id OR m.employer_id<>p.employer_id",
       "STOCK_BALANCE":"SELECT 1 FROM marketplace_stock_lots l JOIN stock_items s ON l.stock_item_id=s.id JOIN marketplace_stock_movements m ON m.stock_item_id=s.id WHERE l.employer_id<>s.employer_id OR m.employer_id<>s.employer_id OR l.quantity<>s.quantite OR m.quantity_delta<>l.quantity OR m.stock_quantity_after<>s.quantite",
       "SYNC_INERT":"SELECT 1 FROM partner_suppliers WHERE is_active<>0 UNION ALL SELECT 1 FROM partner_supplier_agreements WHERE status<>'SUSPENDED' UNION ALL SELECT 1 FROM partner_supplier_sync_states WHERE last_outcome<>'FAILED'",
    })

def consumer_checks(db,owners):
    from backend import models
    from backend.models_marketplace_receipts import PartnerOrderReceipt
    from backend.models_marketplace_dispatch import PartnerOrderDispatch
    from backend.models_marketplace_sync import PartnerSupplierSyncState
    from backend.routers.partner_orders import _compute_revenue
    from backend.routers.partner_receipts import _receipt_progress,_get_scoped_order,PartnerReceiptLineIn,_canonical_receipt_lines
    from backend.routers.partner_dispatch import _canonical_dispatch_payload,_payload_sha256
    from backend.routers.partner_sync import _freshness
    from fastapi import HTTPException
    for d,other in ((owners[0],owners[1]),(owners[1],owners[0])):
        i,t,total=d["row"],d["tenant"],d["total"]
        payment=db.get(models.Payment,i)
        need(payment.patient_id==d["patient"] and payment.amount==total and db.get(models.Installment,i).amount==total,"G4_PAYMENT")
        order=_get_scoped_order(db,t,i)
        need(_compute_revenue(order)==(total,round(total/10,2)),"G4_REVENUE")
        receipt=db.get(PartnerOrderReceipt,i)
        progress=_receipt_progress(order,[receipt])
        need(progress["isComplete"] and progress["receiptCount"]==1 and progress["lines"][0]["quantityReceived"]==2,"G4_RECEIPT")
        dispatch=db.get(PartnerOrderDispatch,i)
        need(_payload_sha256(_canonical_dispatch_payload(order,db.get(models.PartnerSupplier,i)))==dispatch.request_sha256,"G4_DISPATCH_HASH")
        need(_freshness(db.get(PartnerSupplierSyncState,i))["status"]=="DEGRADED","G4_SYNC")
        for fn,status in ((lambda:_get_scoped_order(db,other["tenant"],i),404),
                          (lambda:_canonical_receipt_lines(order,[PartnerReceiptLineIn(productId=str(i),quantityReceived=1)],{str(i):2}),422)):
            try:
                fn()
            except HTTPException as exc:
                need(exc.status_code==status,"G4_REFUSAL")
            else:
                raise AssertionError("R23_G4_ACCEPTED")
    for label in ("FINANCE_READ","PARTNER_REVENUE_READ","RECEIPT_PROGRESS_READ","PARTNER_NEGATIVES"):
        mark(label)

def negative_scope(root,restored,key,owners):
    negative_cases(root,restored,key,relations,(
       ("UPDATE payments SET installment_id=2 WHERE id=1",(),"PAYMENT_SCOPE"),
       ("UPDATE lab_jobs SET lab_id=2 WHERE id=1",(),"LAB_SCOPE"),
       ("UPDATE partner_catalog_products SET supplier_id=2 WHERE id=1",(),"PRODUCT_SCOPE"),
       ("UPDATE partner_order_receipts SET order_id=2 WHERE id=1",(),"ORDER_RECEIPT_SCOPE"),
       ("UPDATE partner_supplier_invoices SET amount_total=0 WHERE id=1",(),"ORDER_INVOICE_SCOPE"),
       ("UPDATE partner_order_dispatches SET supplier_id=2 WHERE id=1",(),"DISPATCH_SCOPE"),
       ("UPDATE marketplace_stock_mappings SET stock_item_id=2 WHERE id=1",(),"STOCK_SCOPE"),
       ("UPDATE marketplace_stock_lots SET quantity=0 WHERE id=1",(),"STOCK_BALANCE"),
    ),"FINANCE_NEGATIVE_ROLLBACK")
