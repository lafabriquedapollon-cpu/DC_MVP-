import React, { useState, useEffect, useMemo, useCallback, useLayoutEffect } from 'react';
import { cn } from '../../utils/cn';
import { OfflineQueueDocumentSlot } from '../../components/mobile/OfflineQueueViewer';

// Composants Modulaires
import { StudioHeader } from './DocumentStudio/StudioHeader';
import { StudioTabs } from './DocumentStudio/StudioTabs';
import { LibreDraftControlsV15, CertificateDraftControlsV15, PrescriptionDraftControlsV15, QuoteDraftControlsV15, FeesDraftControlsV15 } from './DocumentStudio/LibreDraftControlsV15';
import { setPrescriptionDirty } from './DocumentStudio/PrescriptionDirtyState';
import { setCertificateDirty } from './DocumentStudio/CertificateDirtyState';
import { setLibreDirty } from './DocumentStudio/LibreDirtyState';
import { StudioFooter } from './DocumentStudio/StudioFooter';
import { DocumentHubPreview } from './DocumentStudio/DocumentHubPreview';
import { DocumentHubDialogs } from './DocumentStudio/DocumentHubDialogs';
import { DocumentHubContent } from './DocumentStudio/DocumentHubContent';
import {
  DOCUMENT_STUDIO_PREVIEW_TITLES,
  type CertifiableDocumentStudioTab,
} from './DocumentStudio/DocumentStudioVocabulary';
import { useDocumentHubNavigation } from './DocumentStudio/useDocumentHubNavigation';
import { useDocumentHubPatient } from './DocumentStudio/useDocumentHubPatient';
import { type DrugItem } from './DocumentStudio/Forms/PrescriptionAgenticStudio';
import { useDocumentGenerator } from './DocumentStudio/useDocumentGenerator';
import { type SelectedSurfaceData } from '../../components/odontogram/types';
import { useAccountingStore } from './store/useAccountingStore';
import { accountingDocumentTotal } from './DocumentStudio/AccountingTotalPolicy';
import { documentPreviewFingerprint } from './DocumentStudio/DocumentPreviewFingerprint';
import { useAuthStore } from '../../stores/useAuthStore';
import { allowedDocumentStudioTabs } from './DocumentStudio/DocumentStudioPermissionPolicy';

interface DocumentHubProps {
  patientId: string | undefined;
  patientName: string;
  editData?: {
    type: string;
    clinical_data: Record<string, unknown>;
    id?: number;
    payment_status?: string;
    is_accounted?: boolean;
  };
}

interface GenericClinicalData {
  medications?: { nom?: string; dosage?: string; forme?: string; posologie?: string; type?: 'MEDICAMENT' | 'EXAMEN'; quantite?: number | null; quantite_explicit?: boolean }[];
  indication?: string;
  reason?: string;
  days?: number;
  start_date?: string;
  title?: string;
  content?: string;
  custom_patient?: string;
  custom_date?: string;
  hide_patient_header?: boolean;
  page_size?: 'A5' | 'A4';
  alignment?: 'left' | 'center' | 'right' | 'justify';
  items?: { acte: string; dent: string; montant?: number; prix_unitaire?: number; dents?: number[] }[];
  payments?: { acte: string; dent: string; montant?: number; prix_unitaire?: number; dents?: number[]; mode_reglement?: string }[];
  installments?: { date?: string; dueDate?: string; amount?: number; label?: string; sendReminder?: boolean }[];
  is_global_note?: boolean;
  doc_date?: string;
}

export type HubDocumentType = CertifiableDocumentStudioTab;

