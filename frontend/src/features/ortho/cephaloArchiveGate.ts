/** Strict wire contract returned by /patients/:id/cephalo-validation. */
export interface CephaloArchiveValidation {
  valid: boolean;
  fatals: string[];
  warnings: string[];
}

export function canArchiveCephaloValidation(value: CephaloArchiveValidation | null): boolean {
  return value?.valid === true && Array.isArray(value.fatals) && value.fatals.length === 0;
}

/** PDF transport is a Blob: preserve structured 409/422 refusals instead of a generic toast. */
async function readPDFError(error: unknown): Promise<{detail: unknown; status: number | undefined}> {
  const response = (error as { response?: { data?: unknown; status?: number } })?.response;
  let body: unknown = response?.data;
  if (typeof Blob !== 'undefined' && body instanceof Blob) {
    try {
      // Native Blob.text() works in browsers, but jsdom's Blob lacks it.
      // FileReader preserves the same observable response contract in both.
      const raw = typeof body.text === 'function'
        ? await body.text()
        : await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result ?? ''));
          reader.onerror = () => reject(reader.error);
          reader.readAsText(body as Blob);
        });
      body = JSON.parse(raw);
    } catch { body = null; }
  }
  const detail = body && typeof body === 'object' && 'detail' in body
    ? (body as { detail: unknown }).detail : null;
  return { detail, status: response?.status };
}

export async function cephaloArchiveErrorMessage(error: unknown): Promise<string> {
  const {detail, status} = await readPDFError(error);
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (detail && typeof detail === 'object') {
    const structured = detail as { message?: unknown; fatals?: unknown };
    if (Array.isArray(structured.fatals) && typeof structured.fatals[0] === 'string')
      return 'Archivage refusé : ' + structured.fatals[0];
    if (typeof structured.message === 'string') return structured.message;
  }
  if (status === 409) return "L'étude a changé : rechargez-la avant l'archivage.";
  if (status === 403) return "Archivage refusé : autorisation insuffisante.";
  if (status === 422) return "Archivage refusé : vérifiez les incohérences signalées.";
  return "Erreur lors de l'archivage.";
}

/** Non-archived PDF: report the existing server reason; never imply official archiving. */
export async function cephaloDraftErrorMessage(error: unknown): Promise<string> {
  const {detail, status} = await readPDFError(error);
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (detail && typeof detail === 'object') {
    const structured = detail as { message?: unknown; fatals?: unknown };
    if (typeof structured.message === 'string' && structured.message.trim()) return structured.message;
    if (Array.isArray(structured.fatals) && typeof structured.fatals[0] === 'string')
      return 'Pré-bilan non généré : ' + structured.fatals[0];
  }
  if (status === 409) return "L'étude a changé : rechargez-la avant de générer le PDF.";
  if (status === 403) return "Pré-bilan non généré : autorisation insuffisante.";
  if (status === 422) return "Pré-bilan non généré : vérifiez les observations enregistrées et la révision de l'étude.";
  return "Impossible de générer le pré-bilan. Réessayez après avoir vérifié l’étude.";
}
