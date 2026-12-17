# Digital Crown Routers Package

# Patient/clinical extensions are mounted under the canonical routers so the public
# URLs and access-control conventions stay unchanged.
from . import patients as patients
from . import patient_odontogram as patient_odontogram
from . import patient_clinical_conclusions as patient_clinical_conclusions
from . import patient_master_plan_p3 as patient_master_plan_p3
from . import patient_journey_p4 as patient_journey_p4
from . import patient_financial_p6 as patient_financial_p6
from . import patient_clinical_context as patient_clinical_context
from . import ia as ia
from . import imaging_lifecycle_p4 as imaging_lifecycle_p4
from . import cephalo_calibration_provenance as cephalo_calibration_provenance
from . import cephalo_landmark_refinement as cephalo_landmark_refinement
from . import cephalo_analysis_read as cephalo_analysis_read
from . import cephalo_workbench_export as cephalo_workbench_export
from . import clinics as clinics
from . import license_portability_p4 as license_portability_p4
from . import clinic_identity_p4 as clinic_identity_p4
from . import clinic_profile_p4 as clinic_profile_p4
from . import clinic_setup_p4 as clinic_setup_p4

# Bring P3 Master Plan truth forward: same public GET/PUT path, immutable revision per
# successful save, plus /master-plan/revisions.
patients.router.routes = [
    route
    for route in patients.router.routes
    if not (
        getattr(route, "path", None) == "/{patient_id}/master-plan"
        and ({"GET", "PUT"} & (getattr(route, "methods", set()) or set()))
    )
]

# Replace only the P2 Journey GET handler. Milestone create/delete routes remain on the
# original patients router. The P4 facade delegates to the P2 aggregator then removes
# recoverably trashed Pano/Cephalo events.
patients.router.routes = [
    route
    for route in patients.router.routes
    if not (
        getattr(route, "path", None) == "/{patient_id}/journey"
        and "GET" in (getattr(route, "methods", set()) or set())
    )
]

# P6 replaces the legacy finance snapshot route rather than registering a duplicate
# GET handler for the same path. The legacy implementation only required `patients`
# and could turn an absent billing basis into a misleading zero balance.
patients.router.routes = [
    route
    for route in patients.router.routes
    if not (
        getattr(route, "path", None) == "/{patient_id}/financial-snapshot"
        and "GET" in (getattr(route, "methods", set()) or set())
    )
]

patients.router.include_router(patient_odontogram.router)
patients.router.include_router(patient_clinical_conclusions.router)
patients.router.include_router(patient_master_plan_p3.router)
patients.router.include_router(patient_journey_p4.router)
patients.router.include_router(patient_financial_p6.router)
patients.router.include_router(patient_clinical_context.router)

# P4 owns all six recoverable lifecycle endpoints. Remove the matching legacy
# handlers before mounting so routing and OpenAPI use the same authority.
_IMAGING_LIFECYCLE_ROUTES = {
    ("DELETE", "/panoramic/{analysis_id}"),
    ("DELETE", "/cephalo/{analysis_id}"),
    ("POST", "/panoramic/{analysis_id}/restore"),
    ("POST", "/cephalo/{analysis_id}/restore"),
    ("GET", "/patients/{patient_id}/panoramic-trash"),
    ("GET", "/patients/{patient_id}/cephalo-trash"),
}
ia.router.routes = [
    route
    for route in ia.router.routes
    if not any(
        (method, getattr(route, "path", None)) in _IMAGING_LIFECYCLE_ROUTES
        for method in (getattr(route, "methods", None) or set())
    )
]
ia.router.include_router(imaging_lifecycle_p4.router)

