/** Exact COM historical measurement identities, descriptive only.
 * The PDF and this summary read the same canonical projection, never manual/legacy values.
 */
export const COM_MEASURES = [
  {id:'M_COM_DC_LEGACY_OVERJET_FH_MM_V1',label:'Surplomb / Francfort',unit:'mm',group:'dental'},
  {id:'M_COM_DC_LEGACY_OVERBITE_SCREEN_POSITIVE_Y_FH_MM_V1',label:'Recouvrement / Francfort (convention historique)',unit:'mm',group:'dental'},
  {id:'M_IMPA_GOME_DEG_V1',label:'IMPA / Go-Me',unit:'deg',group:'dental'},
  {id:'M_COM_DC_LEGACY_U1_FH_PO_OR_DEG_V1',label:'1 / Francfort',unit:'deg',group:'dental'},
  {id:'M_INTERINCISAL_DEG_V1',label:'Angle inter-incisif',unit:'deg',group:'dental'},
  {id:'M_COM_DC_LEGACY_FMA_PO_OR_DEG_V1',label:'Plan mandibulaire / Francfort',unit:'deg',group:'skeletal'},
  {id:'M_COM_DC_LEGACY_AB_PRIME_PO_OR_MM_V1',label:'A-B projeté / Francfort',unit:'mm',group:'skeletal'},
  {id:'M_COM_DC_LEGACY_A_NPERP_PO_OR_MM_V1',label:'A / N-perpendiculaire',unit:'mm',group:'skeletal'},
  {id:'M_COM_DC_LEGACY_B_NPERP_PO_OR_MM_V1',label:'B / N-perpendiculaire',unit:'mm',group:'skeletal'},
  {id:'M_COM_DC_LEGACY_S_NPERP_DEPTH_PO_OR_MM_V1',label:'Profondeur faciale S / N-perpendiculaire',unit:'mm',group:'skeletal'},
] as const;
type Row = {canonical_measurement_id?: string; value?: unknown; unit?: unknown; availability_status?: unknown};
export function readComSummary(anglesData: Record<string, any> | undefined, studyId: number | undefined) {
  const source = anglesData?.scientific_read_path;
  const verified = Number.isSafeInteger(studyId) && (studyId ?? 0)>0 &&
    source?.authority === 'EVIDENCE_GRAPH_V1' && source?.active_chain === 'VERIFIED' &&
    Number.isSafeInteger(source.revision) && source.revision > 0 && Array.isArray(source.canonical_measurements);
  const rows: Row[] = verified ? source.canonical_measurements : [];
  return {verified: Boolean(verified), revision: verified ? source.revision as number : null,
    rows: COM_MEASURES.map(metric=>{
      const matches = rows.filter(row=>row?.canonical_measurement_id===metric.id);
      const row=matches.length===1 ? matches[0] : undefined;
      const available = row?.availability_status==='AVAILABLE' && row?.unit===metric.unit &&
        typeof row?.value==='number' && Number.isFinite(row.value);
      return {...metric,value:available ? row!.value as number : undefined};
    })};
}
