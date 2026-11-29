import type { AppUser } from '../../../types';
import { hasAccess } from '../../../utils/accessControl';

// Local, ephemeral invalidation only. No image, token, name or other patient
// attributes are transmitted or persisted. The receiver must re-read the
// existing authenticated endpoint; a notification never grants access.
export function patientPhotoScope(user: AppUser | null): string | null {
  if (!user || !hasAccess(user, 'patients') || !user.id || user.employer_id === undefined) return null;
  return JSON.stringify([String(user.id), user.employer_id, user.role ?? '', user.is_superadmin === true]);
}

type Listener = (id: number) => void;
type Group = { channel: BroadcastChannel | null; listeners: Set<Listener> };
const groups = new Map<string, Group>();
const channelName = (scope: string) => 'dc:patient-photo:invalidate:v1:' + scope;
const validId = (id: unknown): id is number => typeof id === 'number' && Number.isSafeInteger(id) && id > 0;
function openChannel(scope: string): BroadcastChannel | null {
  try { return typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(channelName(scope)); }
  catch { return null; }
}

export function subscribePatientPhoto(scope: string, listener: Listener): () => void {
  let group = groups.get(scope);
  if (!group) {
    const channel = openChannel(scope);
    const listeners = new Set<Listener>();
    group = { channel, listeners };
    if (channel) channel.onmessage = event => {
      if (validId(event.data)) listeners.forEach(fn => fn(event.data));
    };
    groups.set(scope, group);
  }
  const current = group;
  current.listeners.add(listener);
  return () => {
    current.listeners.delete(listener);
    if (!current.listeners.size && groups.get(scope) === current) {
      current.channel?.close();
      groups.delete(scope);
    }
  };
}

export function invalidatePatientPhoto(scope: string | null, id: number): void {
  if (!scope || !validId(id)) return;
  const group = groups.get(scope);
  group?.listeners.forEach(fn => fn(id));
  const channel = group?.channel ?? openChannel(scope);
  if (!channel) return;
  try { channel.postMessage(id); }
  catch { /* Same-tab listeners still received the invalidation. */ }
  finally { if (channel !== group?.channel) channel.close(); }
}