# Scientific Core calibration provenance replaces only the legacy calibration POST.
# The public URL is unchanged; the replacement persists the measured points, method,
# operator and timestamp atomically with the typed evidence revision.
ia.router.routes = [
    route
    for route in ia.router.routes
    if not (
        getattr(route, "path", None) == "/analyses/{analysis_id}/calibrate"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
ia.router.include_router(cephalo_calibration_provenance.router)

# Scientific Core landmark audit replaces only the legacy refinement PUT. The stable
# public path remains unchanged while practitioner identity comes from authentication.
ia.router.routes = [
    route
    for route in ia.router.routes
    if not (
        getattr(route, "path", None) == "/analyses/{analysis_id}"
        and "PUT" in (getattr(route, "methods", set()) or set())
    )
]
ia.router.include_router(cephalo_landmark_refinement.router)

# Scientific Core typed read authority replaces only the legacy analysis GET. Once a
# typed evidence graph exists, the four CRANIOM linear values come from MeasurementEvidence
# or fail closed; legacy rows without a graph keep their historical read behavior.
ia.router.routes = [
    route
    for route in ia.router.routes
    if not (
        getattr(route, "path", None) == "/analyses/{analysis_id}"
        and "GET" in (getattr(route, "methods", set()) or set())
    )
]
ia.router.include_router(cephalo_analysis_read.router)

# LOT07-G adds a projection-only workbench export. Scientific content is read from
# the already-canonical LOT06 evidence chain; client input is presentation-only.
ia.router.include_router(cephalo_workbench_export.router)

# Portability P4 replaces the legacy env-based licence recheck. The stable public URL
# is unchanged, but identity now comes from the authenticated CabinetConfig.
clinics.router.routes = [
    route
    for route in clinics.router.routes
    if not (
        getattr(route, "path", None) == "/recheck-license"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
clinics.router.include_router(license_portability_p4.router)

# P4B keeps a targeted practitioner contract for direct identity operations.
clinics.router.include_router(clinic_identity_p4.router)

# P4C replaces only the legacy Settings GET/PUT /me handlers. The stable public URL is
# preserved while persistence is split internally between User and CabinetConfig and
# committed atomically.
clinics.router.routes = [
    route
    for route in clinics.router.routes
    if not (
        getattr(route, "path", None) == "/me"
        and ({"GET", "PUT"} & (getattr(route, "methods", set()) or set()))
    )
]
clinics.router.include_router(clinic_profile_p4.router)

# P4D replaces the legacy setup POST / handler. Draft persistence now uses the same
# User/CabinetConfig ownership split as Settings, and completion is an explicit second
# phase so failed optional uploads cannot leave a falsely initialized cabinet.
clinics.router.routes = [
    route
    for route in clinics.router.routes
    if not (
        getattr(route, "path", None) == "/"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
clinics.router.include_router(clinic_setup_p4.router)

# M4-A adds resource-bound mobile context routes without modifying the existing
# M6.4 destination bridge implementation. Importing here also registers the context
# table in shared SQLAlchemy metadata before application startup create_all().
from . import mobile as mobile
from . import mobile_resource_bridge as mobile_resource_bridge
from . import mobile_patient_cockpit as mobile_patient_cockpit
mobile.router.include_router(mobile_resource_bridge.router)
mobile.router.include_router(mobile_patient_cockpit.router)

# MOB-5I restores the fifth canonical appointment state on mobile and enriches the
# existing encrypted appointment DTOs with the already-persisted ticket_number. Only
# the two legacy GET facades are replaced; POST/DELETE/PATCH routes remain canonical.
from . import mobile_waiting_room as mobile_waiting_room
mobile.router.routes = [
    route
    for route in mobile.router.routes
    if not (
        getattr(route, "path", None) in {"/snapshot", "/appointments"}
        and "GET" in (getattr(route, "methods", set()) or set())
    )
]
mobile.router.include_router(mobile_waiting_room.router)

# M6-D2 registers the device/user-bound Web Push table before create_all(), mounts the
# push API under /api/mobile and keeps LAN URLs aligned with the selected HTTPS runtime.
from . import mobile_push as mobile_push
mobile_push.install_secure_lan_url_overrides()
mobile.router.include_router(mobile_push.router)

# M6-I registers WebAuthn tables before create_all(), moves secure LAN discovery to
# the stable mDNS RP hostname and gates all canonical mobile identities after enable.
from . import mobile_legacy as mobile_legacy
from . import mobile_passkey as mobile_passkey
from backend.services.mobile_biometric import install_mobile_biometric_identity_gate
mobile_passkey.install_stable_lan_url_overrides()
# Keep the compatibility re-export used by the legacy admin pairing endpoint aligned
# with the same stable frontend origin selected above.
mobile.get_lan_base_url = mobile_legacy.get_lan_base_url
mobile.get_lan_frontend_url = mobile_legacy.get_lan_frontend_url
install_mobile_biometric_identity_gate(mobile_legacy)
mobile.router.include_router(mobile_passkey.router)
from . import mobile_platform_read as mobile_platform_read
mobile.router.include_router(mobile_platform_read.router)
# CB06: separately flagged paired-device read-only assistant.
from . import mobile_bot_cb06 as mobile_bot_cb06
mobile.router.include_router(mobile_bot_cb06.router)

# Marketplace P6 replaces the legacy manual DRAFT->SENT PATCH by a dispatch-proof gate,
# registers transport/procurement/receipt tables before create_all(), then mounts all
# P6 lifecycles under the canonical /api/partner-orders router.
from . import partner_orders as partner_orders
from . import partner_dispatch as partner_dispatch
from . import partner_orders_p6 as partner_orders_p6
from . import partner_procurement as partner_procurement
from . import partner_receipts as partner_receipts
from . import partner_stock as partner_stock
from . import partner_receipts_p7 as partner_receipts_p7
from . import partner_stock_safety as partner_stock_safety
from . import partner_finance as partner_finance
partner_orders.router.routes = [
    route
    for route in partner_orders.router.routes
    if not (
        getattr(route, "path", None) == "/{order_id}"
        and "PATCH" in (getattr(route, "methods", set()) or set())
    )
]
# P7 replaces only the receipt POST facade. The P6 implementation remains callable
# internally and all GET receipt/progress routes remain unchanged.
partner_receipts.router.routes = [
    route
    for route in partner_receipts.router.routes
    if not (
        getattr(route, "path", None) == "/{order_id}/receipt"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
partner_orders.router.include_router(partner_orders_p6.router)
partner_orders.router.include_router(partner_dispatch.router)
partner_orders.router.include_router(partner_procurement.router)
partner_orders.router.include_router(partner_receipts_p7.router)
partner_orders.router.include_router(partner_receipts.router)
partner_orders.router.include_router(partner_finance.router)

# Marketplace P7 keeps the existing StockItem CRUD as the aggregate source of truth,
# registers mapping/ledger/lot tables before create_all(), then mounts the bridge under /api/stock/marketplace.
# Consumption/reorder routes are replaced by expiry-aware variants so expired lots are
# never treated as usable stock.
partner_stock.router.routes = [
    route
    for route in partner_stock.router.routes
    if not (
        (
            getattr(route, "path", None) == "/marketplace/items/{stock_item_id}/consume"
            and "POST" in (getattr(route, "methods", set()) or set())
        )
        or (
            getattr(route, "path", None) == "/marketplace/reorder-suggestions"
            and "GET" in (getattr(route, "methods", set()) or set())
        )
    )
]
from . import stock as stock
stock.router.include_router(partner_stock.router)
stock.router.include_router(partner_stock_safety.router)

# Marketplace P9 registers supplier sync/audit state before create_all() and mounts
# API synchronization under the existing canonical partner-catalog router. The
# identity guard rejects ambiguous pre-existing local SKU/externalProductId instead
# of choosing an arbitrary row during an automated sync.
from . import partner_catalog as partner_catalog
from . import partner_sync as partner_sync
from . import partner_sync_safety as partner_sync_safety
partner_sync_safety.install_partner_sync_identity_guard(partner_sync)
partner_catalog.router.include_router(partner_sync.router)

# Media Core C3 mounts authenticated clinical-media ingestion under the canonical
# /api/patients prefix without changing main.py or exposing a parallel tenant surface.
from . import media_core as media_core
patients.router.include_router(media_core.router)

# Clinic multi-practitioner P3 registers additive DocumentArchive provenance before
# startup create_all(), then replaces only the two stable PDF generation facades.
# Legacy business logic remains canonical behind the wrappers.
from backend.models_document_provenance_p3 import install_document_provenance_p3
install_document_provenance_p3()
from . import documents as documents
from . import document_provenance_p3 as document_provenance_p3
documents.router.routes = [
    route
    for route in documents.router.routes
    if not (
        getattr(route, "path", None) == "/generate"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
patients.router.routes = [
    route
    for route in patients.router.routes
    if not (
        getattr(route, "path", None) == "/{patient_id}/pdf"
        and "POST" in (getattr(route, "methods", set()) or set())
    )
]
documents.router.include_router(document_provenance_p3.documents_router)
patients.router.include_router(document_provenance_p3.patients_router)

# Mutuelles: keep the submission facade under the already-mounted documents surface.
# This avoids a second application router while preserving the canonical /api/documents prefix.
from . import insurance_submissions as insurance_submissions
documents.router.include_router(insurance_submissions.router, prefix="/insurance-submissions")

# Cephalometry R15 exposes only a fail-closed clinician-facing projection under the
# canonical patient surface; it does not create diagnoses or therapeutic decisions.
from . import cephalo_clinical_studio as cephalo_clinical_studio
patients.router.include_router(cephalo_clinical_studio.router)

# LOT E mounts the read-only Connect Hub under the already-canonical intelligence
# surface. It aggregates existing source truth only: no new persistence or transport.
from . import intelligence as intelligence
from . import connect_hub as connect_hub
intelligence.router.include_router(connect_hub.router)