export const DocumentHub: React.FC<DocumentHubProps> = ({ patientId, patientName, editData }) => {
  const user = useAuthStore(state => state.user);
  const allowedTabs = useMemo<CertifiableDocumentStudioTab[]>(
    () => allowedDocumentStudioTabs(user),
    [user],
  );

  const [docDate, setDocDate] = useState(new Date().toISOString().split('T')[0]);
  const [sideStudioType, setSideStudioType] = useState<'NONE' | 'PREVIEW'>('NONE');

  const [drugs, setDrugs] = useState<DrugItem[]>([{ id: 1, name: '', dosage: '', forme: '', posologie: '', type: 'MEDICAMENT' }]);
  const [prescriptionIndication, setPrescriptionIndication] = useState('');
  const [showLegalAnnotations, setShowLegalAnnotations] = useState(true);
  const [certifType, setCertifType] = useState('');
  const [certifDays, setCertifDays] = useState(0);
  const [certifStartDate, setCertifStartDate] = useState('');
  const [certifCustomMotif, setCertifCustomMotif] = useState('');
  const {
    items, setItems,
    paymentMode, setPaymentMode,
    installments, setInstallments,
    isAccounted, setIsAccounted,
    paymentStatus, setPaymentStatus,
    isGlobalNote, setIsGlobalNote,
  } = useAccountingStore();

  const [libreTitle, setLibreTitle] = useState('Note Médicale');
  const [libreContent, setLibreContent] = useState('');
  const [libreCustomPatient, setLibreCustomPatient] = useState('');
  const [libreCustomDate, setLibreCustomDate] = useState('');
  const [libreHideHeader, setLibreHideHeader] = useState(false);
  const [librePageSize, setLibrePageSize] = useState<'A5' | 'A4'>('A5');
  const [libreAlignment, setLibreAlignment] = useState<'left' | 'center' | 'right' | 'justify'>('justify');

  const resetHonorairesFinancialDraft = useCallback(() => {
    setPaymentMode('');
    setPaymentStatus('EN_ATTENTE');
    setIsGlobalNote(false);
    setInstallments([]);
    if (import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true') setIsAccounted(true);
  }, [setPaymentMode, setPaymentStatus, setIsGlobalNote, setInstallments, setIsAccounted]);

  const {
    activeTab,
    setActiveTab,
    pendingTab,
    handleTabChange,
    cancelPendingTab,
    confirmPendingTab,
  } = useDocumentHubNavigation({
    hasAccountingDraft: items.some(item => item.description.trim()),
    resetHonorairesFinancialDraft,
    allowedTabs,
  });

  const patientDetails = useDocumentHubPatient(patientId);
  const [selectedTeethFromOdontogram, setSelectedTeethFromOdontogram] = useState<SelectedSurfaceData[]>([]);
  const [echeancierPayload, setEcheancierPayload] = useState<any>(null);

  // LAB only: prevent a global accounting editor from surviving a patient/account boundary.
  // Leave same-patient Devis -> Honoraires navigation and existing archive editing unchanged.
  useLayoutEffect(() => {
    if (!import.meta.env.DEV || import.meta.env.VITE_DOCUMENT_DRAFT_LAB !== 'true' || editData) return;
    useAccountingStore.getState().reset();
    setSelectedTeethFromOdontogram([]);
    setDocDate(new Date().toISOString().split('T')[0]);
    return () => { useAccountingStore.getState().reset(); };
  }, [patientId, user?.id, editData]);

  const generatorParams = useMemo(() => ({
    patientId, patientDetails, activeTab, drugs, certifType, certifDays, certifStartDate, certifCustomMotif,
    items,
    paymentMode,
    libreTitle, libreContent, libreCustomPatient, libreCustomDate,
    libreHideHeader, librePageSize, libreAlignment, docDate, selectedTeethFromOdontogram, smartSuggestion: null,
    installments, isAccounted, paymentStatus, isGlobalNote,
    editArchiveId: editData?.id,
    showLegalAnnotations, echeancierPayload,
  }), [
    patientId, patientDetails, activeTab, drugs, certifType, certifDays, certifStartDate, certifCustomMotif,
    items, paymentMode, libreTitle, libreContent, libreCustomPatient, libreCustomDate, libreHideHeader, librePageSize, libreAlignment, docDate, selectedTeethFromOdontogram,
    installments, isAccounted, paymentStatus, isGlobalNote, editData?.id, showLegalAnnotations, echeancierPayload,
  ]);

  const generator = useDocumentGenerator(generatorParams);

  const previewFingerprint = useMemo(() => documentPreviewFingerprint({
    activeTab,
    patientId,
    docDate,
    drugs: drugs as unknown as Array<Record<string, unknown>>,
    prescriptionIndication,
    certificate: {
      type: certifType,
      days: certifDays,
      startDate: certifStartDate,
      customReason: certifCustomMotif,
    },
    accounting: {
      items: items as unknown as Array<Record<string, unknown>>,
      paymentMode,
      paymentStatus,
      installments: installments as Array<Record<string, unknown>>,
      isGlobalNote,
      selectedTeeth: selectedTeethFromOdontogram as unknown as Array<Record<string, unknown>>,
    },
    libre: {
      title: libreTitle,
      content: libreContent,
      customPatient: libreCustomPatient,
      customDate: libreCustomDate,
      hideHeader: libreHideHeader,
      pageSize: librePageSize,
      alignment: libreAlignment,
    },
    isAccounted,
    showLegalAnnotations,
    installmentPayload: echeancierPayload,
  }), [
    activeTab, patientId, docDate, drugs, prescriptionIndication,
    certifType, certifDays, certifStartDate, certifCustomMotif,
    items, paymentMode, paymentStatus, installments, isGlobalNote, selectedTeethFromOdontogram,
    libreTitle, libreContent, libreCustomPatient, libreCustomDate, libreHideHeader, librePageSize, libreAlignment,
    isAccounted, showLegalAnnotations, echeancierPayload,
  ]);

  const generatePreview = useCallback(() => {
    return generator.handleGenerate(false, false, true);
  }, [generator.handleGenerate]);

  useEffect(() => {
    if (!editData) setPrescriptionIndication('');
  }, [patientId, editData]);

  useEffect(() => {
    if (!editData?.clinical_data) return;

    const type = editData.type.toLowerCase();
    const d = editData.clinical_data as GenericClinicalData;
    const desiredTab: CertifiableDocumentStudioTab =
      type === 'ordonnance' ? 'ordonnance' :
      type === 'certificat' ? 'certificat' :
      type === 'libre' || type === 'lettre' || type === 'document_libre' || type === 'lettre_medicale' ? 'libre' :
      type === 'devis' ? 'devis' : 'honoraires';

    if (!allowedTabs.includes(desiredTab)) return;
    setActiveTab(desiredTab);

    if (desiredTab === 'ordonnance') {
      setPrescriptionIndication(d.indication || '');
      if (d.medications) setDrugs(d.medications.map((m, idx: number) => ({
        id: Date.now() + idx, name: m.nom || '', dosage: m.dosage || '',
        forme: m.forme || '', posologie: m.posologie || '',
        type: m.type || 'MEDICAMENT',
        quantite: typeof m.quantite === 'number' && m.quantite > 0 ? m.quantite : undefined,
        quantiteExplicit: Boolean(m.quantite_explicit),
      })));
    } else if (desiredTab === 'certificat') {
      setCertifType(d.reason || 'Arrêt de travail');
      setCertifDays(d.days ?? 0);
      setCertifStartDate(d.start_date || '');
      setCertifCustomMotif(d.content || '');
      if (!d.doc_date && d.start_date) setDocDate(d.start_date);
    } else if (desiredTab === 'libre') {
      setLibreTitle(d.title || 'Note Médicale');
      setLibreContent(d.content || '');
      setLibreCustomPatient(d.custom_patient || '');
      setLibreCustomDate(d.custom_date || '');
      setLibreHideHeader(d.hide_patient_header || false);
      setLibrePageSize(d.page_size || 'A5');
      setLibreAlignment(d.alignment || 'justify');
    } else {
      const srcItems = d.items || d.payments || [];
      setItems(srcItems.map((i: { acte: string; dent: string; montant?: number; prix_unitaire?: number; dents?: number[] }, idx: number) => ({
        id: Date.now() + idx,
        description: i.acte || '',
        dent: i.dent || '0',
        price: i.montant ?? i.prix_unitaire ?? 0,
        toothNumbers: i.dents || [],
      })));
      if (desiredTab === 'honoraires') {
        const paymentState = editData.payment_status === 'PAYE' ? 'PAYE' : 'EN_ATTENTE';
        setPaymentStatus(paymentState);
        setIsAccounted(editData.is_accounted ?? true);
        setIsGlobalNote(Boolean(d.is_global_note));
        setInstallments((d.installments || []).map((inst, idx) => ({
          id: Date.now() + idx,
          date: inst.date || inst.dueDate || '',
          amount: Number(inst.amount || 0),
          label: inst.label || `Échéance ${idx + 1}`,
          sendReminder: Boolean(inst.sendReminder),
        })));
        const rawMode = d.payments?.find(item => item.mode_reglement)?.mode_reglement || '';
        const allowedModes = ['Espèces', 'Chèque', 'TPE', 'Virement'];
        setPaymentMode(paymentState === 'PAYE' && allowedModes.includes(rawMode) ? rawMode as 'Espèces' | 'Chèque' | 'TPE' | 'Virement' : '');
      }
    }
    if (d.doc_date) setDocDate(d.doc_date);
  }, [editData, allowedTabs, setActiveTab, setItems, setPaymentMode, setPaymentStatus, setIsAccounted, setIsGlobalNote, setInstallments]);

  useEffect(() => {
    if (activeTab === 'certificat' || activeTab === 'libre') {
      setSideStudioType('PREVIEW');
    }
  }, [activeTab]);

  if (allowedTabs.length === 0) {
    return (
      <div className="h-full min-h-[320px] flex items-center justify-center p-6">
        <div className="max-w-md text-center rounded-3xl border border-border-main bg-card-bg p-8 shadow-sm">
          <h3 className="text-lg font-black text-text-main">Aucun type de document autorisé</h3>
          <p className="mt-2 text-sm text-text-muted">Les permissions du compte ne permettent pas de générer un document depuis ce dossier Patient.</p>
        </div>
      </div>
    );
  }

  const validationLab = import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData;
  const accounting = activeTab === 'devis' || activeTab === 'honoraires';

  return (
    <div className="relative w-full h-full overflow-hidden flex animate-in fade-in duration-700">
      <div className={cn(
        "flex-1 h-full flex flex-col px-4 sm:px-8 pt-6 gap-3 overflow-y-auto bg-transparent dark:bg-slate-900/50 transition-all duration-500 custom-scrollbar",
        validationLab && accounting ? "pb-20" : activeTab === 'honoraires' ? "pb-44 sm:pb-36" : activeTab === 'devis' ? "pb-28 sm:pb-28" : "pb-32",
        sideStudioType === 'PREVIEW' ? "xl:pr-[570px]" : ""
      )}>
        <StudioHeader
          validationLab={import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData}
          patientName={patientName}
          docDate={docDate}
          onDateChange={setDocDate}
          activeTab={activeTab}
          showOdontoPanoramique={useAccountingStore(s => s.showOdontoPanoramique)}
          onToggleOdonto={() => useAccountingStore.getState().setShowOdontoPanoramique(v => !v)}
          onGenerate={generator.handleGenerate}
          loading={generator.loading}
          sideStudioType={sideStudioType}
          onTogglePreview={() => setSideStudioType(prev => prev === 'PREVIEW' ? 'NONE' : 'PREVIEW')}
        />

        <StudioTabs data-tour="document-tabs" activeTab={activeTab} onTabChange={handleTabChange} allowedTabs={allowedTabs} />
        <OfflineQueueDocumentSlot />

        <DocumentHubContent
          draftControls={import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData && activeTab === 'libre' && patientId && user && allowedTabs.includes('libre') ? (
            <LibreDraftControlsV15 key={user.id + ':' + patientId + ':libre'} patientId={patientId}
              value={{editor_schema:'libre-v1',title:libreTitle,content:libreContent,custom_patient:libreCustomPatient,custom_date:libreCustomDate,doc_date:docDate,hide_patient_header:libreHideHeader,page_size:librePageSize,alignment:libreAlignment}}
              onRestore={d=>{
                setLibreTitle(d.title); setLibreContent(d.content); setLibreCustomPatient(d.custom_patient);
                setLibreCustomDate(d.custom_date); setDocDate(d.doc_date); setLibreHideHeader(d.hide_patient_header);
                setLibrePageSize(d.page_size); setLibreAlignment(d.alignment);
                setLibreDirty(true); generator.setHasChanges(true);
              }}
            />
          ) : import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData && activeTab === 'certificat' && patientId && user && allowedTabs.includes('certificat') ? (
            <CertificateDraftControlsV15 key={user.id + ':' + patientId + ':certificat'} patientId={patientId}
              value={{editor_schema:'certificat-v1',certif_type:certifType,days:certifDays,start_date:certifStartDate,custom_content:certifCustomMotif,doc_date:docDate}}
              onRestore={d=>{
                setCertifType(d.certif_type); setCertifDays(d.days); setCertifStartDate(d.start_date);
                setCertifCustomMotif(d.custom_content); setDocDate(d.doc_date);
                setCertificateDirty(true); generator.setHasChanges(true);
              }}
            />
          ) : import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData && activeTab === 'ordonnance' && patientId && user && allowedTabs.includes('ordonnance') ? (
            <PrescriptionDraftControlsV15 key={user.id + ':' + patientId + ':ordonnance'} patientId={patientId}
              value={{editor_schema:'ordonnance-v1',drugs,indication:prescriptionIndication,show_legal_annotations:showLegalAnnotations,doc_date:docDate}}
              onRestore={d=>{
                setDrugs(d.drugs); setPrescriptionIndication(d.indication); setShowLegalAnnotations(d.show_legal_annotations); setDocDate(d.doc_date);
                setPrescriptionDirty(true); generator.setHasChanges(true);
              }}
            />
          ) : import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData && activeTab === 'devis' && patientId && user && allowedTabs.includes('devis') ? (
            <QuoteDraftControlsV15 key={user.id + ':' + patientId + ':devis'} patientId={patientId}
              value={{editor_schema:'devis-v1',items,doc_date:docDate}}
              onRestore={d=>{
                setItems(d.items); setDocDate(d.doc_date);
                setSelectedTeethFromOdontogram([]);
                generator.setHasChanges(true);
              }}
            />
          ) : import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData && activeTab === 'honoraires' && patientId && user && allowedTabs.includes('honoraires') ? (
            <FeesDraftControlsV15 key={user.id + ':' + patientId + ':honoraires'} patientId={patientId}
              value={{editor_schema:'honoraires-v1',items,doc_date:docDate,payment_status:paymentStatus,payment_mode:paymentMode,is_accounted:isAccounted,is_global_note:isGlobalNote,installments}}
              onRestore={d=>{
                setItems(d.items); setDocDate(d.doc_date);
                setPaymentStatus(d.payment_status); setPaymentMode(d.payment_mode);
                setIsAccounted(d.is_accounted); setIsGlobalNote(d.is_global_note); setInstallments(d.installments);
                setSelectedTeethFromOdontogram([]);
                generator.setHasChanges(true);
              }}
            />
          ) : undefined}
          activeTab={activeTab}
          patientId={patientId}
          showLegalAnnotations={showLegalAnnotations}
          setShowLegalAnnotations={setShowLegalAnnotations}
          drugs={drugs}
          setDrugs={setDrugs}
          prescriptionIndication={prescriptionIndication}
          setPrescriptionIndication={setPrescriptionIndication}
          certifType={certifType}
          setCertifType={setCertifType}
          certifDays={certifDays}
          setCertifDays={setCertifDays}
          docDate={docDate}
          certifStartDate={certifStartDate}
          setCertifStartDate={setCertifStartDate}
          certifCustomMotif={certifCustomMotif}
          setCertifCustomMotif={setCertifCustomMotif}
          libreTitle={libreTitle}
          setLibreTitle={setLibreTitle}
          libreContent={libreContent}
          setLibreContent={setLibreContent}
          libreCustomPatient={libreCustomPatient}
          setLibreCustomPatient={setLibreCustomPatient}
          libreCustomDate={libreCustomDate}
          setLibreCustomDate={setLibreCustomDate}
          libreHideHeader={libreHideHeader}
          setLibreHideHeader={setLibreHideHeader}
          librePageSize={librePageSize}
          setLibrePageSize={setLibrePageSize}
          libreAlignment={libreAlignment}
          setLibreAlignment={setLibreAlignment}
          setEcheancierPayload={setEcheancierPayload}
          setSelectedTeethFromOdontogram={setSelectedTeethFromOdontogram}
          generator={generator}
        />

        {(!accounting || validationLab) && (
          <div data-lab-accounting-flow={accounting && validationLab ? 'true' : undefined} className="min-w-0 shrink-0">
          <StudioFooter
            validationLab={validationLab}
            loading={generator.loading}
            activeTab={activeTab}
            onGenerate={generator.handleGenerate}
            showPrintWarning={generator.showPrintWarning}
            onCloseWarning={generator.closeWarning}
            hasChanges={generator.hasChanges}
            total={accountingDocumentTotal(items)}
            sideStudioType={sideStudioType}
            onTogglePreview={() => setSideStudioType(prev => prev === 'PREVIEW' ? 'NONE' : 'PREVIEW')}
          />
          </div>
        )}
      </div>

      {accounting && !validationLab && (
        <div
          data-accounting-action-dock
          className={cn(
            "absolute bottom-2 left-2 right-2 z-[80] mx-auto max-w-[980px] transition-[right] duration-500 sm:bottom-3 sm:left-6 sm:right-6",
            sideStudioType === 'PREVIEW' ? "xl:right-[570px]" : ""
          )}
        >
          <StudioFooter
            validationLab={import.meta.env.DEV && import.meta.env.VITE_DOCUMENT_DRAFT_LAB === 'true' && !editData}
            loading={generator.loading}
            activeTab={activeTab}
            onGenerate={generator.handleGenerate}
            showPrintWarning={generator.showPrintWarning}
            onCloseWarning={generator.closeWarning}
            hasChanges={generator.hasChanges}
            total={accountingDocumentTotal(items)}
            sideStudioType={sideStudioType}
            onTogglePreview={() => setSideStudioType(prev => prev === 'PREVIEW' ? 'NONE' : 'PREVIEW')}
          />
        </div>
      )}

      <DocumentHubDialogs
        showDiscardDraft={pendingTab !== null}
        onCancelDiscard={cancelPendingTab}
        onConfirmDiscard={confirmPendingTab}
        showDuplicate={generator.showDuplicateModal}
        onCancelDuplicate={generator.cancelDuplicate}
        onConfirmDuplicate={generator.confirmDuplicate}
      />

      <DocumentHubPreview
        open={sideStudioType === 'PREVIEW'}
        fingerprint={previewFingerprint}
        pdfUrl={generator.pdfUrl}
        loading={generator.loading}
        onClose={() => setSideStudioType('NONE')}
        onGeneratePreview={generatePreview}
        title={DOCUMENT_STUDIO_PREVIEW_TITLES[activeTab]}
      />
    </div>
  );
};
