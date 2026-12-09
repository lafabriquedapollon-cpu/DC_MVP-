import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CrownBotDailyBriefingCB04, parseBriefingCB04 } from '../src/components/CrownBot/CrownBotDailyBriefingCB04';
const mocks=vi.hoisted(()=>({get:vi.fn(),state:{user:{id:1,employer_id:1,role:'DENTISTE',permissions:{}},isAuthenticated:true},listeners:new Set<()=>void>()}));
vi.mock('../src/services/api',()=>({api:{get:mocks.get},DESKTOP_SESSION_EXIT_EVENT:'digitalcrown:desktop-session-exit'}));
vi.mock('../src/stores/useAuthStore',()=>({useAuthStore:{getState:()=>mocks.state,subscribe:(f:()=>void)=>{mocks.listeners.add(f);return ()=>mocks.listeners.delete(f)}}}));
const date='2026-12-09',as_of=date+'T12:00:00+01:00';
const agenda={date,as_of,source:'appointments',total_appointments:3,status_counts:{'PRÉVU':2,EN_S_ATTENTE:1}};
const finance={date,as_of,source:'active_acts_visible_payments',eligible_patients:2,patients_with_debt:1,patients_without_billing_basis:1,total_known_due:700};
const lab={date,as_of,source:'lab_jobs',total_open_jobs:2,status_counts:{READY:1,SENT:1},unassigned_open_jobs:0,remake_open_jobs:1};
const respond=(path:string)=>({status:200,data:path.endsWith('-lab')?lab:path.endsWith('-debts')?finance:agenda});
beforeEach(()=>{mocks.get.mockReset().mockImplementation(async(path:string)=>respond(path));mocks.state.user.id=1;mocks.state.isAuthenticated=true;});
afterEach(()=>cleanup());
const start=()=>fireEvent.click(screen.getByRole('button',{name:'Charger le briefing'}));
const done=()=>screen.findByText('Rendez-vous (tous statuts)');
describe('CB04 strict projection',()=>{
  it.each([['agenda',agenda],['finance',finance],['lab',lab]] as const)('accepts %s', (source,value)=>expect(parseBriefingCB04(source,value)).not.toBeNull());
  it.each([
    {...agenda,patient_id:101},{...agenda,status_counts:{ABSENT:1,SECRET:2}},
    {...agenda,total_appointments:4},{...agenda,total_appointments:'3'},{...agenda,as_of:'SYNTHETIC_PRIVATE'},
    {...agenda,date:'2026-02-30',as_of:'2026-02-30T12:00:00Z'},
    {...agenda,status_counts:{'PRÉVU':3,EN_S_ATTENTE:0}},
  ])('rejects invalid agenda %j',v=>expect(parseBriefingCB04('agenda',v)).toBeNull());
  it.each([{...finance,total_known_due:Infinity},{...finance,patients_with_debt:3},{...finance,total_known_due:0},{...finance,notes:'PRIVATE'}])('rejects invalid finance',v=>expect(parseBriefingCB04('finance',v)).toBeNull());
  it.each([{...lab,overdue_jobs:1},{...lab,status_counts:{DELIVERED:2}},{...lab,remake_open_jobs:3},{...lab,status_counts:{READY:true,SENT:1}}])('rejects invalid lab',v=>expect(parseBriefingCB04('lab',v)).toBeNull());
  it('allows empty sources',()=>{expect(parseBriefingCB04('agenda',{...agenda,total_appointments:0,status_counts:{}})).not.toBeNull();expect(parseBriefingCB04('lab',{...lab,total_open_jobs:0,status_counts:{},remake_open_jobs:0})).not.toBeNull()});
});
describe('CB04 component, synthetic transport',()=>{
  it('no request on mount; explicit three GETs; shows values and provenance',async()=>{
    render(<CrownBotDailyBriefingCB04/>);expect(mocks.get).not.toHaveBeenCalled();start();await done();
    expect(mocks.get.mock.calls.map(c=>c[0])).toEqual(['/intelligence/briefing-cb04','/intelligence/briefing-cb04-debts','/intelligence/briefing-cb04-lab']);
    expect(screen.getByText('Solde connu')).toBeTruthy();expect(screen.getByText('Travaux ouverts')).toBeTruthy();expect(screen.getAllByText(/Source :/)).toHaveLength(3);
  });
  it.each([403,404,503])('renders isolated status %s, not zero or private payload',async(status)=>{
    mocks.get.mockImplementation(async(path:string)=>path.endsWith('-debts')?{status,data:{detail:'SYNTHETIC_PRIVATE'}}:respond(path));
    render(<CrownBotDailyBriefingCB04/>);start();await done();
    expect(screen.queryByText('Solde connu')).toBeNull();expect(screen.queryByText('SYNTHETIC_PRIVATE')).toBeNull();expect(screen.getByText(status===403?'Accès non autorisé.':status===404?'Source désactivée ou indisponible.':'Source indisponible. Réessayez manuellement.')).toBeTruthy();
  });
  it.each([401,402,423])('clears all on %s',async(status)=>{
    mocks.get.mockImplementation(async(path:string)=>{if(path.endsWith('-lab'))throw {response:{status}};return respond(path)});
    render(<CrownBotDailyBriefingCB04/>);start();await screen.findByRole('alert');expect(screen.queryByText('Solde connu')).toBeNull();expect(screen.queryByText('Rendez-vous (tous statuts)')).toBeNull();
  });
  it('rejects an unexpected response field',async()=>{mocks.get.mockImplementation(async(path:string)=>path.endsWith('-lab')?{status:200,data:{...lab,patient:'PRIVATE'}}:respond(path));render(<CrownBotDailyBriefingCB04/>);start();await done();expect(screen.queryByText('Travaux ouverts')).toBeNull();expect(screen.queryByText('PRIVATE')).toBeNull()});
  it('aborts late requests on principal change',async()=>{
    let resolve!: (value:unknown)=>void;const pending=new Promise(r=>resolve=r);mocks.get.mockReturnValue(pending);
    render(<CrownBotDailyBriefingCB04/>);start();const signal=mocks.get.mock.calls[0][1].signal;
    act(()=>{mocks.state.user.id=2;mocks.listeners.forEach(f=>f())});expect(signal.aborted).toBe(true);
    await act(async()=>resolve({status:200,data:agenda}));expect(screen.queryByText('Rendez-vous (tous statuts)')).toBeNull();
  });
  it('clears on close and logout',async()=>{render(<CrownBotDailyBriefingCB04/>);start();await done();fireEvent.click(screen.getByRole('button',{name:'Fermer le briefing'}));expect(screen.queryByText('Solde connu')).toBeNull();start();await done();act(()=>window.dispatchEvent(new Event('digitalcrown:desktop-session-exit')));expect(screen.queryByText('Solde connu')).toBeNull();expect((screen.getByRole('button',{name:'Charger le briefing'}) as HTMLButtonElement).disabled).toBe(true)});
  it('stable live announcement and focus during request, duplicate click ignored',async()=>{
    let resolve!: (value:unknown)=>void;const pending=new Promise(r=>resolve=r);
    mocks.get.mockReturnValue(pending);
    render(<CrownBotDailyBriefingCB04/>);
    const button=screen.getByRole('button',{name:'Charger le briefing'});
    button.focus();fireEvent.click(button);
    expect(document.activeElement).toBe(button);expect(button.getAttribute('aria-disabled')).toBe('true');
    expect(screen.getByRole('status').textContent).toBe('Chargement du briefing…');
    fireEvent.click(button);expect(mocks.get).toHaveBeenCalledTimes(3);
    await act(async()=>resolve({status:403,data:{detail:'SYNTHETIC_PRIVATE'}}));
    expect(screen.getByRole('status').textContent).toContain('Briefing chargé.');
    expect(screen.getByRole('status').textContent).toContain('Impayés du jour: Accès non autorisé.');
    expect(screen.getByRole('status').textContent).not.toContain('SYNTHETIC_PRIVATE');
    expect(document.activeElement).toBe(button);expect(button.getAttribute('aria-disabled')).toBe('false');
  });
  it('refresh clears stale values before failure',async()=>{render(<CrownBotDailyBriefingCB04/>);start();await done();mocks.get.mockImplementation(async()=>({status:503,data:{}}));fireEvent.click(screen.getByRole('button',{name:'Actualiser'}));await waitFor(()=>expect(screen.getAllByText('Source indisponible. Réessayez manuellement.')).toHaveLength(3));expect(screen.queryByText('Solde connu')).toBeNull()});
});
