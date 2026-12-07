import {readFileSync} from 'node:fs';
import {describe,it,expect} from 'vitest';
import {computeTweedTripletV2} from '../../src/features/ortho/tweedTripletG2';
import {computeStep3Data} from '../../src/features/ortho/cephaloUtils';
type Row={id:string;input:unknown;expected:{plane:string;FMA:number;IMPA:number;FMIA:number}|null};
const c=JSON.parse(readFileSync(new URL('../../../lab/lot07_d4_tweed_goldset.json',import.meta.url),'utf8')) as {cases:Row[]};
describe('Tweed synthetic only',()=>{
 for(const row of c.cases)it(row.id,()=>{
  const r=computeTweedTripletV2(row.input),e=row.expected;
  if(e===null){expect(r).toBeNull();return;}
  expect(r).not.toBeNull();expect(Object.keys(r!).sort()).toEqual(Object.keys(e).sort());expect(r!.plane).toBe(e.plane);
  for(const k of ['FMA','IMPA','FMIA'] as const)expect(Math.abs(r![k]-e[k])).toBeLessThanOrEqual(1e-9);
  expect(Math.abs(r!.FMA+r!.IMPA+r!.FMIA-180)).toBeLessThanOrEqual(1e-9);
 });
 it('legacy Go-Me remains distinct',()=>{
  const p=(c.cases[0].input as {landmarks:Record<string,[number,number]>}).landmarks;
  const pts=Object.entries(p).map(([id,[x,y]])=>({id,x,y}));
  expect(computeStep3Data(pts as unknown as Parameters<typeof computeStep3Data>[0],'','M',null).osseuse?.angle_tweed).toBe(35);
  expect(computeTweedTripletV2(c.cases[0].input)!.FMA).toBeCloseTo(25,9);
 });
 it('nonfinite refusal',()=>{const d=c.cases[0].input as {landmarks:Record<string,unknown>};for(const x of [NaN,Infinity,-Infinity])expect(computeTweedTripletV2({...d,landmarks:{...d.landmarks,Me:[x,1]}})).toBeNull();});
 it('complete',()=>{expect(c.cases).toHaveLength(38);expect(new Set(c.cases.map(r=>r.id)).size).toBe(38);});
});
