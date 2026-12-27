"""Internal presentation binding for the manual pre-bilan appendix.

The ordinary route's existing patient permission and bound-revision check remain
mandatory. This adapter neither grants access nor authorizes archive/diagnosis.
"""
from copy import deepcopy
from backend.services.cephalo_runtime_evidence import EVIDENCE_GRAPH_KEY
from backend.services.cephalo_manual_draft import manual_draft_groups

def prepare_bound_manual_source(*,selected,expected_revision,patient_id,analysis_id,results,projection,is_pre_bilan):
    if is_pre_bilan is not True or projection.get('document_state')!='INCOMPLETE' or projection.get('clinical_validation_available') is not False:
        raise ValueError('Observations manuelles réservées au pré-bilan non validé.')
    if type(patient_id) is not int or patient_id<=0 or type(analysis_id) is not int or analysis_id<=0 or selected.patient_id!=patient_id or selected.id!=analysis_id:
        raise ValueError('Source de pré-bilan différente de la sélection.')
    if projection.get('patient_id')!=patient_id or projection.get('analysis_id')!=analysis_id:
        raise ValueError('Identité de projection différente.')
    if type(expected_revision) is not int or expected_revision<=0 or projection.get('analysis_revision')!=expected_revision or projection.get('active_runtime_chain_verified') is not True:
        raise ValueError('Révision scientifique de pré-bilan non vérifiée.')
    stored=selected.angles_data
    if not isinstance(stored,dict) or not isinstance(results,dict):
        raise ValueError('Source persistée indisponible.')
    graph=stored.get(EVIDENCE_GRAPH_KEY)
    if not isinstance(graph,dict) or graph.get('revision')!=expected_revision or results.get(EVIDENCE_GRAPH_KEY)!=graph:
        raise ValueError('Graphe de pré-bilan différent de celui de la sélection.')
    clinical=stored.get('clinical_data')
    if not isinstance(clinical,dict) or not isinstance(clinical.get('pre_diagnostic_v1'),dict):
        raise ValueError('Observations manuelles persistées indisponibles.')
    draft={'patient_id':patient_id,'analysis_id':analysis_id,'observations':deepcopy(clinical['pre_diagnostic_v1'])}
    # Validate the exact descriptive-only contract before the generator;
    # request-overlaid clinical_data is deliberately never used for the appendix.
    manual_draft_groups(draft,patient_id=patient_id,is_pre_bilan=True,projection=projection)
    return draft

def select_persisted_pre_bilan_source(selected,revision,*,archive):
    """Called only after the existing route has bound patient, study and revision."""
    if archive is not False:
        return None
    stored=selected.angles_data
    if not isinstance(stored,dict):
        return None
    clinical=stored.get('clinical_data')
    if not isinstance(clinical,dict) or clinical.get('pre_diagnostic_v1') is None:
        return None
    # Present but incompatible observations are not silently omitted: the
    # factory's strict validation produces the ordinary pre-bilan refusal.
    return (selected,revision)
