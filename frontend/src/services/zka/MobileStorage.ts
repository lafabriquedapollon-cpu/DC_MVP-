import localforage from 'localforage';

/** Mobile ZKA persistence: credentials, encrypted local vault, bridge context and offline queue. */
let storageConfigured = false;

function mobileStore() {
  if (!storageConfigured) {
    localforage.config({
      driver: localforage.INDEXEDDB,
      name: 'digital-crown-zka',
      version: 1.0,
      storeName: 'secure_keys',
    });
    storageConfigured = true;
  }
  return localforage;
}

const STORE_CREDENTIALS_ID = 'zka_credentials';
const STORE_SNAPSHOT_ID = 'zka_last_snapshot';
const STORE_BRIDGE_CONTEXT_ID = 'zka_bridge_context';
const STORE_ACTION_QUEUE_ID = 'zka_action_queue_v2';
const LEGACY_ACTION_QUEUE_ID = 'zka_action_queue';
const STORE_BIOMETRIC_VAULT_ID = 'zka_biometric_vault_v1';
const STORE_PLATFORM_APPROVAL_ID = 'zka_platform_approval_v1';

export interface ZKACredentials {
  publicId: string;
  masterKey: string;
  access_token: string;
  refresh_token?: string;
  device_id?: string;
  api_base_url: string;
}

export interface MobileBridgeContext {
  type: string;
  key: string;
  label?: string;
  state: 'ready' | 'unavailable';
  reason?: string | null;
  cabinetPublicId?: string;
  deviceId?: string;
}

export interface QueuedAction {
  id: string;
  url: string;
  method: string;
  body?: any;
  timestamp: number;
  cabinetPublicId: string;
  deviceId: string;
}

/** Only the existing, non-destructive Pocket appointment-status mutation is replayable. */
export function isReplayablePocketAction(
  action: Pick<QueuedAction, 'url' | 'method'>,
  apiBaseUrl: string,
): boolean {
  if (typeof action.method !== 'string' || action.method.toUpperCase() !== 'PATCH') return false;
  try {
    const target = new URL(action.url);
    const cabinet = new URL(resolveMobileApiBaseUrl(apiBaseUrl));
    return target.origin === cabinet.origin
      && /^\/api\/mobile\/appointments\/[0-9]+\/status$/.test(target.pathname)
      && target.search === ''
      && target.hash === ''
      && !target.username
      && !target.password;
  } catch {
    return false;
  }
}

// Old queued actions lack a trustworthy server revision; discard them, never upgrade them.
function hasBoundStatusIntent(body: unknown): boolean {
  if (!body || typeof body !== 'object') return false;
  const value = body as { status?: unknown; expected_revision?: unknown };
  return typeof value.status === 'string'
    && ['PLANIFIE', 'EN_ATTENTE', 'EN_COURS', 'TERMINE', 'ANNULE'].includes(value.status)
    && typeof value.expected_revision === 'number'
    && Number.isSafeInteger(value.expected_revision) && value.expected_revision >= 0;
}

interface SnapshotEntry {
  data: any;
  saved_at: number;
  target_date: string;
  cabinetPublicId: string;
  deviceId: string;
}

interface BiometricVaultPayload {
  masterKey: string;
  snapshot: SnapshotEntry | null;
  bridgeContext: MobileBridgeContext | null;
  actionQueue: QueuedAction[];
}

export interface BiometricVaultEnvelope {
  version: 1;
  credential_id: string;
  prf_salt: string;
  publicId: string;
  deviceId: string;
  iv: string;
  ciphertext: string;
  has_snapshot: boolean;
}

let refreshInFlight: Promise<ZKACredentials | null> | null = null;
let refreshInFlightEpoch = -1;
// Increment on unlink / new pairing: an old refresh can never act on a new session.
let mobileSessionEpoch = 0;
let biometricAccessToken: string | null = null;
let unlockedVault: { key: CryptoKey; payload: BiometricVaultPayload; envelope: BiometricVaultEnvelope } | null = null;

