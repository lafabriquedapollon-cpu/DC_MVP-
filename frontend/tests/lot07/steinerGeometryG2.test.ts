import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { computeSteinerAnglesV2 } from '../../src/features/ortho/steinerGeometryG2';
import { computeStep3Data } from '../../src/features/ortho/cephaloUtils';

type GoldRow = { id: string; input: unknown; expected: Record<'SNA'|'SNB'|'ANB', number> | null };
const corpus = JSON.parse(readFileSync(new URL('../../../lab/lot07_d4_steiner_goldset.json', import.meta.url), 'utf8')) as {
  tolerance_deg: number; cases: GoldRow[];
};

describe('isolated Steiner V2 geometry — synthetic only', () => {
  for (const row of corpus.cases) {
    it(row.id, () => {
      const actual = computeSteinerAnglesV2(row.input);
      if (row.expected === null) {
        expect(actual).toBeNull();
      } else {
        expect(actual).not.toBeNull();
        expect(Object.keys(actual!).sort()).toEqual(['ANB', 'SNA', 'SNB']);
        for (const key of ['SNA', 'SNB', 'ANB'] as const) {
          expect(Math.abs(actual![key] - row.expected[key])).toBeLessThanOrEqual(corpus.tolerance_deg);
        }
      }
    });
  }
  it('legacy V1 intermediate rounding remains distinct', () => {
    const row = corpus.cases.find(r => r.id === 'round-only-at-display')!;
    const pts = row.input as Record<string, [number, number]>;
    const legacyInput = Object.entries(pts).map(([id, [x, y]]) => ({ id, x, y }));
    const legacy = computeStep3Data(legacyInput as unknown as Parameters<typeof computeStep3Data>[0], '', 'M', null);
    expect(legacy.osseuse?.anb).toBe(2.0);
    const actual = computeSteinerAnglesV2(row.input)!;
    expect(actual.ANB).toBeCloseTo(2.08, 9);
    expect(Math.round(actual.ANB * 10) / 10).toBe(2.1);
  });
  it('nonfinite inputs fail closed', () => {
    const base = corpus.cases[0].input as Record<string, unknown>;
    for (const value of [NaN, Infinity, -Infinity]) {
      expect(computeSteinerAnglesV2({...base, A: [value, 1]})).toBeNull();
    }
  });
  it('corpus IDs are unique and complete', () => {
    expect(corpus.cases).toHaveLength(29);
    expect(new Set(corpus.cases.map(r => r.id)).size).toBe(29);
  });
});
