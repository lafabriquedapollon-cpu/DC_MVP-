"""Separate descriptive appendix for a pre-bilan preview; never clinical authority.
No runtime account admission, archive approval, evidence or treatment decision is performed.
"""
from typing import Any, Mapping
from backend.schemas.cephalo_prediagnostic import PreDiagnosticV1

NOT_ENTERED = "Non renseigné"
LABELS = {"U_OVAL":"U / ovale","V_TAPERED":"V / triangulaire","SQUARE":"Carrée","BAYONET_ATYPICAL":"Baïonnette / atypique","ASYMMETRIC":"Asymétrique","NC":"Non évaluable","TEMPORAIRE":"Temporaire","MIXTE":"Mixte","PERMANENTE":"Permanente","EVALUABLE":"Évaluable","RETAKE":"À reprendre","ABSENT":"Absente","NONE_OBSERVED":"Non observée","RIGHT":"Droite","LEFT":"Gauche","BILATERAL":"Bilatérale","ANTERIOR":"Antérieure"}

def manual_draft_groups(draft: Mapping[str, Any], *, patient_id: int, is_pre_bilan: bool, projection: Mapping[str, Any]) -> list[tuple[str,list[tuple[str,str]]]]:
    # Presentation guard only. An actual product caller must use the
    # already-authorized selected persisted study; this preview adapter grants no access.
    if not is_pre_bilan or projection.get("document_state") != "INCOMPLETE" or projection.get("clinical_validation_available") is not False:
        raise ValueError("Observations manuelles réservées au pré-bilan non validé.")
    if set(draft) != {"patient_id","analysis_id","observations"}:
        raise ValueError("Pré-bilan manuel incompatible.")
    if type(patient_id) is not int or patient_id <= 0 or type(draft.get("patient_id")) is not int or draft["patient_id"] != patient_id or projection.get("patient_id") != patient_id:
        raise ValueError("Identité du pré-bilan incohérente.")
    if type(draft.get("analysis_id")) is not int or draft["analysis_id"] <= 0 or projection.get("analysis_id") != draft["analysis_id"]:
        raise ValueError("Étude du pré-bilan incohérente.")
    s=PreDiagnosticV1.model_validate(draft["observations"],strict=True)
    def mm(v): return NOT_ENTERED if v is None else f"{v:g} mm"
    def text(v): return NOT_ENTERED if v is None or not v.strip() else v
    def label(v): return LABELS.get(v,text(v))
    def cls(v): return "Classe "+v if v in ("I","II","III") else label(v)
    def num(a,k): return getattr(a,k,None)
    result=[]
    for title,a in (("Arcade maxillaire",s.maxillary),("Arcade mandibulaire",s.mandibular)):
        available,required=num(a,"available_mm"),num(a,"required_mm")
        rows=[("Espace disponible",mm(available)),("Espace nécessaire",mm(required)),
              ("DDM mesurée (disponible - nécessaire)",mm(round(available-required,3) if available is not None and required is not None else None)),
              ("Estimation céphalométrique manuelle",mm(num(a,"cephalo_estimate_mm"))),
              ("Forme",label(num(a,"form")))]
        for k,l,f in (("cephalo_method","Méthode / justification",text),("source_note","Provenance de la mesure",text),("intercanine_mm","Largeur intercanine",mm),("intermolar_mm","Largeur intermolaire",mm),("spee_mm","Courbe de Spee",mm)):
            if num(a,k) is not None:rows.append((l,f(num(a,k))))
        result.append((title,rows))
    o=s.occlusion
    rows=[(name,cls(num(o,k))) for k,name in (("molar_right","Molaire droite"),("molar_left","Molaire gauche"),("canine_right","Canine droite"),("canine_left","Canine gauche"))]
    r,l=num(o,"molar_right"),num(o,"molar_left")
    rel="Classe II bilatérale" if r==l=="II" else "Classe II droite / I gauche" if r=="II" and l=="I" else "Classe II gauche / I droite" if r=="I" and l=="II" else NOT_ENTERED if r in (None,"NC") or l in (None,"NC") else "Discordance : consulter les côtés" if "II" in (r,l) else "Aucune classe II molaire saisie"
    rows.extend([("Relation de classe II",rel),("Division incisive saisie",label(num(o,"division"))),("Surplomb signé",mm(num(o,"overjet_mm"))),("Recouvrement signé",mm(num(o,"overbite_mm")))])
    for k,n,f in (("midline_max_mm","Médiane maxillaire (+ droite patient)",mm),("midline_mand_mm","Médiane mandibulaire (+ droite patient)",mm),("crossbite","Occlusion croisée",label),("note","Observations occlusales",text)):
        if num(o,k) is not None:rows.append((n,f(num(o,k))))
    result.append(("Occlusion - côtés du patient",rows))
    def ratio(maxi,mand):
        if s.dentition!="PERMANENTE":return "Non calculé (denture permanente requise)"
        return f"{100*mand/maxi:.2f} %" if maxi is not None and mand is not None and maxi>0 and mand>0 else NOT_ENTERED
    result.append(("Denture et Bolton",[("Denture",label(s.dentition)),("Sommes antérieures maxillaire / mandibulaire",f"{mm(s.bolton_anterior_max_mm)} / {mm(s.bolton_anterior_mand_mm)}"),("Rapport antérieur",ratio(s.bolton_anterior_max_mm,s.bolton_anterior_mand_mm)),("Sommes globales maxillaire / mandibulaire",f"{mm(s.bolton_total_max_mm)} / {mm(s.bolton_total_mand_mm)}"),("Rapport global",ratio(s.bolton_total_max_mm,s.bolton_total_mand_mm))]))
    result.append(("Photos et observations",[(title,f"{label(num(p,'quality'))} | {text(num(p,'observation'))}") for title,p in (("Face au repos",s.face),("Profil",s.profile),("Sourire",s.smile))]+[(name,f(v)) for name,v,f in (("Exposition gingivale",s.gingival_display_mm,mm),("Exposition incisive",s.incisal_display_mm,mm),("Examen fonctionnel",s.functional_note,text),("Limites / notes",s.notes,text)) if v is not None]))
    return result
