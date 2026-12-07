/** Isolated Steiner V2 planar geometry; no clinical callers.
 * Input landmarks must already belong to one Euclidean coordinate frame.
 * Source, orientation and landmark attestation are NOT provided here.
 */
export type SteinerTripletV2 = Readonly<{ SNA: number; SNB: number; ANB: number }>;
type Point = readonly [number, number];
const KEYS = ['S', 'N', 'A', 'B'] as const;
const COLLINEAR_EPS = 1e-12; // dimensionless numerical ambiguity guard

function point(value: unknown): Point | null {
  if (!Array.isArray(value) || value.length !== 2) return null;
  const [x, y] = value;
  return typeof x === 'number' && typeof y === 'number' &&
    Number.isFinite(x) && Number.isFinite(y) ? [x, y] : null;
}

function unit(origin: Point, target: Point): Point | null {
  const dx = target[0] - origin[0], dy = target[1] - origin[1];
  const length = Math.hypot(dx, dy);
  return Number.isFinite(length) && length !== 0 ? [dx / length, dy / length] : null;
}

const cross = (u: Point, v: Point): number => u[0] * v[1] - u[1] * v[0];
const angle = (u: Point, v: Point, c: number): number =>
  Math.atan2(Math.abs(c), u[0] * v[0] + u[1] * v[1]) * (180 / Math.PI);

/** Atomic raw angles in degrees. No display rounding or clinical interpretation. */
export function computeSteinerAnglesV2(input: unknown): SteinerTripletV2 | null {
  if (input === null || typeof input !== 'object' || Array.isArray(input)) return null;
  const raw = input as Record<string, unknown>;
  if (Object.keys(raw).length !== 4 || !KEYS.every(k => Object.prototype.hasOwnProperty.call(raw, k))) return null;
  const s = point(raw.S), n = point(raw.N), pa = point(raw.A), pb = point(raw.B);
  if (!s || !n || !pa || !pb) return null;
  const u = unit(n, s), a = unit(n, pa), b = unit(n, pb);
  if (!u || !a || !b) return null;
  const ca = cross(u, a), cb = cross(u, b);
  if (Math.min(Math.abs(ca), Math.abs(cb)) <= COLLINEAR_EPS || (ca > 0) !== (cb > 0)) return null;
  const SNA = angle(u, a, ca), SNB = angle(u, b, cb), ANB = SNA - SNB;
  return [SNA, SNB, ANB].every(Number.isFinite) ? { SNA, SNB, ANB: ANB === 0 ? 0 : ANB } : null;
}
