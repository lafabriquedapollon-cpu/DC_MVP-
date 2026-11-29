import { useEffect, useState } from 'react';
import { mobileApiFetch } from '../../../../services/zka/mobileApi';
import { cn } from '../../../../utils/cn';

type Props = { patientId: number; name: string; className?: string; enabled: boolean };

/** Mounted only inside the authorized Pocket patient surfaces.
 * The paired API remains the authority; photos are never saved in the local vault.
 */
export function PocketPatientAvatar({ patientId, name, className, enabled }: Props) {
  const [photo, setPhoto] = useState<{ id: number; url: string } | null>(null);
  const initials = name.trim().split(/\s+/).filter(Boolean);
  const letters = ((initials[0]?.charAt(0) ?? '') + (initials.length > 1 ? initials[initials.length - 1].charAt(0) : '')).toUpperCase() || 'P';

  useEffect(() => {
    let active = true;
    let request: AbortController | null = null;
    let objectUrl: string | null = null;
    const clear = () => {
      request?.abort();
      request = null;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = null;
      setPhoto(null);
    };
    const refresh = async () => {
      clear();
      if (!enabled || !Number.isSafeInteger(patientId) || patientId <= 0 || !navigator.onLine || document.hidden) return;
      const controller = new AbortController();
      request = controller;
      const timeout = window.setTimeout(() => controller.abort(), 5000);
      try {
        const response = await mobileApiFetch('/patients/' + patientId + '/photo', {
          cache: 'no-store', signal: controller.signal,
        });
        if (!response.ok || response.headers.get('Content-Type')?.split(';')[0] !== 'image/jpeg') return;
        const blob = await response.blob();
        if (!active || controller.signal.aborted || request !== controller || document.hidden || !navigator.onLine || !blob.size) return;
        objectUrl = URL.createObjectURL(blob);
        setPhoto({ id: patientId, url: objectUrl });
      } catch { /* Denied, unavailable and absent photos all render initials. */ }
      finally { window.clearTimeout(timeout); }
    };
    const onVisibility = () => { if (document.hidden) clear(); else void refresh(); };
    const onFocus = () => { if (!document.hidden) void refresh(); };
    void refresh();
    window.addEventListener('offline', clear);
    window.addEventListener('online', onFocus);
    window.addEventListener('focus', onFocus);
    window.addEventListener('digitalcrown:mobile-biometric-locked', clear);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      active = false;
      request?.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      window.removeEventListener('offline', clear);
      window.removeEventListener('online', onFocus);
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('digitalcrown:mobile-biometric-locked', clear);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [enabled, patientId]);

  const url = enabled && photo?.id === patientId ? photo.url : null;
  return (
    <span data-patient-avatar data-patient-id={patientId} data-photo-state={url ? 'photo' : 'initials'}
      aria-label={url ? 'Photo de ' + name : 'Initiales du patient'}
      className={cn('relative shrink-0 overflow-hidden bg-primary/10 text-primary flex items-center justify-center font-black', className)}>
      {url ? <img src={url} alt="" aria-hidden="true" className="h-full w-full object-cover" /> : <span>{letters}</span>}
    </span>
  );
}