// The platform proof is deliberately isolated from clinical cache writes.
interface PlatformApprovalEnvelope {
  version: 1;
  iv: string;
  ciphertext: string;
}
export interface PlatformVaultContext {
  readonly epoch: number;
  readonly generation: number;
  readonly token: string;
  readonly apiBaseUrl: string;
  readonly deviceId: string;
  readonly credentialId: string;
  readonly publicId: string;
}
let platformGeneration = 0;
let platformQueue: Promise<unknown> = Promise.resolve();
function queuePlatform<T>(operation: () => Promise<T>): Promise<T> {
  const next = platformQueue.then(operation);
  platformQueue = next.catch(() => undefined);
  return next;
}
function invalidatePlatformMemory(): void {
  platformGeneration += 1;
}
function erasePlatformApproval(): Promise<void> {
  invalidatePlatformMemory();
  return queuePlatform(async () => {
    await mobileStore().removeItem(STORE_PLATFORM_APPROVAL_ID);
  });
}
function localClaims(token: string): Record<string, unknown> | null {
  // Local validation only, never grants server authority.
  try {
    if (token.length > 4096 || token.split('.').length !== 3) return null;
    const value = JSON.parse(new TextDecoder().decode(base64UrlToBytes(token.split('.')[1])));
    return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
  } catch { return null; }
}
function isFreshUv(token: string, deviceId: string): boolean {
  const claims = localClaims(token);
  return claims?.type === 'mobile' && claims.biometric_uv === true
    && claims.device_id === deviceId && typeof claims.exp === 'number'
    && claims.exp * 1000 > Date.now();
}
function validLocalApproval(proof: string, ctx: PlatformVaultContext): boolean {
  const claims = localClaims(proof), uv = localClaims(ctx.token);
  return claims?.type === 'mobile_platform_approval' && claims.device_id === ctx.deviceId
    && claims.sub === uv?.sub && claims.tenant_id === uv?.tenant_id
    && typeof claims.exp === 'number' && claims.exp * 1000 > Date.now();
}
function platformAad(ctx: PlatformVaultContext): Uint8Array<ArrayBuffer> {
  return new TextEncoder().encode(JSON.stringify([
    'digital-crown-platform-approval-v1', ctx.publicId, ctx.deviceId,
    ctx.credentialId, ctx.apiBaseUrl,
  ]));
}
function currentPlatformVault(ctx: PlatformVaultContext) {
  const vault = unlockedVault;
  if (!vault || ctx.epoch !== mobileSessionEpoch || ctx.generation !== platformGeneration
      || ctx.token !== biometricAccessToken || !isFreshUv(ctx.token, ctx.deviceId)
      || vault.envelope.deviceId !== ctx.deviceId || vault.envelope.publicId !== ctx.publicId
      || vault.envelope.credential_id !== ctx.credentialId) {
    throw new Error('Session biométrique SuperAdmin verrouillée.');
  }
  return vault;
}
async function verifyPlatformContext(ctx: PlatformVaultContext) {
  currentPlatformVault(ctx);
  const creds = await rawCredentials();
  if (!creds || creds.publicId !== ctx.publicId || creds.device_id !== ctx.deviceId
      || resolveMobileApiBaseUrl(creds.api_base_url) !== ctx.apiBaseUrl) {
    throw new Error('Session SuperAdmin incompatible.');
  }
  return currentPlatformVault(ctx);
}

function bytesToBase64Url(bytes: Uint8Array): string {
  let binary = '';
  for (const value of bytes) binary += String.fromCharCode(value);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

function base64UrlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const normalized = value.replace(/-/g, '+').replace(/_/g, '/');
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=');
  const binary = atob(padded);
  const output = new Uint8Array(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index += 1) output[index] = binary.charCodeAt(index);
  return output;
}

/** All Pocket components use the same on-premise API origin and configurable port. */
const mobileApiPort = import.meta.env.VITE_MOBILE_API_PORT || '8005';

export function resolveMobileApiBaseUrl(stored: string): string {
  const normalized = stored.replace(/\/+$/, '');
  if (typeof window === 'undefined') return normalized;
  const hostname = window.location.hostname;
  if (hostname === 'localhost' || hostname === '127.0.0.1') return normalized;
  // Only a genuine loopback URL is substituted. A host *containing* "localhost"
  // must never be treated as loopback or routed to another cabinet.
  try {
    const target = new URL(normalized);
    if (target.hostname === 'localhost' || target.hostname === '127.0.0.1') {
      return `${window.location.protocol}//${hostname}:${mobileApiPort}`;
    }
  } catch { /* Existing URL validation remains at the pairing/network boundary. */ }
  return normalized;
}

