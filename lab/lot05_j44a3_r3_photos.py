"""J4.4-A3-R3: native LAB encrypted photo fragments and semantic reference preflight, not restore authorization.
No new runtime entry point, no whitelist extension, no clinical data.
"""
from contextlib import closing
import base64
import io
import random
import re
import uuid
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from backend.services import offline_backup_runtime_lab as offline
from lab.lot05_j44a2_schema import REGISTRY, describe, canonical
from lab.lot05_j44a_runtime import seed, expected_error

# Frozen from A2-R1 direct metadata logs (raw hash 75740e1b1c29d70c380d4740d7929d064adf04ee042044ab38872d3cc915b638).
# PRAGMA FK ids are declaration-order labels, not constraint identities.
# Preserve each full composite group, seq, actions, multiplicity and columns.
SCHEMA_SEMANTIC_SHA = "391f1f54e36a8de73cbc16662944b2436bcf3a8dd343c2046147edd5c83b693e"
SCHEMA_TABLE_SHA = {
    "actes": "61aa16555a8297f92c3722ad2954ca8ae3f5be903b82a93ee31d5ea32d26cf9c",
    "agenda_exceptions": "4a773452abd8bc6e4e68f49b5b954d4a600f3e2a6e8e3abf3264f64abbce32e2",
    "agenda_resources": "f6825ace6a529d7b5a59ad2c5a08b404fba6fe3ffe28dbfda2a8b0a91b1161c7",
    "ai_feedback": "fcd1ee98c13f324c9a6c4312abb1b41d0e46259bb573c83d79037a39f6c6ceb2",
    "alembic_version": "4169246fa03fa102b61cceb291de7c96ffb2b6d55acc0068db035772f33eff62",
    "appointments": "dcb493d51eaed44755334b56166db12c6c07747f6c84496f044f047ff866ffab",
    "audit_logs": "dc3ca3c9d697f2fa8af8d16eaaaa5dd72c67a0c53c217a80f8e6988cc68321f6",
    "bot_messages": "df67fe7033554c8f42af18340f2ef8d15c05393bcd7aad6751814ab447d7e251",
    "bot_pending_actions": "d8d87c0e2a42eecccbc88b5e21824a56dc238b62d77df7f705e41bbdc739080a",
    "bot_sessions": "8380701e68d22abba55857a0e8b25efa2e1de5b98e52be8176c6ba913a1f467d",
    "cabinet_catalog_act_preferences": "d2cd3e2cad76be17aecb43a3190a16bd82f8d277444747f4ad8c50c41b7e0cf0",
    "cabinet_catalog_acts": "feb18b5a29770904f96cc990fcc63f608e126b56fb488eaa49de23a759484471",
    "cabinet_catalog_reference_state": "a7c6a35649a7bd8df5cfa6a7e350461ffed7a085f6720088a282b1e984aac581",
    "cabinet_configs": "2708991ce39364560352e7ba6f0c599ca5d9bebf5dae07b755e16635a5dca6e5",
    "cabinet_motifs": "7c3c73c914580d667a96ba728e4791dbe06ec3a1919e3431b2d1ebd626017faf",
    "cabinet_pathologies": "682d50588c9fe0284a9cfc17a79fddbf7cbdb26c8c58ab45af744c3b3ee40ead",
    "cabinet_settings": "fc37ebb03300da86fe88f140a609280acaf32118f0af4b7da7595c646a2968da",
    "cabinet_specialties": "f5080c65fa64f2e590b8b1fc45baf4ac7801e463b9e70f105f28234bd3d99b5a",
    "catalog_acts": "45ed4425c6199f51ce05e940e43a4b68e62028e46383ef2b46235aef1e75ddb2",
    "cephalo_analyses": "0ce5adb5448e1cb1ac508eb940602b8c8958390801b3198e43ee8db3a3d14d70",
    "clinical_act_catalog": "fc117274746e90619a7c2168f2028ca69744adac91f2bce7b338efebf0fb7aa9",
    "clinical_assets": "d1a64d73f3aa4c372235ad4870808112aa3e93673ef53d9a85dcb8cfc17d5ffd",
    "clinical_categories": "f6d552c1bf29af5b885ad17d8b37bf58861784701213864653d3f1242b2a75df",
    "clinical_conclusions": "d24ae1edbd8ce3ef8a73e183adaf5742ab4b10b35fe4fe05beda1bdc9f7a6a1a",
    "clinical_contraindications": "ab07381dc5f6243aa32365180e40a4251e8681db67f0081bc70e56270c6afd77",
    "clinical_drugs": "e5cb662edc077a4c4ad33a16897d9090d788550edecc135f2e014f5686dd14fb",
    "clinical_protocols": "48cf3ed5913673266e4f83909244c81090b6ae2d0ce0d4de91514adf1ace5247",
    "clinical_protocols_db": "67ad889ba1ee0ed752ed323491d8baeba53571392ea1d5d9f36b877cd2e699a8",
    "device_tokens": "10c5ab0f206d85489cfc85b44734cb7a2885531c7b2af6a69777ffd9bf8b15ec",
    "doctor_act_correlations": "abc351a9826e91512b12298add3c8ce5cd6e609d1fe731bb4b49b209346b4f0a",
    "doctor_act_habits": "856c10164f5873cb7d1cfeadc734c39d4ad3e078ab3aa0d1857ee040159cb488",
    "doctor_medication_habits": "5c1b30fc7ff8fd3ff46aac86ebfc1fae654c3b6eb1f25fcc5a444725ed420619",
    "doctor_prescription_preferences": "8afa0e8be800ac46ba83d976d5f6a173dd3eb0ef1ccfcb0054ae51956f84d1da",
    "doctor_trigger_habits": "4801b583acad5fbc0b933b91a278245edbea6180e62dd6c3701c9051403ffea4",
    "document_archives": "8d0e981e0b1e1da20647632e980b688aaee38c4a1402bc82a3936efb8a1dbaba",
    "document_templates": "c928cc1dc8db476da1b81cbb7685fb7c9cc858c323ae1d5ea5541f146cb4b64f",
    "dossiers_cliniques": "4a07921786e13c8619f4b54b1e744be8890c5d4cb681cf1aa05d6727c44993cf",
    "ghost_memory_logs": "1c4c70b1a7c85089ba6586f7e6db40a46089c6bbd73b47f3eac18494f6048af2",
    "imaging_trash_records": "a3b0d57927a114ad06c84fdfeee0c93209aeda518984d903fb2fd70dfa7b01f1",
    "installment_plans": "381abd8762eb7bfed7768de50e5fb066cc859f0934610bfca844a4e9ee837070",
    "installments": "7131f96656793578ee370ad6f04264894c1e62857bdcff4d26841b908623300a",
    "journey_milestones": "50bdd98353b9ddf653e970bbffee7e4fd10879064e2fd533b0f685425ea2489a",
    "lab_jobs": "525511fa6672772ff19a42e6a785ed0f2ad8c27b4ec2d48033746d4b146ac3d4",
    "labs": "6f5357c5873b3e2c95db77d78a74033c4b2d9cf88421c5ae3a78bb6197a6c226",
    "license_history": "6fb27d5274a98c7bf13450709482f68585f42ef0da7352794deb6a85d0c6d98c",
    "marketplace_governance_events": "e4f41431ed50887966ee1b66338d7182610339c14b75542ba555ca874106b991",
    "marketplace_stock_lots": "6d12863898b22c973ff18f21fc8ec11ad58797fdff70b400fe22dac98337ced3",
    "marketplace_stock_mappings": "8bb183de843185c39434fdfd85301f0905c26a11e135eaad10878a1ab5d11296",
    "marketplace_stock_movements": "1cfd2f7206ab81f49cde51b4761549099a277679e20f69f447901f27d39c8787",
    "medications": "bdca65c6dad60b9eede5d995b796197d0360a7741717fa6939bb4cb56481e2c2",
    "mobile_bridge_contexts": "fb90b80c26dda02ad246063a10fad545d3e8a88c6fa4e6f3695fe8fb73930ad1",
    "mobile_paired_devices": "b73d2d1c77fdf98c6c2f9d754a0353ebdc30b1db1348950bf27c88fdeee88039",
    "mobile_passkey_credentials": "f2d87365a23bb854e9b8952e03b5fe39a63b69a4e0b18461520cafaeaa048920",
    "mobile_push_subscriptions": "1b2b56c06dfaa8c4c60df0979b767d751aa794fe4ca1df34a1b51c8406c60810",
    "mobile_webauthn_challenges": "82005f4e60eab5a34e0ac3ad458526e3164691e59cd318b6d3def434064b054b",
    "ngap_catalog_mappings": "b77fd64f90de3b60b23b64c9c1b94017fa38b189f3c5df8e1c76ea41278e4479",
    "ortho_cases": "1c5e1b6027d332867c647a8b7d284561ec86fc48ec67d7c2eada8c1346d6143b",
    "ortho_controls": "43f333346942aa6d735569fb7148ed0fc0ea06d73ab9e0a82d290c38ef000c7c",
    "ortho_phase_events": "b9a7957f86338a3f3d02ecfd265342c572b46bd0511bdd7cfa96dd989a5de296",
    "ortho_timepoint_evidences": "644ed7ca0f67e5d45e4e662f2800b5b2c424d86ca965d773afc459a7ee912643",
    "ortho_timepoints": "cb2a1e558709ccbb9a452720336bb4094e24117570a23b4d7ffcf2286a0adc35",
    "panoramic_analyses": "79fd48bde1708ed7570a977ec3458c6e792f94e7df168fe52a36ede17facad9a",
    "partner_catalog_products": "647c78147e53aed31813a16bcd2f0ebf0f320ff133ee23690ffb9794ba1e4c28",
    "partner_order_dispatches": "473d1882d869b5c61bb8060da3571398ec423fa1fc75a44d41247c3735f661cd",
    "partner_order_events": "84c0b1f4625e315e6973617d0ebe3857306dae7b2058a6cf83374d6852548a19",
    "partner_order_procurement": "431a7d23ec5a570295b4365d11a36daca017b49685455dc843790fef4c48bce7",
    "partner_order_receipts": "c70973d3691ed7bedc4ed5c9c359f08c24b49c84d1d0550db3a8c2016c2196d1",
    "partner_orders": "85bec8d6c856d9bea74180aa025bb5b2e325762f204094799830055606c2b391",
    "partner_supplier_agreements": "f01adcc7aea66b49352c7c1632f3f862a89d12d7e54bfeaf917ac5f999fc5986",
    "partner_supplier_invoices": "fa9d701ae6e2096c30384025c3d7945b22543646635a8354b8cb54967b46d3e3",
    "partner_supplier_sync_audits": "240f90fa5765af0b1d558f7d7aeb178168fad15f2753ff501960d3c5b8222e71",
    "partner_supplier_sync_states": "884e7394bb0c79ebafb3b765982dcfdc970cbfa4e870d965ab251c2466ad1221",
    "partner_suppliers": "904a0b721988a87029c7e8e8ce6847555c6e477be10b15b451ae5eecab4dc0ca",
    "pathologies": "9ebf7478bd8873de7fdbc81b17e24ceb22e06ba6c11f74d18cefea52f37bd6f6",
    "patient_clinical_contexts": "12cd2db12bd35d5ef3ff17c3f44fefe68dedba6c6378fc10877851e0d1393214",
    "patient_companion_accesses": "91b9a427243faa2ba384ff4405a440e5a50a5ccd41d0567513ae8ef2fbaf02bc",
    "patient_companion_agenda_slots": "936e5f5149122c24c558d4f110a318b78ea4a6725688196de7d1aed82882dbb0",
    "patient_companion_appointment_refs": "caa6088feaeee8043255298ee5585304dc7b2249e302f1aa29887fb2cb322d41",
    "patient_companion_cabinet_remote_keys": "793532950c14071d0c55b2f72e3615b8053c0ab7565272684e5d85da4dc7d5a1",
    "patient_companion_consent_evidence": "0ef496c20b4ca4ee136a0ad29ab8e155001ae96503930b74ccf9ddffd15a4def",
    "patient_companion_consent_requests": "7110463f04ffe1057dd9d7b5fcc8dfe21de336f773f4fa79188ead4ea1a740f9",
    "patient_companion_emergency_photo_chunks": "2a0ffc6953884e69dcd84d21c33896c6010d047ffdba9b18d979778f2c870c5f",
    "patient_companion_emergency_photo_uploads": "5eb177de74016f5ebffd55d080d3e9b99348ab68deba48e468112ae9720b76f6",
    "patient_companion_identities": "873ddcf81c9b56cefae5c998acb0906985ebf68f46e89b10cd265a6f9f4fda3e",
    "patient_companion_invitations": "fb9db0a4afbe6857b7dd6ee47c832512ccf69f3f7948a9418beac337f9b2374c",
    "patient_companion_messages": "b4d5fae8879868fe1adb4345028b7da27448b74555249729e9df0d2a2e238e8f",
    "patient_companion_notification_preferences": "b80e3cfd6f592ab975560d71abce410e9d14e007883df27e2e48062735ad5f32",
    "patient_companion_notification_receipts": "5ab7d880b7588d171a3ec1bbfc8c52f66f4a9566598d481196ef3bb4b741a0ca",
    "patient_companion_practitioner_refs": "74754938995b2f222c899d11d2d7e41d69891c4c1992e4a1492afabbe85d68b4",
    "patient_companion_questionnaire_assignments": "dd5c8160591a12d7e245f0e09c55a23ceebaf29f7b403fb13d1ad356628c8cf3",
    "patient_companion_questionnaire_definitions": "51e48cf0718a0b4c65528ff4db6d0e2024d490666f84867f3ec2b4ec8dcc8769",
    "patient_companion_questionnaire_submissions": "05a38d88c2868708e47c808f5222a70a76d2e15c014abdbbf0f439c0a3450776",
    "patient_companion_relay_bindings": "eb1e2c2455fdc955a1a34a602da1c7e44695910384dc41546836d59730dc1e90",
    "patient_companion_relay_outbox": "3d6100b186abf5028963222f13bf2fddd448836f0fc2a88e84d1ea4fcc9e22b2",
    "patient_companion_remote_keysets": "2e61574422c697a0e9382bfb6e46e15fccfee99fc161626bf178e7f7a67a7b7b",
    "patient_companion_remote_receipts": "e4e1f494b6e9fe853fd5846afb61ef9889145ce33def369f89d513f1b93ed284",
    "patient_companion_share_grants": "9eaffdc6aa13915abc0598eb40a380ad24cacb2d9fcbee4ef32eba524e2c243c",
    "patient_companion_teleconsult_sessions": "ad7195d4156bcacac2ba16ddcb6d15efd0f8e93b2205ecab8b9da378caa862ab",
    "patient_companion_teleconsult_signals": "a2970faadc0f5f3da078490b43e2491f4f27f2bcc61cf7668e27a0e5d12ce6da",
    "patient_odontograms": "e11cf25aafa84c3c9fa971aa7f033231d5f1b21b1d5bb3b145ad6cf622f1c695",
    "patient_practitioner_assignments": "9cbdd210550b6841ee71b5efba0dbfc86592281974aad7cddfabb915c41fd352",
    "patients": "c9b688ae39200ac800ecd9f907c0bbd969207bb757b66c93242ae1a35e821a7e",
    "payments": "1637c573140a1d36861c92107d61d50235e6858b85d3b1d6ba50374e658e5f44",
    "practitioner_agenda_exceptions": "f55e0e8fb3d1214734a0ff6763c389dbbb1484e3a0d94381155758a7db7658c5",
    "practitioner_agenda_settings": "a927b045abc398f1a8bc8f2503b33c6bf48869ec6c5e3f8ccc2b79f99c5614c9",
    "proactive_alerts": "ca42f47c2d28de3f3174f98ca1b53479cd34637440c3ca8bb245847daba67f50",
    "r5_desktop_preferences": "85c373df91f2fd14b14e38c08a480e48718a7e267b9db6ba68a8e10c65caa13b",
    "revoked_tokens": "e7c85491d47b388287dbe43cdf6dcf20c18facf4d108d4e41840cfb73e964ba8",
    "specialties": "fd517f720ebc0c51e741b2278b9be9b881e9d2a278c320327f13e718fc81d352",
    "station_print_claim_events": "9b6a87c731e6e4df1e0a638f68d8a209227a9b77cac7da9148c767f17f079bf0",
    "station_print_config_audit": "03a8e3e7d978a20e2f3a42c0c3c915ed587d5721c480cf296fb553184463f0b0",
    "station_print_config_printers": "40212f950c0f0fa55987a9e5eeb9f7cee37bd57d9357d5a9d6b546a4d07b2ad2",
    "station_print_config_stations": "1533def8a4fc0088195e961663ef5b0aed4368e6bdb8558db703cd5a03ecc19a",
    "station_print_configurations": "384af1fee26565d67e797677bb238db4385012bc3ac0f09de50a9b3262fd4fe5",
    "station_print_device_evidence": "e40098f57f2bd3f7121fc90eb277f9078c6c3beefaefcf2379f16191eac064ae",
    "station_print_held_claims": "ccad20fe8714af6f146b57902f67234d41b33fd54f5106b6c6f4666bf7c25a56",
    "station_print_printer_drafts": "e29aae1bb1c6b12b0722fb382593314620ba5732c75136ba48b28ad496d61d56",
    "station_print_uncertain_reviews": "51341f6fb440697953d06c6a7eb0f15d5aaea2717a8434864dafa57d38b7e5d5",
    "stock_items": "65d3564b56b8487557ea17d8d3f2b7f0e0541ce0551ff32fdacb6fb18b9662ae",
    "treatment_master_plan_revisions": "dd116814fce46724ae6bd996a858469731454c0e0a6dcbd44f80b57d51528b10",
    "treatment_master_plans": "146a2b10f047d3be8962e8ca5a0875c62033c863e957888ef42ffa414dfa930a",
    "treatment_plan_catalog_snapshots": "f534e4df25e6f76cf51ade4064e526b3003c1421c98d7af02a3fba5f35e8a9c6",
    "treatment_plan_steps": "7b9ae119886aada2070c18cf29097a892479d963341314eaf892f4ee8db11f45",
    "trial_activation_codes": "1da880155d6b32bd9ef7621da9ff3b6c3e4b7403a858fe32fbd8bb22e048d028",
    "users": "a7b891488b7c7b3156cc9573a27d8730dce0cdd532d259d0d5670fc240ee81cb",
    "workstation_modes": "c51be720566c0e1067d8da486d3180dbcdd840fb64d62daeb0825ca4974c1a00",
    "workstation_pairing_codes": "8256f45ce146c227b92abef78a7a7521c62bdc4a15edcd8cd56291b9b89febea",
    "workstation_patient_sessions": "51152ac77619eb8fbb41aa3661348e7e70157223ec89f7dc4026875ce82b8304",
    "workstation_security_policies": "746b264756367ee7b6eda1370edcbde35f30ca0f94aa7de058ed4854628e6922",
    "zka_pairing_tokens": "da5ad69b93728bad804f3d4861efe65288df1133a64fe9c52d62c70a368bcd19"
}

