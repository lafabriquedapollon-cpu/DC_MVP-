"""Descriptive geometry preview only: not a protocol reference profile or clinical authority."""
from math import isfinite
from typing import Any, Mapping
from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY
from backend.services.cephalo_typed_read import project_typed_craniom_read_path, deserialize_evidence_snapshot
from backend.services.cephalo_runtime_chain import validate_active_runtime_chain
from backend.services.cephalo_canonical_method_bridge import project_canonical_measurements

# Exact order/identities already declared by the historical COM contract in source.
# No thresholds, private reference profiles or classifications are reconstructed.
COM_RAW_FIELDS = (
 ("M_COM_DC_LEGACY_OVERJET_FH_MM_V1", "Surplomb / Francfort", "mm"),
 ("M_COM_DC_LEGACY_OVERBITE_SCREEN_POSITIVE_Y_FH_MM_V1", "Recouvrement / Francfort (convention historique)", "mm"),
 ("M_IMPA_GOME_DEG_V1", "IMPA / Go-Me", "deg"),
 ("M_COM_DC_LEGACY_U1_FH_PO_OR_DEG_V1", "1 / Francfort", "deg"),
 ("M_INTERINCISAL_DEG_V1", "Angle inter-incisif", "deg"),
 ("M_COM_DC_LEGACY_FMA_PO_OR_DEG_V1", "Plan mandibulaire / Francfort", "deg"),
 ("M_COM_DC_LEGACY_AB_PRIME_PO_OR_MM_V1", "A-B projeté / Francfort", "mm"),
 ("M_COM_DC_LEGACY_A_NPERP_PO_OR_MM_V1", "A / N-perpendiculaire", "mm"),
 ("M_COM_DC_LEGACY_B_NPERP_PO_OR_MM_V1", "B / N-perpendiculaire", "mm"),
 ("M_COM_DC_LEGACY_S_NPERP_DEPTH_PO_OR_MM_V1", "Profondeur faciale S / N-perpendiculaire", "mm"),
)

def com_raw_draft_rows(draft: Mapping[str, Any], *, patient_id: int, is_pre_bilan: bool, projection: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Only expose geometry after the existing patient/case/chain checks.
    The R17 authoritative projection remains unchanged. Product caller binding
    and clinical validation are explicitly outside this isolated preview.
    """
    if not is_pre_bilan or projection.get("document_state")!="INCOMPLETE" or projection.get("clinical_validation_available") is not False:
        raise ValueError("Mesures COM descriptives réservées au pré-bilan non validé.")
    if set(draft)!={"patient_id","analysis_id","case_id","revision","angles_data"}:
        raise ValueError("Contrat du pré-bilan COM incompatible.")
    if type(patient_id) is not int or patient_id<=0 or type(draft["patient_id"]) is not int or draft["patient_id"]!=patient_id or projection.get("patient_id")!=patient_id:
        raise ValueError("Identité du pré-bilan incohérente.")
    if type(draft["analysis_id"]) is not int or draft["analysis_id"]<=0 or draft["analysis_id"]!=projection.get("analysis_id"):
        raise ValueError("Étude du pré-bilan incohérente.")
    payload=draft["angles_data"]
    if not isinstance(payload,dict):raise ValueError("Graphe typé requis.")
    graph_payload=payload.get(EVIDENCE_GRAPH_KEY)
    if not isinstance(graph_payload,dict):raise ValueError("Graphe typé requis.")
    if not isinstance(draft["case_id"],str) or not draft["case_id"] or draft["case_id"]!=graph_payload.get("case_id"):
        raise ValueError("Cas COM incohérent.")
    if type(draft["revision"]) is not int or draft["revision"]<=0 or draft["revision"]!=graph_payload.get("revision"):
        raise ValueError("Révision COM incohérente.")
    if projection.get("analysis_revision") is not None and projection["analysis_revision"]!=draft["revision"]:
        raise ValueError("Révision du pré-bilan incohérente.")
    project_typed_craniom_read_path(payload,patient_id=patient_id)
    chain=validate_active_runtime_chain(graph_payload,deserialize_evidence_snapshot(graph_payload))
    canonical=project_canonical_measurements(chain.measurements.values())["measurements"]
    indexed={r["canonical_measurement_id"]:r for r in canonical}
    result=[]
    for ref,title,unit in COM_RAW_FIELDS:
        row=indexed.get(ref)
        status=row["availability_status"] if row else "MISSING"
        value=row.get("value") if row and status=="AVAILABLE" else None
        if status=="AVAILABLE" and (row.get("unit")!=unit or isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value)):
            raise ValueError("Valeur COM canonique incohérente.")
        result.append({"canonical_measurement_id":ref,"label":title,"value":value,"unit":unit,"availability_status":status,"measurement_refs":list(row.get("measurement_refs",[])) if row else []})
    return result