export function resolveMobileOnboardingApiBaseUrl(configured = import.meta.env.VITE_API_URL): string {
  if (configured) return resolveMobileApiBaseUrl(configured);
  const hostname = typeof window === 'undefined' ? '127.0.0.1' : window.location.hostname;
  const protocol = typeof window === 'undefined' ? 'http:' : window.location.protocol;
  return `${protocol}//${hostname === 'localhost' ? '127.0.0.1' : hostname}:${mobileApiPort}`;
}

function accessTokenExpiryMs(token: string): number | null {
  try {
    const segment = token.split('.')[1];
    if (!segment || typeof atob !== 'function') return null;
    const normalized = segment.replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=');
    const payload = JSON.parse(atob(padded));
    return typeof payload.exp === 'number' ? payload.exp * 1000 : null;
  } catch {
    return null;
  }
}

async function rawCredentials(): Promise<ZKACredentials | null> {
  return mobileStore().getItem<ZKACredentials>(STORE_CREDENTIALS_ID);
}

async function rawVault(): Promise<BiometricVaultEnvelope | null> {
  return mobileStore().getItem<BiometricVaultEnvelope>(STORE_BIOMETRIC_VAULT_ID);
}

async function importPrfKey(prfOutput: ArrayBuffer | Uint8Array): Promise<CryptoKey> {
  const source = prfOutput instanceof Uint8Array ? prfOutput : new Uint8Array(prfOutput);
  if (source.byteLength !== 32) throw new Error('Sortie PRF invalide.');
  const bytes = new Uint8Array(new ArrayBuffer(source.byteLength));
  bytes.set(source);
  return crypto.subtle.importKey('raw', bytes, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
}

async function encryptVaultPayload(key: CryptoKey, payload: BiometricVaultPayload): Promise<{ iv: string; ciphertext: string }> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const clear = new TextEncoder().encode(JSON.stringify(payload));
  const encrypted = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, clear);
  return { iv: bytesToBase64Url(iv), ciphertext: bytesToBase64Url(new Uint8Array(encrypted)) };
}

async function decryptVaultPayload(key: CryptoKey, envelope: BiometricVaultEnvelope): Promise<BiometricVaultPayload> {
  const clear = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: base64UrlToBytes(envelope.iv) },
    key,
    base64UrlToBytes(envelope.ciphertext),
  );
  const payload = JSON.parse(new TextDecoder().decode(clear)) as BiometricVaultPayload;
  if (!/^[0-9a-fA-F]{64}$/.test(payload.masterKey)) throw new Error('Coffre biométrique corrompu.');
  if (!Array.isArray(payload.actionQueue)) throw new Error('Coffre biométrique corrompu.');
  return payload;
}

async function persistUnlockedVault(): Promise<void> {
  if (!unlockedVault) throw new Error('Coffre biométrique verrouillé.');
  const encrypted = await encryptVaultPayload(unlockedVault.key, unlockedVault.payload);
  const envelope: BiometricVaultEnvelope = {
    ...unlockedVault.envelope,
    ...encrypted,
    has_snapshot: unlockedVault.payload.snapshot !== null,
  };
  await mobileStore().setItem(STORE_BIOMETRIC_VAULT_ID, envelope);
  unlockedVault.envelope = envelope;
}

async function sanitizePlaintextCopies(creds: ZKACredentials): Promise<void> {
  const envelope = await rawVault();
  if (!envelope) return;
  if (creds.masterKey) {
    await mobileStore().setItem(STORE_CREDENTIALS_ID, { ...creds, masterKey: '' });
  }
  await mobileStore().removeItem(STORE_SNAPSHOT_ID);
  await mobileStore().removeItem(STORE_BRIDGE_CONTEXT_ID);
  await mobileStore().removeItem(STORE_ACTION_QUEUE_ID);
  await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);
}