NOW = datetime(2030, 1, 1, 12)
PAST = "2030-01-01 11:59:00"
FUTURE = "2030-01-01 12:04:00"


def require(ok, reason):
    if not ok:
        raise ValueError("A3_" + reason)


def one(c, query, args, reason):
    rows = c.execute(query, args).fetchmany(2)
    require(len(rows) == 1, reason)
    return rows[0]


def patient(c, pid, tenant=None, active=False):
    owner, deleted = one(c, "SELECT employer_id,deleted_at FROM patients WHERE id=?", (pid,), "PATIENT_MISSING")
    require(tenant is None or owner == tenant, "PATIENT_TENANT")
    require(not active or deleted is None, "PATIENT_DELETED")
    return owner


def same_patient(c, table, rid, pid):
    require(table in {"clinical_assets","cephalo_analyses","panoramic_analyses","document_archives"}, "RESOURCE_TYPE")
    actual, = one(c, "SELECT patient_id FROM " + offline._id(table) + " WHERE id=?", (rid,), "RESOURCE_MISSING")
    require(actual == pid, "RESOURCE_PATIENT")


def timestamp(raw):
    try:
        v = datetime.fromisoformat(raw)
        return v.astimezone(timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    except (ValueError, TypeError, OverflowError):
        raise ValueError("A3_TIMESTAMP") from None


def mobile(c, now):
    # Conservative restore-preflight policy: expired or partially bound
    # contexts are refused, not purged or reactivated. This is not an IAM oracle.
    count = 0
    for pair, tenant, target, device, kind, resource, created in c.execute(
        "SELECT pairing_id,employer_id,target_user_id,device_id,resource_type,resource_id,created_at FROM mobile_bridge_contexts"
    ):
        owner, user, expiry, used, issued = one(c, "SELECT employer_id,user_id,expires_at,used_at,created_at FROM zka_pairing_tokens WHERE id=?", (pair,), "PAIR_MISSING")
        require((owner,user) == (tenant,target), "PAIR_BINDING")
        emp, active, archived, suspended, approval = one(c, "SELECT employer_id,is_active,is_archived,is_suspended,approval_status FROM users WHERE id=?", (target,), "TARGET_MISSING")
        require((emp if emp else target) == tenant, "TARGET_TENANT")
        require(active == 1 and archived == 0 and suspended == 0 and (target == tenant or approval == "approved"), "TARGET_INACTIVE")
        start,end,context_at = timestamp(issued),timestamp(expiry),timestamp(created)
        require(start <= context_at <= now < end, "PAIR_STALE")
        if device is not None:
            require(used is not None, "DEVICE_WITHOUT_CONSUMPTION")
            require(start <= timestamp(used) <= now and timestamp(used) < end, "PAIR_CONSUMPTION_TIME")
            du,dt,revoked = one(c, "SELECT user_id,employer_id,revoked_at FROM mobile_paired_devices WHERE device_id=?", (device,), "DEVICE_MISSING")
            require((du,dt) == (target,tenant), "DEVICE_BINDING")
            require(revoked is None, "DEVICE_REVOKED")
        else:
            require(used is None, "CONSUMED_UNBOUND")
        if kind == "patient":
            patient(c,resource,tenant,True)
        elif kind in ("panoramic","document"):
            table = {"panoramic":"panoramic_analyses","document":"document_archives"}[kind]
            pid, = one(c, "SELECT patient_id FROM " + offline._id(table) + " WHERE id=?", (resource,), "RESOURCE_MISSING")
            patient(c,pid,tenant,True)
            if kind == "document":
                status, = one(c,"SELECT status FROM document_archives WHERE id=?",(resource,),"RESOURCE_MISSING")
                require(status == "ACTIF","DOCUMENT_INACTIVE")
        elif kind == "appointment":
            pid, owner = one(c,"SELECT patient_id,employer_id FROM appointments WHERE id=?",(resource,),"RESOURCE_MISSING")
            require(owner == tenant,"APPOINTMENT_TENANT")
            if pid is not None:
                patient(c,pid,tenant,True)
        else:
            raise ValueError("A3_RESOURCE_TYPE")
        count += 1
    return count


def clinical(c):
    counts = {"asset_parent":0,"document_analysis":0,"trash":0,"ortho_evidence":0}
    for tenant,pid,parent in c.execute("SELECT employer_id,patient_id,parent_asset_id FROM clinical_assets"):
        patient(c,pid,tenant)
        if parent is not None:
            same_patient(c,"clinical_assets",parent,pid)
            owner, = one(c,"SELECT employer_id FROM clinical_assets WHERE id=?",(parent,),"RESOURCE_MISSING")
            require(owner == tenant,"ASSET_PARENT_TENANT")
            counts["asset_parent"] += 1
    for pid,aid,raw in c.execute("SELECT patient_id,analysis_id,clinical_data FROM document_archives"):
        if aid is not None:
            same_patient(c,"cephalo_analyses",aid,pid)
            counts["document_analysis"] += 1
        # Only the explicitly known top-level reference; other JSON is not certified.
        if raw is not None:
            try:
                obj = json.loads(raw)
            except (TypeError,ValueError):
                raise ValueError("A3_DOCUMENT_JSON") from None
            if isinstance(obj,dict) and obj.get("cephalo_analysis_id") is not None:
                ref = obj["cephalo_analysis_id"]
                require(type(ref) is int and ref > 0,"DOCUMENT_JSON_REFERENCE")
                same_patient(c,"cephalo_analyses",ref,pid)
                require(aid is None or aid == ref,"DOCUMENT_REFERENCE_CONFLICT")
    for modality,aid,pid in c.execute("SELECT modality,analysis_id,patient_id FROM imaging_trash_records"):
        require(modality in ("cephalo","panoramic"),"TRASH_MODALITY")
        patient(c,pid)
        same_patient(c,{"cephalo":"cephalo_analyses","panoramic":"panoramic_analyses"}[modality],aid,pid)
        counts["trash"] += 1
    for tp,tenant,pid,asset,ceph,pano in c.execute("SELECT ortho_timepoint_id,employer_id,patient_id,clinical_asset_id,cephalo_analysis_id,panoramic_analysis_id FROM ortho_timepoint_evidences"):
        patient(c,pid,tenant)
        case,to,pp = one(c,"SELECT ortho_case_id,employer_id,patient_id FROM ortho_timepoints WHERE id=?",(tp,),"TIMEPOINT_MISSING")
        require((to,pp)==(tenant,pid),"TIMEPOINT_BINDING")
        co,cp = one(c,"SELECT employer_id,patient_id FROM ortho_cases WHERE id=?",(case,),"CASE_MISSING")
        require((co,cp)==(tenant,pid),"CASE_BINDING")
        refs = [(t,r) for t,r in zip(("clinical_assets","cephalo_analyses","panoramic_analyses"),(asset,ceph,pano)) if r is not None]
        require(len(refs)==1,"EVIDENCE_CARDINALITY")
        same_patient(c,refs[0][0],refs[0][1],pid)
        if asset is not None:
            ao, = one(c,"SELECT employer_id FROM clinical_assets WHERE id=?",(asset,),"RESOURCE_MISSING")
            require(ao==tenant,"EVIDENCE_ASSET_TENANT")
        counts["ortho_evidence"] += 1
    return counts


def consent(c, files, now):
    """Historical evidence integrity, not current access or legal signature validity."""
    from fastapi import HTTPException
    from backend.services.patient_signature_png import validate_patient_signature_png
    counts = {"consent_requests":0,"consent_evidence":0}
    for rid,tenant,pid,doc,share,group,version,digest,size,status,created,expires,revoked in c.execute(
        "SELECT id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at,revoked_at FROM patient_companion_consent_requests"
    ):
        patient(c,pid,tenant)
        st,sp,kind,resource,grant_at,grant_revoked = one(c,
            "SELECT employer_id,patient_id,resource_type,resource_id,created_at,revoked_at FROM patient_companion_share_grants WHERE id=?", (share,), "CONSENT_SHARE_MISSING")
        require((st,sp,kind,resource)==(tenant,pid,"document",doc),"CONSENT_SHARE_BINDING")
        dp,dg,dv,dh,ds,path = one(c,
            "SELECT patient_id,document_group_id,version_number,file_hash,file_size,file_path FROM document_archives WHERE id=?", (doc,), "CONSENT_DOCUMENT_MISSING")
        require(dp==pid,"CONSENT_DOCUMENT_PATIENT")
        require((group,version,digest,size)==(dg,dv,dh,ds),"CONSENT_DOCUMENT_VERSION")
        rel=offline._reference_path(path,"")
        require(files.get(rel)==[size,digest],"CONSENT_DOCUMENT_BYTES")
        born=timestamp(created)
        require(timestamp(grant_at)<=born<=now,"CONSENT_CREATION_TIME")
        require(expires is None or born<timestamp(expires),"CONSENT_EXPIRY_TIME")
        require(status in ("PENDING","SIGNED","REVOKED"),"CONSENT_STATE")
        require((revoked is not None)==(status=="REVOKED"),"CONSENT_REVOCATION_STATE")
        require(revoked is None or born<=timestamp(revoked)<=now,"CONSENT_REVOCATION_TIME")
        proofs=c.execute("SELECT access_id,employer_id,patient_id,signature_png,signature_sha256,signature_size,signed_at FROM patient_companion_consent_evidence WHERE consent_request_id=?",(rid,)).fetchmany(2)
        require(len(proofs)==(1 if status=="SIGNED" else 0),"CONSENT_EVIDENCE_STATE")
        if proofs:
            access,et,ep,png,sha,n,signed=proofs[0]
            require((et,ep)==(tenant,pid),"CONSENT_EVIDENCE_BINDING")
            identity,at,ap,access_at,access_revoked=one(c,
                "SELECT identity_id,employer_id,patient_id,created_at,revoked_at FROM patient_companion_accesses WHERE id=?",(access,),"CONSENT_ACCESS_MISSING")
            require((at,ap)==(tenant,pid),"CONSENT_ACCESS_BINDING")
            identity_at,identity_revoked=one(c,"SELECT created_at,revoked_at FROM patient_companion_identities WHERE id=?",(identity,),"CONSENT_IDENTITY_MISSING")
            when=timestamp(signed)
            require(max(born,timestamp(access_at),timestamp(identity_at))<=when<=now,"CONSENT_SIGNED_TIME")
            require(expires is None or when<timestamp(expires),"CONSENT_SIGNED_EXPIRED")
            # Later revocation preserves historical evidence; earlier revocation invalidates it.
            for cutoff in (grant_revoked,access_revoked,identity_revoked):
                require(cutoff is None or when<timestamp(cutoff),"CONSENT_SIGNED_REVOKED")
            require(isinstance(png,bytes) and 0<len(png)<=2*1024*1024 and len(png)==n,"CONSENT_SIGNATURE_SIZE")
            require(hashlib.sha256(png).hexdigest()==sha,"CONSENT_SIGNATURE_HASH")
            try:
                validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(png).decode("ascii"))
            except HTTPException:
                raise ValueError("A3_CONSENT_SIGNATURE_PNG") from None
            counts["consent_evidence"]+=1
        counts["consent_requests"]+=1
    return counts


