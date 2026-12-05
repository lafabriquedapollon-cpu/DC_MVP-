import { useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { DESKTOP_SESSION_EXIT_EVENT } from '../../services/api';
import { useAuthStore } from '../../stores/useAuthStore';
import { useParams } from 'react-router-dom';
import { DigitalCrownLoader } from '../../components/DigitalCrownLoader';
import '../../components/Layout/patientDossierResponsive.css';
import { PatientDetails as PatientDetailsInner } from './PatientDetailsInner';
import type { BridgeTransport } from '../../components/odontogram/BridgeEditorCandidate';
import { PatientPractitionerContextPortal } from './components/PatientPractitionerContextPortal';
import {
  hasUnsavedPatientDraft,
  resetPatientDocumentBoundary,
} from './patientDocumentBoundary';

/**
 * Route-level patient isolation boundary.
 *
 * React Router can reuse the same route component when only /patients/:id changes.
 * We therefore block rendering until all patient-scoped shared document state has
 * been reset, then mount a fresh patient tree keyed by the current id.
 */
// Optional injected candidate transport; production route supplies no transport.
export const PatientDetails = ({bridgeTransport}: {bridgeTransport?: BridgeTransport} = {}) => {
  const { id } = useParams();
  const [readyPatientId, setReadyPatientId] = useState<string | null>(null);
  const [sessionExiting, setSessionExiting] = useState(false);
  const sessionExitRef = useRef(false);

  useLayoutEffect(() => {
    resetPatientDocumentBoundary();
    setReadyPatientId(id ?? null);

    return () => {
      resetPatientDocumentBoundary();
    };
  }, [id]);

  useLayoutEffect(() => {
    const onSessionExit = () => {
      sessionExitRef.current = true;
      // Session invalidation is not a cancellable dossier transition.
      // Unmount the clinical subtree synchronously before the native redirect.
      flushSync(() => {
        resetPatientDocumentBoundary();
        useAuthStore.getState().setUser(null);
        setSessionExiting(true);
      });
    };
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (sessionExitRef.current || !hasUnsavedPatientDraft()) return;
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener(DESKTOP_SESSION_EXIT_EVENT, onSessionExit);
    window.addEventListener('beforeunload', beforeUnload);
    return () => {
      window.removeEventListener(DESKTOP_SESSION_EXIT_EVENT, onSessionExit);
      window.removeEventListener('beforeunload', beforeUnload);
    };
  }, []);

  if (sessionExiting) {
    return <DigitalCrownLoader text="Fermeture sécurisée du dossier..." />;
  }
  if (!id || readyPatientId !== id) {
    return <DigitalCrownLoader text="Sécurisation du dossier patient..." />;
  }

  const patientId = Number(id);
  return (
    <>
      {Number.isFinite(patientId) && <PatientPractitionerContextPortal patientId={patientId} />}
      <PatientDetailsInner key={id} bridgeTransport={bridgeTransport} />
    </>
  );
};