async function clearSessionData(): Promise<void> {
  mobileSessionEpoch += 1; // invalidates every outstanding refresh before any IndexedDB await
  biometricAccessToken = null;
  unlockedVault = null;
  await erasePlatformApproval();
  await mobileStore().removeItem(STORE_CREDENTIALS_ID);
  await mobileStore().removeItem(STORE_SNAPSHOT_ID);
  await mobileStore().removeItem(STORE_BRIDGE_CONTEXT_ID);
  await mobileStore().removeItem(STORE_ACTION_QUEUE_ID);
  await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);
  await mobileStore().removeItem(STORE_BIOMETRIC_VAULT_ID);
  biometricAccessToken = null;
  unlockedVault = null;
  try {
    localStorage.removeItem('token');
    localStorage.removeItem('refresh_token');
    // Themes contain cabinet-specific customization. Logout must forget them,
    // not simply remove a token while leaving the old cabinet's UI behind.
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const key = localStorage.key(i);
      if (key === 'digitalcrown_mobile_theme' || key?.startsWith('digitalcrown_mobile_theme:')) {
        localStorage.removeItem(key);
      }
    }
  } catch { /* ignore */ }
}

async function invalidateMobileSession(): Promise<null> {
  await clearSessionData();
  if (typeof window !== 'undefined' && window.location.pathname.startsWith('/mobile') && window.location.pathname !== '/mobile/onboarding') {
    window.location.replace('/mobile/onboarding');
  }
  return null;
}

async function refreshCredentialsInternal(creds: ZKACredentials): Promise<ZKACredentials | null> {
  if (!creds.refresh_token || !creds.device_id) return null;
  const epoch = mobileSessionEpoch;
  if (refreshInFlight && refreshInFlightEpoch === epoch) return refreshInFlight;

  const stillCurrent = async () => {
    if (epoch !== mobileSessionEpoch) return false;
    const active = await rawCredentials();
    return epoch === mobileSessionEpoch
      && active?.publicId === creds.publicId
      && active?.device_id === creds.device_id
      && active?.api_base_url === creds.api_base_url
      && active?.refresh_token === creds.refresh_token;
  };

  const request = (async (): Promise<ZKACredentials | null> => {
    try {
      const response = await fetch(`${resolveMobileApiBaseUrl(creds.api_base_url)}/api/mobile/refresh-token`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: creds.refresh_token }),
      });
      if (!(await stillCurrent())) return null;
      if (!response.ok) {
        if (response.status === 401 || response.status === 403) return invalidateMobileSession();
        return creds;
      }
      const payload = await response.json();
      if (!(await stillCurrent())) return null;
      if (!payload.access_token || !payload.refresh_token || payload.device_id !== creds.device_id) {
        return invalidateMobileSession();
      }
      return MobileStorage.updateTokens(payload.access_token, payload.refresh_token, payload.device_id, creds.refresh_token, epoch);
    } catch {
      return (await stillCurrent()) ? creds : null;
    }
  })();

  const flight = request.finally(() => {
    // A stale flight must not clear the NEW pairing's in-flight refresh.
    if (refreshInFlight === flight) refreshInFlight = null;
  });
  refreshInFlight = flight;
  refreshInFlightEpoch = epoch;
  return flight;
}