def photos(c,now,files,media):
    from backend.services import patient_companion_emergency_photo as pc
    from backend.services import clinical_asset_storage as storage
    from backend.services import backup_pair_lab as pair
    counts={"photo_partial":0,"photo_assembled":0,"photo_received":0}
    for uid,public,access,tenant,pid,digest,size,n,status,asset,created,updated,expires,completed in c.execute(
        "SELECT id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,asset_id,created_at,updated_at,expires_at,completed_at FROM patient_companion_emergency_photo_uploads"
    ):
        patient(c,pid,tenant)
        identity,at,ap,access_at,revoked=one(c,"SELECT identity_id,employer_id,patient_id,created_at,revoked_at FROM patient_companion_accesses WHERE id=?",(access,),"PHOTO_ACCESS_MISSING")
        require((at,ap)==(tenant,pid),"PHOTO_ACCESS_BINDING")
        identity_at,identity_revoked=one(c,"SELECT created_at,revoked_at FROM patient_companion_identities WHERE id=?",(identity,),"PHOTO_IDENTITY_MISSING")
        require(pc._valid_uuid(public)==public,"PHOTO_UUID")
        require(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) is not None,"PHOTO_DIGEST_FORMAT")
        require(type(size) is int and 0<size<=pc.CLINICAL_PHOTO_MAX_BYTES and type(n) is int and 0<n<=pc.PC07_MAX_CHUNKS and n==(size+pc.PC07_CHUNK_BYTES-1)//pc.PC07_CHUNK_BYTES,"PHOTO_GEOMETRY")
        start,last,deadline=timestamp(created),timestamp(updated),timestamp(expires)
        require(max(timestamp(access_at),timestamp(identity_at))<=start<=last<=now and start<deadline,"PHOTO_TIME")
        require(status in ("UPLOADING","RECEIVED"),"PHOTO_STATE")
        chunks=c.execute("SELECT chunk_index,chunk_sha256,content,created_at FROM patient_companion_emergency_photo_chunks WHERE upload_id=? ORDER BY chunk_index",(uid,)).fetchmany(n+1)
        require(len(chunks)<=n,"PHOTO_CHUNK_COUNT")
        if status=="RECEIVED":
            require(asset is not None and completed is not None and not chunks,"PHOTO_RECEIVED_STATE")
            when=timestamp(completed)
            require(start<=when<=last and when<deadline,"PHOTO_COMPLETION_TIME")
            for cutoff in (revoked,identity_revoked):
                require(cutoff is None or when<timestamp(cutoff),"PHOTO_REVOKED")
            owner,ap,kind,source,ref,prov,key,fmt,sha,byte_size,stored=one(c,
                "SELECT employer_id,patient_id,asset_type,source_kind,source_ref,provenance_json,storage_key,storage_format,sha256,byte_size,stored_at FROM clinical_assets WHERE id=?",(asset,),"PHOTO_ASSET_MISSING")
            require((owner,ap)==(tenant,pid),"PHOTO_ASSET_BINDING")
            require((kind,source,ref)==("PHOTO","DEVICE_CAPTURE","PATIENT_COMPANION_EMERGENCY_PHOTO"),"PHOTO_ASSET_KIND")
            try:
                provenance=json.loads(prov)
            except (TypeError,ValueError):
                raise ValueError("A3_PHOTO_PROVENANCE") from None
            require(isinstance(provenance,dict) and all(provenance.get(k)==v for k,v in {"ingestion_channel":"PATIENT_COMPANION","capture_kind":"EMERGENCY_PHOTO","upload_id":public}.items()),"PHOTO_PROVENANCE")
            require(fmt=="AESGCM_V1" and isinstance(sha,str) and re.fullmatch(r"[0-9a-f]{64}",sha) is not None and type(byte_size) is int and 0<byte_size<=pc.CLINICAL_PHOTO_MAX_BYTES and stored is not None and key==storage._storage_key(tenant,sha),"PHOTO_ASSET_STORAGE")
            require(key in files,"PHOTO_MEDIA_MISSING")
            try:
                storage._read_verified_path(media/pair._safe_name(key),employer_id=tenant,digest=sha,byte_size=byte_size)
            except (storage.ClinicalAssetStorageError,OSError):
                raise ValueError("A3_PHOTO_MEDIA_INTEGRITY") from None
            # Original object digest cannot be recomputed after normalization and chunk deletion.
            counts["photo_received"]+=1
            continue
        require(asset is None and completed is None,"PHOTO_UPLOADING_STATE")
        require(now<deadline,"PHOTO_EXPIRED")
        require(revoked is None and identity_revoked is None,"PHOTO_REVOKED")
        seen=set()
        assembled=hashlib.sha256()
        total=0
        for index,sha,payload,chunk_at in chunks:
            require(type(index) is int and 0<=index<n and index not in seen,"PHOTO_CHUNK_INDEX")
            seen.add(index)
            require(start<=timestamp(chunk_at)<=last,"PHOTO_CHUNK_TIME")
            require(isinstance(payload,bytes) and 0<len(payload)<=pc.PC07_CHUNK_BYTES+64,"PHOTO_CHUNK_ENVELOPE")
            try:
                raw=pc._decrypt_chunk(payload,access_id=access,upload_id=public,chunk_index=index)
            except storage.ClinicalAssetStorageError:
                raise ValueError("A3_PHOTO_CHUNK_AUTH") from None
            expected=pc.PC07_CHUNK_BYTES if index<n-1 else size-pc.PC07_CHUNK_BYTES*(n-1)
            require(len(raw)==expected,"PHOTO_CHUNK_SIZE")
            require(hashlib.sha256(raw).hexdigest()==sha,"PHOTO_CHUNK_HASH")
            assembled.update(raw)
            total+=len(raw)
        if len(seen)==n:
            require(total==size and assembled.hexdigest()==digest,"PHOTO_OBJECT_HASH")
            counts["photo_assembled"]+=1
        else:
            # Out-of-order arrival and gaps are legitimate; object hash not yet provable.
            counts["photo_partial"]+=1
    require(c.execute("SELECT 1 FROM patient_companion_emergency_photo_chunks ch LEFT JOIN patient_companion_emergency_photo_uploads u ON u.id=ch.upload_id WHERE u.id IS NULL LIMIT 1").fetchone() is None,"PHOTO_CHUNK_ORPHAN")
    return counts


def validate(c,now,files,media):
    require(c.execute("PRAGMA query_only").fetchone()==(1,),"QUERY_ONLY_REQUIRED")
    require(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"INTEGRITY")
    result=clinical(c)
    result["mobile"]=mobile(c,now)
    result.update(consent(c,files,now))
    result.update(photos(c,now,files,media))
    require(c.execute("PRAGMA foreign_key_check").fetchone() is None,"FK")
    return result


def mark(label):
    print("J44A3_"+label+"_PASS",flush=True)


def semantic_schema(physical):
    result={}
    for name,table in physical.items():
        groups={}
        for fk in table["foreign_keys"]:
            groups.setdefault(fk["id"],[]).append({k:v for k,v in fk.items() if k!="id"})
        ordered=[]
        for group in groups.values():
            group.sort(key=lambda f:f["seq"])
            require([f["seq"] for f in group]==list(range(len(group))),"SCHEMA_FK_SEQUENCE")
            ordered.append(group)
        result[name]={"columns":table["columns"],"foreign_keys":sorted(ordered,key=canonical)}
    return result


def schema_hash(v):
    return hashlib.sha256(canonical(v).encode("ascii")).hexdigest()


def check_schema(physical):
    require(set(physical)==REGISTRY|{"mobile_bridge_contexts"},"SCHEMA_TABLES")
    semantic=semantic_schema(physical)
    require(sum(len(t["columns"]) for t in physical.values())==1328,"SCHEMA_COLUMNS")
    require(sum(len(t["foreign_keys"]) for t in physical.values())==269,"SCHEMA_FK_COUNT")
    differing=sorted(name for name,t in semantic.items() if schema_hash(t)!=SCHEMA_TABLE_SHA.get(name))
    # Only schema metadata hashes and allowlisted table identifiers in logs.
    print("J44A3_SCHEMA_RAW_SHA "+schema_hash(physical),flush=True)
    print("J44A3_SCHEMA_SEMANTIC_SHA "+schema_hash(semantic),flush=True)
    print("J44A3_SCHEMA_DIFFERING_TABLES "+canonical(differing),flush=True)
    require(not differing and schema_hash(semantic)==SCHEMA_SEMANTIC_SHA,"SCHEMA_SEMANTIC_HASH")
    # Prove arbitrary FK group renumbering is harmless while real changes fail.
    import copy
    relabeled=copy.deepcopy(physical)
    for table in relabeled.values():
        for fk in table["foreign_keys"]:
            fk["id"]=1000-fk["id"]
        table["foreign_keys"].reverse()
    require(semantic_schema(relabeled)==semantic,"SCHEMA_FK_RELABEL")
    changed=copy.deepcopy(physical)
    changed["station_print_claim_events"]["foreign_keys"][0]["on_delete"]="RESTRICT" if changed["station_print_claim_events"]["foreign_keys"][0]["on_delete"]!="RESTRICT" else "CASCADE"
    require(schema_hash(semantic_schema(changed))!=SCHEMA_SEMANTIC_SHA,"SCHEMA_FK_CHANGE_UNDETECTED")
    changed=copy.deepcopy(physical)
    links=changed["station_print_claim_events"]["foreign_keys"]
    composite=next(f for f in links if f["seq"]==1)
    composite["id"]=9999
    composite["seq"]=0
    require(schema_hash(semantic_schema(changed))!=SCHEMA_SEMANTIC_SHA,"SCHEMA_COMPOSITE_SPLIT_UNDETECTED")
    changed=copy.deepcopy(physical)
    changed["patients"]["columns"][0]["not_null"]=not changed["patients"]["columns"][0]["not_null"]
    require(schema_hash(semantic_schema(changed))!=SCHEMA_SEMANTIC_SHA,"SCHEMA_COLUMN_CHANGE_UNDETECTED")
    mark("R3_SCHEMA_FK_RELABEL_AND_NEGATIVES")


def main():
    root,db,media=offline.guard()
    from backend import database, models
    from backend.core.key_material import sqlcipher_passphrase
    from backend.services import backup_pair_lab as pair
    from sqlcipher3 import dbapi2 as sqlcipher
    from backend.scripts.ci_v15_lot04_j4a_receipts import _make_user,_make_patient
    key=sqlcipher_passphrase()
    with offline.exclusive(8765):
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            physical=describe(c)
        check_schema(physical)
        mark("EXACT_130_SCHEMA")
        seed()
        from PIL import Image
        from backend.models_media_core import ClinicalAsset
        from backend.services import patient_companion_emergency_photo as pc
        from backend.services.clinical_photo_normalization import normalize_clinical_photo
        from backend.services.clinical_asset_storage import store_clinical_asset_bytes
        upload_public="00000000-0000-4000-8000-000000000907"
        out=io.BytesIO()
        Image.frombytes("RGB",(192,192),random.Random(707).randbytes(192*192*3)).save(out,format="PNG")
        photo_raw=out.getvalue()
        parts=[photo_raw[i:i+pc.PC07_CHUNK_BYTES] for i in range(0,len(photo_raw),pc.PC07_CHUNK_BYTES)]
        require(len(parts)==2,"PHOTO_FIXTURE_GEOMETRY")
        photo_digest=hashlib.sha256(photo_raw).hexdigest()
        normalized=normalize_clinical_photo(photo_raw)
        require(hashlib.sha256(normalized).hexdigest()!=photo_digest,"PHOTO_NORMALIZATION_FIXTURE")
        with database.SessionLocal() as session:
            owner=session.query(models.Patient).one()
            completed_asset=ClinicalAsset(employer_id=owner.employer_id,patient_id=owner.id,asset_type="PHOTO",source_kind="DEVICE_CAPTURE",source_ref="PATIENT_COMPANION_EMERGENCY_PHOTO",provenance_json={"ingestion_channel":"PATIENT_COMPANION","capture_kind":"EMERGENCY_PHOTO","upload_id":upload_public})
            session.add(completed_asset)
            session.flush()
            store_clinical_asset_bytes(session,employer_id=owner.employer_id,patient_id=owner.id,asset_id=completed_asset.id,content=normalized)
            completed_id=completed_asset.id
            completed_key=completed_asset.storage_key
            session.commit()
        with database.SessionLocal() as session:
            other_owner=_make_user(session,"j44a3-other@example.invalid")
            _make_patient(session,other_owner.id,"J44A3-OTHER")
            session.commit()
        database.engine.dispose()
        offline._sidecars(db)
        with closing(offline._conn(db,key)) as c:
            tenant,pid=c.execute("SELECT employer_id,id FROM patients ORDER BY id LIMIT 1").fetchone()
            other,otherpid=c.execute("SELECT employer_id,id FROM patients ORDER BY id DESC LIMIT 1").fetchone()
            pano,=c.execute("SELECT id FROM panoramic_analyses").fetchone()
            ceph,=c.execute("SELECT id FROM cephalo_analyses").fetchone()
            doc,=c.execute("SELECT id FROM document_archives").fetchone()
            asset,=c.execute("SELECT id FROM clinical_assets WHERE source_ref='PATIENT_PROFILE_PHOTO'").fetchone()
            public_id,=c.execute("SELECT public_id FROM cabinet_configs WHERE owner_id=?",(tenant,)).fetchone()
            group,version,digest,size=c.execute("SELECT document_group_id,version_number,file_hash,file_size FROM document_archives WHERE id=?",(doc,)).fetchone()
        require(tenant!=other and pid!=otherpid,"FIXTURE_ISOLATION")
        refs,files=offline.references(db,media,key)
        require(len(refs)==8 and len(files)==8 and refs["clinical_assets.storage_key"]==2,"MEDIA_ORACLE")
        offline._sidecars(db)
        original=pair.archive._sha256(db)
        mark("ORIGINAL_MEDIA_REFERENCES")

        def write(path,actions):
            with closing(sqlcipher.connect(path.as_uri()+"?mode=rw",uri=True)) as c:
                c.execute("PRAGMA key = '"+key.replace("'","''")+"'")
                # Only intentional fault injection into disposable copies.
                c.execute("PRAGMA foreign_keys=OFF")
                for sql,args in actions:
                    c.execute(sql,args)
                c.commit()

        base=[
            ("INSERT INTO zka_pairing_tokens(id,token,employer_id,user_id,public_id,master_key,role,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?)",(901,"c.fixture-inert",tenant,tenant,public_id,"0"*64,"dentiste",FUTURE,PAST)),
            ("INSERT INTO mobile_bridge_contexts(id,context_key,pairing_id,employer_id,target_user_id,resource_type,resource_id,created_at) VALUES (?,?,?,?,?,?,?,?)",(901,"fixture-inert",901,tenant,tenant,"patient",pid,PAST)),
            ("INSERT INTO imaging_trash_records(id,modality,analysis_id,patient_id,deleted_at) VALUES (?,?,?,?,?)",(901,"cephalo",ceph,pid,PAST)),
            ("INSERT INTO ortho_cases(id,employer_id,patient_id,started_at,lifecycle_status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(901,tenant,pid,PAST,"ACTIVE",PAST,PAST)),
            ("INSERT INTO ortho_timepoints(id,ortho_case_id,employer_id,patient_id,ordinal,occurred_at,created_at) VALUES (?,?,?,?,?,?,?)",(901,901,tenant,pid,0,PAST,PAST)),
            ("INSERT INTO ortho_timepoint_evidences(id,ortho_timepoint_id,employer_id,patient_id,clinical_asset_id,created_at) VALUES (?,?,?,?,?,?)",(901,901,tenant,pid,asset,PAST)),
            ("UPDATE document_archives SET analysis_id=?,clinical_data=? WHERE id=?",(ceph,json.dumps({"cephalo_analysis_id":ceph}),doc)),
        ]
        from PIL import Image, ImageDraw
        from backend.services.patient_signature_png import validate_patient_signature_png
        img=Image.new("RGB",(64,64),"white")
        ImageDraw.Draw(img).line((8,8,50,50),fill="black",width=4)
        out=io.BytesIO()
        img.save(out,format="PNG")
        png=validate_patient_signature_png("data:image/png;base64,"+base64.b64encode(out.getvalue()).decode("ascii"))
        png_sha=hashlib.sha256(png).hexdigest()
        SIGNED="2030-01-01 11:59:30"
        LATER="2030-01-01 11:59:45"
        BEFORE="2030-01-01 11:59:15"
        consent_base=[
            ("INSERT INTO patient_companion_identities(id,provider,subject,created_at) VALUES (?,?,?,?)",(901,"firebase","synthetic-only",PAST)),
            ("INSERT INTO patient_companion_accesses(id,public_id,identity_id,employer_id,patient_id,relationship_type,created_at) VALUES (?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000901",901,tenant,pid,"SELF",PAST)),
            ("INSERT INTO patient_companion_share_grants(id,public_id,employer_id,patient_id,resource_type,resource_id,created_at) VALUES (?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000902",tenant,pid,"document",doc,PAST)),
            ("INSERT INTO patient_companion_consent_requests(id,public_id,employer_id,patient_id,document_id,share_grant_id,document_group_id,document_version,document_file_hash,document_file_size,status,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000903",tenant,pid,doc,901,group,version,digest,size,"SIGNED",PAST,FUTURE)),
            ("INSERT INTO patient_companion_consent_evidence(id,public_id,consent_request_id,access_id,employer_id,patient_id,signature_png,signature_sha256,signature_size,signed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(901,"00000000-0000-4000-8000-000000000904",901,901,tenant,pid,png,png_sha,len(png),SIGNED)),
        ]
        appointment=[
            ("INSERT INTO appointments(id,clinical_revision,patient_id,datetime_start,duration_minutes,status,scheduling_type,reminder_sent,employer_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(901,0,pid,FUTURE,30,"PREVU","EXACT_TIME",0,tenant,PAST)),
            ("UPDATE mobile_bridge_contexts SET resource_type='appointment',resource_id=901",()),
        ]
        def parent_for(owner,p):
            return [
                ("INSERT INTO clinical_assets(id,employer_id,patient_id,asset_type,source_kind,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(902,owner,p,"PHOTO","UPLOAD",PAST,PAST)),
                ("UPDATE clinical_assets SET parent_asset_id=902 WHERE id=?",(asset,)),
            ]
        bound=[
            ("UPDATE zka_pairing_tokens SET used_at=? WHERE id=901",(PAST,)),
            ("INSERT INTO mobile_paired_devices(device_id,user_id,employer_id,client_public_key_hex,refresh_jti,created_at,last_seen_at) VALUES (?,?,?,?,?,?,?)",("fixture-device",tenant,tenant,"0"*130,"fixture-inert",PAST,PAST)),
            ("UPDATE mobile_bridge_contexts SET device_id=? WHERE id=901",("fixture-device",)),
        ]
        def read(path, media_files, media_root):
            with closing(offline._conn(path,key)) as c:
                return validate(c,NOW,media_files,media_root)

        def case(label,actions,error=None,use_bound=False,expected=None,corrupt_media=False,clinical_only=False,corrupt_asset=False,missing_asset=False):
            with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
                copy=Path(tmp)/"fixture.db"
                shutil.copyfile(db,copy)
                write(copy,base+consent_base+(bound if use_bound else [])+actions)
                offline._sidecars(copy)
                fingerprint=pair.archive._sha256(copy)
                media_files=files
                media_root=media
                if corrupt_media or corrupt_asset or missing_asset:
                    copied_media=Path(tmp)/"media"
                    shutil.copytree(media,copied_media)
                    if corrupt_media:
                        (copied_media/"documents/fake.pdf").write_bytes(b"%PDF-1.4\n% ALTERED SYNTHETIC\n")
                    elif corrupt_asset:
                        target=copied_media/completed_key
                        original_blob=target.read_bytes()
                        target.write_bytes(original_blob[:-1]+bytes([original_blob[-1]^1]))
                    else:
                        (copied_media/completed_key).unlink()
                    media_root=copied_media
                    media_files=pair._inventory(copied_media)
                if clinical_only:
                    with closing(offline._conn(copy,key)) as c:
                        expected_error(lambda:clinical(c),"A3_"+error)
                elif error:
                    expected_error(lambda:read(copy,media_files,media_root),"A3_"+error)
                else:
                    oracle={"asset_parent":0,"document_analysis":1,"trash":1,"ortho_evidence":1,"mobile":1,"consent_requests":1,"consent_evidence":1,"photo_partial":0,"photo_assembled":0,"photo_received":0}
                    oracle.update(expected or {})
                    require(read(copy,media_files,media_root)==oracle,"POSITIVE_ORACLE")
                offline._sidecars(copy)
                require(pair.archive._sha256(copy)==fingerprint,"FIXTURE_MUTATED")
                mark(label)

        case("PENDING_CONTEXT",[])
        case("BOUND_CONTEXT",[],use_bound=True)
        case("PANORAMIC_CONTEXT",[("UPDATE mobile_bridge_contexts SET resource_type='panoramic',resource_id=?",(pano,))])
        case("DOCUMENT_CONTEXT",[("UPDATE mobile_bridge_contexts SET resource_type='document',resource_id=?",(doc,))])
        case("ORPHAN_PAIR",[("UPDATE mobile_bridge_contexts SET pairing_id=999999",())],"PAIR_MISSING")
        case("PAIR_TENANT_MISMATCH",[("UPDATE zka_pairing_tokens SET employer_id=? WHERE id=901",(other,))],"PAIR_BINDING")
        case("PAIR_USER_MISMATCH",[("UPDATE zka_pairing_tokens SET user_id=? WHERE id=901",(other,))],"PAIR_BINDING")
        case("EXPIRED_PAIR",[("UPDATE zka_pairing_tokens SET expires_at=? WHERE id=901",(PAST,))],"PAIR_STALE")
        case("REVOKED_DEVICE",[("UPDATE mobile_paired_devices SET revoked_at=?",(PAST,))],"DEVICE_REVOKED",True)
        case("DEVICE_TENANT_MISMATCH",[("UPDATE mobile_paired_devices SET employer_id=?",(other,))],"DEVICE_BINDING",True)
        case("ORPHAN_DEVICE",[("UPDATE mobile_bridge_contexts SET device_id='missing'",())],"DEVICE_MISSING",True)
        case("CONSUMED_UNBOUND",[("UPDATE zka_pairing_tokens SET used_at=? WHERE id=901",(PAST,))],"CONSUMED_UNBOUND")
        case("ORPHAN_PATIENT",[("UPDATE mobile_bridge_contexts SET resource_id=999999",())],"PATIENT_MISSING")
        case("CROSS_TENANT_PATIENT",[("UPDATE mobile_bridge_contexts SET resource_id=?",(otherpid,))],"PATIENT_TENANT")
        case("UNKNOWN_RESOURCE",[("UPDATE mobile_bridge_contexts SET resource_type='unknown'",())],"RESOURCE_TYPE")
        case("ORPHAN_POLYMORPHIC",[("UPDATE mobile_bridge_contexts SET resource_type='panoramic',resource_id=999999",())],"RESOURCE_MISSING")
        case("TRASH_WRONG_PATIENT",[("UPDATE imaging_trash_records SET patient_id=?",(otherpid,))],"RESOURCE_PATIENT")
        case("TRASH_UNKNOWN_MODALITY",[("UPDATE imaging_trash_records SET modality='unknown'",())],"TRASH_MODALITY")
        case("ORTHO_WRONG_PATIENT",[("UPDATE ortho_timepoints SET patient_id=?",(otherpid,))],"TIMEPOINT_BINDING")
        case("ORTHO_CASE_TENANT",[("UPDATE ortho_cases SET employer_id=?",(other,))],"CASE_BINDING")
        case("DOCUMENT_JSON_ORPHAN",[("UPDATE document_archives SET clinical_data=?",(json.dumps({"cephalo_analysis_id":999999}),))],"RESOURCE_MISSING")
        case("DOCUMENT_JSON_INVALID",[("UPDATE document_archives SET clinical_data=?",(json.dumps({"cephalo_analysis_id":"1"}),))],"DOCUMENT_JSON_REFERENCE")

        case("R2_SIGNED_CONSENT",[])
        case("R2_PENDING_CONSENT",[("DELETE FROM patient_companion_consent_evidence",()),("UPDATE patient_companion_consent_requests SET status='PENDING'",())],expected={"consent_evidence":0})
        case("R2_REVOKED_PENDING_HISTORY",[("DELETE FROM patient_companion_consent_evidence",()),("UPDATE patient_companion_consent_requests SET status='REVOKED',revoked_at=?",(LATER,))],expected={"consent_evidence":0})
        case("R2_SIGNED_THEN_REVOKED_SHARE_ACCESS_IDENTITY",[("UPDATE patient_companion_share_grants SET revoked_at=?",(LATER,)),("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,)),("UPDATE patient_companion_identities SET revoked_at=?",(LATER,))])
        case("R2_SIGNED_MISSING_EVIDENCE",[("DELETE FROM patient_companion_consent_evidence",())],"CONSENT_EVIDENCE_STATE")
        case("R2_PENDING_WITH_EVIDENCE",[("UPDATE patient_companion_consent_requests SET status='PENDING'",())],"CONSENT_EVIDENCE_STATE")
        case("R2_SIGNED_REVOKED_REQUEST",[("UPDATE patient_companion_consent_requests SET revoked_at=?",(LATER,))],"CONSENT_REVOCATION_STATE")
        case("R2_SHARE_WRONG_TENANT",[("UPDATE patient_companion_share_grants SET employer_id=?",(other,))],"CONSENT_SHARE_BINDING")
        case("R2_SHARE_WRONG_RESOURCE",[("UPDATE patient_companion_share_grants SET resource_id=999999",())],"CONSENT_SHARE_BINDING")
        case("R2_SHARE_WRONG_TYPE",[("UPDATE patient_companion_share_grants SET resource_type='photo'",())],"CONSENT_SHARE_BINDING")
        case("R2_DOCUMENT_WRONG_PATIENT",[("UPDATE patient_companion_consent_requests SET employer_id=?,patient_id=?",(other,otherpid)),("UPDATE patient_companion_share_grants SET employer_id=?,patient_id=?",(other,otherpid))],"CONSENT_DOCUMENT_PATIENT")
        case("R2_DOCUMENT_VERSION_CHANGED",[("UPDATE patient_companion_consent_requests SET document_version=document_version+1",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_GROUP_CHANGED",[("UPDATE patient_companion_consent_requests SET document_group_id='other'",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_HASH_CHANGED",[("UPDATE patient_companion_consent_requests SET document_file_hash=?",("f"*64,))],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_SIZE_CHANGED",[("UPDATE patient_companion_consent_requests SET document_file_size=document_file_size+1",())],"CONSENT_DOCUMENT_VERSION")
        case("R2_DOCUMENT_BYTES_CHANGED",[],"CONSENT_DOCUMENT_BYTES",corrupt_media=True)
        case("R2_EVIDENCE_WRONG_PATIENT",[("UPDATE patient_companion_consent_evidence SET patient_id=?",(otherpid,))],"CONSENT_EVIDENCE_BINDING")
        case("R2_ACCESS_WRONG_TENANT",[("UPDATE patient_companion_accesses SET employer_id=?",(other,))],"CONSENT_ACCESS_BINDING")
        case("R2_ACCESS_ORPHAN",[("UPDATE patient_companion_consent_evidence SET access_id=999999",())],"CONSENT_ACCESS_MISSING")
        case("R2_IDENTITY_ORPHAN",[("UPDATE patient_companion_accesses SET identity_id=999999",())],"CONSENT_IDENTITY_MISSING")
        case("R2_SIGNATURE_HASH",[("UPDATE patient_companion_consent_evidence SET signature_sha256=?",("f"*64,))],"CONSENT_SIGNATURE_HASH")
        case("R2_SIGNATURE_SIZE",[("UPDATE patient_companion_consent_evidence SET signature_size=signature_size+1",())],"CONSENT_SIGNATURE_SIZE")
        bad=b"not a PNG"
        case("R2_NON_PNG_WITH_MATCHING_HASH",[("UPDATE patient_companion_consent_evidence SET signature_png=?,signature_sha256=?,signature_size=?",(bad,hashlib.sha256(bad).hexdigest(),len(bad)))],"CONSENT_SIGNATURE_PNG")
        case("R2_SIGN_AFTER_EXPIRY",[("UPDATE patient_companion_consent_requests SET expires_at=?",(BEFORE,))],"CONSENT_SIGNED_EXPIRED")
        case("R2_SIGN_AFTER_SHARE_REVOKED",[("UPDATE patient_companion_share_grants SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_SIGN_AFTER_ACCESS_REVOKED",[("UPDATE patient_companion_accesses SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_SIGN_AFTER_IDENTITY_REVOKED",[("UPDATE patient_companion_identities SET revoked_at=?",(BEFORE,))],"CONSENT_SIGNED_REVOKED")
        case("R2_APPOINTMENT_CONTEXT",appointment)
        case("R2_APPOINTMENT_WRONG_TENANT",appointment+[("UPDATE appointments SET employer_id=? WHERE id=901",(other,))],"APPOINTMENT_TENANT")
        case("R2_APPOINTMENT_WRONG_PATIENT",appointment+[("UPDATE appointments SET patient_id=? WHERE id=901",(otherpid,))],"PATIENT_TENANT")
        case("R2_PARENT_ASSET",parent_for(tenant,pid),expected={"asset_parent":1})
        case("R2_PARENT_ASSET_WRONG_PATIENT",parent_for(other,otherpid),"RESOURCE_PATIENT")
        case("R2_EVIDENCE_CARDINALITY",[("PRAGMA ignore_check_constraints=ON",()),("UPDATE ortho_timepoint_evidences SET cephalo_analysis_id=?",(ceph,))],"EVIDENCE_CARDINALITY",clinical_only=True)
        case("R2_EVIDENCE_CARDINALITY_NATIVE_INTEGRITY",[("PRAGMA ignore_check_constraints=ON",()),("UPDATE ortho_timepoint_evidences SET cephalo_analysis_id=?",(ceph,))],"INTEGRITY")

        # Native product AEAD, real normalized synthetic JPEG stored under the
        # product media encryption key. No remote handler, network, or activation.
        photo_base=[
            ("INSERT INTO patient_companion_emergency_photo_uploads(id,public_id,access_id,employer_id,patient_id,object_sha256,byte_size,chunk_count,status,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(901,upload_public,901,tenant,pid,photo_digest,len(photo_raw),2,"UPLOADING",PAST,SIGNED,FUTURE)),
        ]
        encrypted=[pc._encrypt_chunk(part,access_id=901,upload_id=upload_public,chunk_index=i) for i,part in enumerate(parts)]
        def chunk(i):
            return ("INSERT INTO patient_companion_emergency_photo_chunks(id,upload_id,chunk_index,chunk_sha256,content,created_at) VALUES (?,?,?,?,?,?)",(901+i,901,i,hashlib.sha256(parts[i]).hexdigest(),encrypted[i],BEFORE))
        full=photo_base+[chunk(1),chunk(0)]
        from lab.lot05_j44full_cohort import campaign
        campaign(root,db,media,key,base[2:]+consent_base+full,
                 tenant,pid,doc,files,validate,NOW,PAST)
        done=photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET status='RECEIVED',asset_id=?,completed_at=?",(completed_id,SIGNED))]
        case("R3_EMPTY_UPLOAD",photo_base,expected={"photo_partial":1})
        case("R3_GAPPED_UPLOAD",photo_base+[chunk(1)],expected={"photo_partial":1})
        case("R3_ASSEMBLED_REVERSE_INSERTION",full,expected={"photo_assembled":1})
        case("R3_RECEIVED_MEDIA",done,expected={"photo_received":1})
        case("R3_RECEIVED_LATER_REVOKED",done+[("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,))],expected={"photo_received":1})
        case("R3_EXPIRED",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET expires_at=?",(LATER,))],"PHOTO_EXPIRED")
        case("R3_REVOKED_UPLOADING",photo_base+[("UPDATE patient_companion_accesses SET revoked_at=?",(LATER,))],"PHOTO_REVOKED")
        case("R3_WRONG_TENANT",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET employer_id=?,patient_id=?",(other,otherpid))],"PHOTO_ACCESS_BINDING")
        case("R3_ORPHAN_ACCESS",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET access_id=999999",())],"PHOTO_ACCESS_MISSING")
        case("R3_WRONG_GEOMETRY",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET chunk_count=1",())],"PHOTO_GEOMETRY")
        case("R3_OUT_OF_RANGE",full+[("UPDATE patient_companion_emergency_photo_chunks SET chunk_index=2 WHERE id=902",())],"PHOTO_CHUNK_INDEX")
        tampered=encrypted[0][:-1]+bytes([encrypted[0][-1]^1])
        case("R3_TAMPERED_CIPHERTEXT",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(tampered,))],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_UPLOAD_AAD",full+[("UPDATE patient_companion_emergency_photo_uploads SET public_id='00000000-0000-4000-8000-000000000908'",())],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_INDEX_AAD",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(encrypted[1],))],"PHOTO_CHUNK_AUTH")
        case("R3_WRONG_ACCESS_AAD",full+[
            ("INSERT INTO patient_companion_identities(id,provider,subject,created_at) VALUES (?,?,?,?)",(902,"firebase","synthetic-other",PAST)),
            ("INSERT INTO patient_companion_accesses(id,public_id,identity_id,employer_id,patient_id,relationship_type,created_at) VALUES (?,?,?,?,?,?,?)",(902,"00000000-0000-4000-8000-000000000909",902,tenant,pid,"SELF",PAST)),
            ("UPDATE patient_companion_emergency_photo_uploads SET access_id=902",())],"PHOTO_CHUNK_AUTH")
        case("R3_CHUNK_HASH",full+[("UPDATE patient_companion_emergency_photo_chunks SET chunk_sha256=? WHERE id=901",("f"*64,))],"PHOTO_CHUNK_HASH")
        short=pc._encrypt_chunk(parts[0][:-1],access_id=901,upload_id=upload_public,chunk_index=0)
        case("R3_CHUNK_SIZE",full+[("UPDATE patient_companion_emergency_photo_chunks SET content=? WHERE id=901",(short,))],"PHOTO_CHUNK_SIZE")
        case("R3_OBJECT_HASH",full+[("UPDATE patient_companion_emergency_photo_uploads SET object_sha256=?",("f"*64,))],"PHOTO_OBJECT_HASH")
        case("R3_ORPHAN_CHUNK",[chunk(0)],"PHOTO_CHUNK_ORPHAN")
        case("R3_RECEIVED_WITH_CHUNK",done+[chunk(0)],"PHOTO_RECEIVED_STATE")
        case("R3_RECEIVED_NO_ASSET",done+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=NULL",())],"PHOTO_RECEIVED_STATE")
        case("R3_UPLOADING_WITH_ASSET",photo_base+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=?",(completed_id,))],"PHOTO_UPLOADING_STATE")
        case("R3_WRONG_ASSET_KIND",done+[("UPDATE patient_companion_emergency_photo_uploads SET asset_id=?",(asset,))],"PHOTO_ASSET_KIND")
        case("R3_WRONG_PROVENANCE",done+[("UPDATE clinical_assets SET provenance_json='{}' WHERE id=?",(completed_id,))],"PHOTO_PROVENANCE")
        case("R3_MISSING_MEDIA",done,"PHOTO_MEDIA_MISSING",missing_asset=True)
        case("R3_CORRUPT_MEDIA",done,"PHOTO_MEDIA_INTEGRITY",corrupt_asset=True)
        case("R3_RECEIVED_WRONG_PATIENT",done+[
            ("INSERT INTO clinical_assets(id,employer_id,patient_id,asset_type,source_kind,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",(903,other,otherpid,"PHOTO","DEVICE_CAPTURE",PAST,PAST)),
            ("UPDATE patient_companion_emergency_photo_uploads SET asset_id=903",())],"PHOTO_ASSET_BINDING")
        with TemporaryDirectory(prefix=".a3-fixture-",dir=root) as tmp:
            copy=Path(tmp)/"fixture.db"
            shutil.copyfile(db,copy)
            write(copy,base)
            expected_error(lambda:offline.inventory(copy,key),"OFFLINE_UNREVIEWED_POPULATED_TABLE:imaging_trash_records")
            mark("UNCHANGED_RESTORE_WHITELIST")
        require(offline.references(db,media,key)==(refs,files),"SOURCE_MEDIA_CHANGED")
        offline._sidecars(db)
        require(pair.archive._sha256(db)==original,"SOURCE_DB_CHANGED")
        mark("SOURCE_DB_MEDIA_UNCHANGED")
    print("J44A3_R3_88_CHECKS_COMPLETE_NOT_RESTORE_QUALIFICATION",flush=True)


if __name__=="__main__":
    main()