export const MobileStorage = {
  async saveCredentials(creds: ZKACredentials, expectedEpoch?: number): Promise<void> {
    if (expectedEpoch !== undefined && mobileSessionEpoch !== expectedEpoch) return;
    if (!/^[0-9a-fA-F]{16}$/.test(creds.publicId)) throw new Error('ID Cabinet invalide.');
    const existingVault = await rawVault();
    if (!/^[0-9a-fA-F]{64}$/.test(creds.masterKey) && !(existingVault && creds.masterKey === '')) {
      throw new Error('Clé Maître invalide.');
    }
    if (!creds.access_token || !creds.refresh_token || !creds.device_id) {
      throw new Error('Session mobile durable incomplète.');
    }

    const previous = await rawCredentials();
    const scopeChanged = !previous
      || previous.publicId !== creds.publicId
      || previous.device_id !== creds.device_id
      || previous.api_base_url !== creds.api_base_url;
    if (scopeChanged) {
      mobileSessionEpoch += 1;
      biometricAccessToken = null;
      unlockedVault = null;
      await erasePlatformApproval();
      await mobileStore().removeItem(STORE_SNAPSHOT_ID);
      await mobileStore().removeItem(STORE_BRIDGE_CONTEXT_ID);
      await mobileStore().removeItem(STORE_ACTION_QUEUE_ID);
      await mobileStore().removeItem(STORE_BIOMETRIC_VAULT_ID);
      unlockedVault = null;
      biometricAccessToken = null;
    }
    await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);

    if (expectedEpoch !== undefined && mobileSessionEpoch !== expectedEpoch) return;
    await mobileStore().setItem(STORE_CREDENTIALS_ID, creds);
    // Never promote a Pocket JWT into the desktop auth storage surface.
    try { localStorage.removeItem('token'); localStorage.removeItem('refresh_token'); } catch { /* ignore */ }
    try { await navigator.storage?.persist?.(); } catch { /* ignore */ }
  },

  async updateTokens(accessToken: string, refreshToken: string, deviceId: string, expectedRefreshToken?: string, expectedEpoch?: number): Promise<ZKACredentials | null> {
    const current = await rawCredentials();
    if (!current || current.device_id !== deviceId
      || (expectedRefreshToken !== undefined && current.refresh_token !== expectedRefreshToken)
      || (expectedEpoch !== undefined && mobileSessionEpoch !== expectedEpoch)) return null;
    const next: ZKACredentials = {
      ...current,
      access_token: accessToken,
      refresh_token: refreshToken,
      device_id: deviceId,
    };
    if (expectedEpoch !== undefined && mobileSessionEpoch !== expectedEpoch) return null;
    await this.saveCredentials(next, expectedEpoch);
    if (expectedEpoch !== undefined && mobileSessionEpoch !== expectedEpoch) return null;
    return this.getCredentials();
  },

  async saveLastSnapshot(data: any, targetDate: string): Promise<void> {
    const creds = await rawCredentials();
    if (!creds?.device_id || !targetDate) throw new Error('Snapshot mobile non scellable sans portée appareil/date.');
    const entry: SnapshotEntry = {
      data,
      saved_at: Date.now(),
      target_date: targetDate,
      cabinetPublicId: creds.publicId,
      deviceId: creds.device_id,
    };
    const envelope = await rawVault();
    if (envelope) {
      if (!unlockedVault) throw new Error('Coffre biométrique verrouillé.');
      unlockedVault.payload.snapshot = entry;
      await persistUnlockedVault();
      return;
    }
    await mobileStore().setItem(STORE_SNAPSHOT_ID, entry);
  },

  async getLastSnapshot(targetDate: string): Promise<SnapshotEntry | null> {
    const creds = await rawCredentials();
    if (!creds?.device_id || !targetDate) return null;
    // Drop legacy destructive offline mutations before trusting their possibly
    // optimistic cached snapshot; an unconfirmed deletion is never evidence.
    await this.getActionQueue();
    const envelope = await rawVault();
    const entry = envelope
      ? unlockedVault?.payload.snapshot ?? null
      : await mobileStore().getItem<SnapshotEntry>(STORE_SNAPSHOT_ID);
    if (!entry) return null;
    if (
      entry.target_date !== targetDate
      || entry.cabinetPublicId !== creds.publicId
      || entry.deviceId !== creds.device_id
    ) {
      return null;
    }
    return entry;
  },

  async saveBridgeContext(context: MobileBridgeContext): Promise<void> {
    const creds = await rawCredentials();
    if (!creds?.device_id) throw new Error('Session mobile non appairée.');
    if (!context.key || !context.type) throw new Error('Contexte mobile invalide.');
    const scoped = { ...context, cabinetPublicId: creds.publicId, deviceId: creds.device_id };
    if (await rawVault()) {
      if (!unlockedVault) throw new Error('Coffre biométrique verrouillé.');
      unlockedVault.payload.bridgeContext = scoped;
      await persistUnlockedVault();
      return;
    }
    await mobileStore().setItem(STORE_BRIDGE_CONTEXT_ID, scoped);
  },

  async getBridgeContext(): Promise<MobileBridgeContext | null> {
    const creds = await rawCredentials();
    if (!creds?.device_id) return null;
    const context = (await rawVault())
      ? unlockedVault?.payload.bridgeContext ?? null
      : await mobileStore().getItem<MobileBridgeContext>(STORE_BRIDGE_CONTEXT_ID);
    if (!context) return null;
    if (context.cabinetPublicId !== creds.publicId || context.deviceId !== creds.device_id) {
      await this.clearBridgeContext();
      return null;
    }
    return context;
  },

  async clearBridgeContext(): Promise<void> {
    if (await rawVault()) {
      if (!unlockedVault) return;
      unlockedVault.payload.bridgeContext = null;
      await persistUnlockedVault();
      return;
    }
    await mobileStore().removeItem(STORE_BRIDGE_CONTEXT_ID);
  },

  async getCredentials(): Promise<ZKACredentials | null> {
    let creds = await rawCredentials();
    if (!creds) return null;
    const envelope = await rawVault();
    if (envelope) {
      await sanitizePlaintextCopies(creds);
      creds = { ...creds, masterKey: unlockedVault?.payload.masterKey ?? '' };
    }
    if (!creds.refresh_token || !creds.device_id) return { ...creds, api_base_url: resolveMobileApiBaseUrl(creds.api_base_url) };

    const expiry = accessTokenExpiryMs(creds.access_token);
    if (expiry !== null && expiry <= Date.now() + 60_000 && (typeof navigator === 'undefined' || navigator.onLine !== false)) {
      const refreshed = await refreshCredentialsInternal(creds);
      if (!refreshed) return null;
      creds = refreshed;
    }
    return { ...creds, api_base_url: resolveMobileApiBaseUrl(creds.api_base_url) };
  },

  async refreshCredentials(): Promise<ZKACredentials | null> {
    const creds = await rawCredentials();
    if (!creds) return null;
    return refreshCredentialsInternal(creds);
  },

  async clearCredentials(): Promise<void> {
    // No partial unpair: credentials, clinical snapshots, pending actions,
    // bridge, biometric vault and cabinet themes must be cleared together.
    await clearSessionData();
  },

  async clearAll(): Promise<void> {
    await clearSessionData();
  },

  async isPaired(): Promise<boolean> {
    const creds = await this.getCredentials();
    if (!creds) return false;
    const vault = await rawVault();
    const masterReady = /^[0-9a-fA-F]{64}$/.test(creds.masterKey) || vault !== null;
    return !!(creds.publicId && masterReady && creds.access_token && creds.refresh_token && creds.device_id);
  },

  async hasCachedSnapshot(): Promise<boolean> {
    const vault = await rawVault();
    if (vault) return vault.has_snapshot;
    return (await mobileStore().getItem<SnapshotEntry>(STORE_SNAPSHOT_ID)) !== null;
  },

  async enqueueAction(url: string, method: string, body?: any, actionId?: string): Promise<string> {
    const creds = await rawCredentials();
    if (!creds?.device_id) throw new Error('Session mobile non appairée.');
    if (!isReplayablePocketAction({ url, method }, creds.api_base_url) || !hasBoundStatusIntent(body)) {
      throw new Error('Cette action ne peut pas être mise en attente hors ligne.');
    }
    await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);
    const queue = await this.getActionQueue();
    const id = actionId || (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);
    const action: QueuedAction = {
      id,
      url,
      method,
      body,
      timestamp: Date.now(),
      cabinetPublicId: creds.publicId,
      deviceId: creds.device_id,
    };
    queue.push(action);
    if (await rawVault()) {
      if (!unlockedVault) throw new Error('Coffre biométrique verrouillé.');
      unlockedVault.payload.actionQueue = queue;
      await persistUnlockedVault();
      return id;
    }
    await mobileStore().setItem(STORE_ACTION_QUEUE_ID, queue);
    return id;
  },

  async getActionQueue(): Promise<QueuedAction[]> {
    await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);
    const creds = await rawCredentials();
    if (!creds?.device_id) return [];
    const queue: QueuedAction[] = (await rawVault())
      ? unlockedVault?.payload.actionQueue ?? []
      : await mobileStore().getItem<QueuedAction[]>(STORE_ACTION_QUEUE_ID) || [];
    // Purge previously queued destructive/unknown mutations before any replay.
    // This also applies to an unlocked biometric vault, not just IndexedDB.
    const scoped = queue.filter(a =>
      a.cabinetPublicId === creds.publicId && a.deviceId === creds.device_id
    );
    const replayable = scoped.filter(a => isReplayablePocketAction(a, creds.api_base_url) && hasBoundStatusIntent(a.body));
    const abandonedUnsafeMutation = replayable.length !== scoped.length;
    if (replayable.length !== queue.length) {
      if (await rawVault()) {
        if (!unlockedVault) return [];
        unlockedVault.payload.actionQueue = replayable;
        if (abandonedUnsafeMutation) unlockedVault.payload.snapshot = null;
        await persistUnlockedVault();
      } else {
        await mobileStore().setItem(STORE_ACTION_QUEUE_ID, replayable);
        if (abandonedUnsafeMutation) await mobileStore().removeItem(STORE_SNAPSHOT_ID);
      }
    }
    return replayable;
  },

  async clearActionQueue(): Promise<void> {
    if (await rawVault()) {
      if (!unlockedVault) return;
      unlockedVault.payload.actionQueue = [];
      await persistUnlockedVault();
    } else {
      await mobileStore().removeItem(STORE_ACTION_QUEUE_ID);
    }
    await mobileStore().removeItem(LEGACY_ACTION_QUEUE_ID);
  },

  async removeActionFromQueue(id: string): Promise<void> {
    if (await rawVault()) {
      if (!unlockedVault) return;
      unlockedVault.payload.actionQueue = unlockedVault.payload.actionQueue.filter(a => a.id !== id);
      await persistUnlockedVault();
      return;
    }
    const queue: QueuedAction[] = await mobileStore().getItem<QueuedAction[]>(STORE_ACTION_QUEUE_ID) || [];
    await mobileStore().setItem(STORE_ACTION_QUEUE_ID, queue.filter(a => a.id !== id));
  },

  setBiometricAccessToken(token: string | null): void {
    invalidatePlatformMemory();
    biometricAccessToken = token;
  },

  getBiometricAccessToken(): string | null {
    return biometricAccessToken;
  },

  clearBiometricAccessToken(): void {
    invalidatePlatformMemory();
    biometricAccessToken = null;
  },

  async capturePlatformVaultContext(): Promise<PlatformVaultContext> {
    const vault = unlockedVault, token = biometricAccessToken;
    const epoch = mobileSessionEpoch, generation = platformGeneration;
    if (!vault || !token) throw new Error('Vérification biométrique en ligne requise.');
    const creds = await rawCredentials();
    if (!creds?.device_id) throw new Error('Session mobile non appairée.');
    const ctx = {
      epoch, generation, token, apiBaseUrl: resolveMobileApiBaseUrl(creds.api_base_url),
      deviceId: creds.device_id, publicId: creds.publicId, credentialId: vault.envelope.credential_id,
    };
    await verifyPlatformContext(ctx);
    return ctx;
  },

  async assertPlatformVaultContext(ctx: PlatformVaultContext): Promise<void> {
    await verifyPlatformContext(ctx);
  },

  async savePlatformApproval(proof: string, ctx: PlatformVaultContext): Promise<void> {
    if (!validLocalApproval(proof, ctx)) throw new Error('Autorisation SuperAdmin incompatible.');
    return queuePlatform(async () => {
      const vault = await verifyPlatformContext(ctx);
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const ciphertext = await crypto.subtle.encrypt(
        { name: 'AES-GCM', iv, additionalData: platformAad(ctx) },
        vault.key, new TextEncoder().encode(proof),
      );
      await verifyPlatformContext(ctx);
      await mobileStore().setItem<PlatformApprovalEnvelope>(STORE_PLATFORM_APPROVAL_ID, {
        version: 1, iv: bytesToBase64Url(iv), ciphertext: bytesToBase64Url(new Uint8Array(ciphertext)),
      });
      // A lock or scope change during the IndexedDB write must not surface success.
      currentPlatformVault(ctx);
    });
  },

  async getPlatformApproval(ctx: PlatformVaultContext): Promise<string | null> {
    return queuePlatform(async () => {
      const vault = await verifyPlatformContext(ctx);
      const envelope = await mobileStore().getItem<PlatformApprovalEnvelope>(STORE_PLATFORM_APPROVAL_ID);
      await verifyPlatformContext(ctx);
      if (!envelope) return null;
      if (envelope.version !== 1) throw new Error('Coffre SuperAdmin incompatible.');
      const clear = await crypto.subtle.decrypt({
        name: 'AES-GCM', iv: base64UrlToBytes(envelope.iv), additionalData: platformAad(ctx),
      }, vault.key, base64UrlToBytes(envelope.ciphertext));
      await verifyPlatformContext(ctx);
      const proof = new TextDecoder().decode(clear);
      return validLocalApproval(proof, ctx) ? proof : null;
    });
  },

  async clearPlatformApproval(): Promise<void> {
    await erasePlatformApproval();
  },

  async getBiometricVaultEnvelope(): Promise<BiometricVaultEnvelope | null> {
    return rawVault();
  },

  async isBiometricVaultUnlocked(): Promise<boolean> {
    return unlockedVault !== null;
  },

  async sealBiometricVault(input: { credentialId: string; prfSalt: string; prfOutput: ArrayBuffer | Uint8Array }): Promise<void> {
    const creds = await rawCredentials();
    if (!creds?.device_id || !/^[0-9a-fA-F]{64}$/.test(creds.masterKey)) {
      throw new Error('Clé maître indisponible pour le scellement biométrique.');
    }
    await erasePlatformApproval();
    const key = await importPrfKey(input.prfOutput);
    const payload: BiometricVaultPayload = {
      masterKey: creds.masterKey,
      snapshot: await mobileStore().getItem<SnapshotEntry>(STORE_SNAPSHOT_ID),
      bridgeContext: await mobileStore().getItem<MobileBridgeContext>(STORE_BRIDGE_CONTEXT_ID),
      actionQueue: await mobileStore().getItem<QueuedAction[]>(STORE_ACTION_QUEUE_ID) || [],
    };
    const encrypted = await encryptVaultPayload(key, payload);
    const envelope: BiometricVaultEnvelope = {
      version: 1,
      credential_id: input.credentialId,
      prf_salt: input.prfSalt,
      publicId: creds.publicId,
      deviceId: creds.device_id,
      ...encrypted,
      has_snapshot: payload.snapshot !== null,
    };
    await mobileStore().setItem(STORE_BIOMETRIC_VAULT_ID, envelope);
    unlockedVault = { key, payload, envelope };
    await sanitizePlaintextCopies(creds);
  },

  async unlockBiometricVault(prfOutput: ArrayBuffer | Uint8Array): Promise<void> {
    const envelope = await rawVault();
    const creds = await rawCredentials();
    if (!envelope || !creds?.device_id) throw new Error('Coffre biométrique introuvable.');
    if (envelope.publicId !== creds.publicId || envelope.deviceId !== creds.device_id) {
      throw new Error('Coffre biométrique incompatible avec cet appareil.');
    }
    const key = await importPrfKey(prfOutput);
    const payload = await decryptVaultPayload(key, envelope);
    unlockedVault = { key, payload, envelope };
    await sanitizePlaintextCopies(creds);
  },

  lockBiometricVault(): void {
    invalidatePlatformMemory();
    unlockedVault = null;
    biometricAccessToken = null;
  },

  async disableBiometricVault(): Promise<void> {
    if (!unlockedVault) throw new Error('Coffre biométrique verrouillé.');
    const creds = await rawCredentials();
    if (!creds?.device_id) throw new Error('Session mobile non appairée.');
    const payload = unlockedVault.payload;
    biometricAccessToken = null;
    await erasePlatformApproval();
    await mobileStore().setItem(STORE_CREDENTIALS_ID, { ...creds, masterKey: payload.masterKey });
    if (payload.snapshot) await mobileStore().setItem(STORE_SNAPSHOT_ID, payload.snapshot);
    else await mobileStore().removeItem(STORE_SNAPSHOT_ID);
    if (payload.bridgeContext) await mobileStore().setItem(STORE_BRIDGE_CONTEXT_ID, payload.bridgeContext);
    else await mobileStore().removeItem(STORE_BRIDGE_CONTEXT_ID);
    if (payload.actionQueue.length) await mobileStore().setItem(STORE_ACTION_QUEUE_ID, payload.actionQueue);
    else await mobileStore().removeItem(STORE_ACTION_QUEUE_ID);
    await mobileStore().removeItem(STORE_BIOMETRIC_VAULT_ID);
    unlockedVault = null;
    biometricAccessToken = null;
  },
};
