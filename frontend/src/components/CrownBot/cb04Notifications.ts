// Pure session-memory engine; no transport, storage or timers.
import { parseBriefingCB04, type Source } from './cb04BriefingProjection';
type Kind = 'waiting'|'debts'|'unassigned'|'overdue'|'due_today';
type Marker = 'new'|'seen'|'hidden';
type Scope = string; // opaque authenticated session + tenant + principal + rights + workstation context
export type CB04Notification = {kind:Kind; date:string; asOf:string; count:number; marker:Marker};
type Alert = CB04Notification;
const kinds:Kind[]=['waiting','debts','unassigned','overdue','due_today'];
const sourceOf:Record<Kind,Source>={waiting:'agenda',debts:'finance',unassigned:'lab',overdue:'deadlines',due_today:'deadlines'};
const isCount=(v:unknown):v is number=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=0;
export function createCB04Notifications(){
  let scope:Scope|null=null, enabled=false, generation=0, request=0;
  let current:Alert[]=[];
  // At most five bounded records, one per kind for the current server day.
  let history:Partial<Record<Kind,{date:string;marker:Marker;asOf:string;count:number}>>={};
  let day:string|null=null;
  const reset=()=>{generation++;request++;current=[];history={};day=null;enabled=false;};
  const snapshot=()=>current.map(a=>({...a}));
  return {
    setContext(next:Scope|null){
      if(next!==scope){reset();scope=next;}
    },
    setOptIn(value:boolean){
      if(value===true&&scope!==null&&scope.length>0){if(!enabled){reset();enabled=true;}}
      else reset();
    },
    endSession(){reset();scope=null;},
    begin(){
      if(!enabled||!scope)return null;
      current=[];
      return Object.freeze({generation,request:++request});
    },
    // A completed explicit refresh only; no repeat from timers or passive renders.
    complete(ticket:{generation:number;request:number}|null, payload:Partial<Record<Source,unknown>>){
      if(!enabled||!scope||!ticket||ticket.generation!==generation||ticket.request!==request)return snapshot();
      request++; // single-use completion
      current=[];
      const candidates:Alert[]=[];
      const validDates=new Set<string>();
      for(const kind of kinds){
        const source=sourceOf[kind], raw=payload[source];
        const parsed=parseBriefingCB04(source,raw);
        if(!parsed)continue;
        validDates.add(parsed.date);
        const v=raw as Record<string,unknown>;
        const count=kind==='waiting'?(v.status_counts as Record<string,unknown>).EN_S_ATTENTE??0:
          kind==='debts'?v.patients_with_debt:kind==='unassigned'?v.unassigned_open_jobs:(v.deadline_counts as Record<string,unknown>)[kind];
        if(!isCount(count))continue;
        candidates.push({kind,date:parsed.date,asOf:parsed.asOf,count,marker:'new'});
      }
      // Mixed server days are ambiguous; no stale or partial notification.
      if(validDates.size!==1)return snapshot();
      const nextDay=[...validDates][0];
      if(day!==null&&nextDay<day)return snapshot();
      if(nextDay!==day){history={};day=nextDay;}
      for(const a of candidates){
        const old=history[a.kind];
        if(old&&Date.parse(a.asOf)<Date.parse(old.asOf))continue;
        if(old&&Date.parse(a.asOf)===Date.parse(old.asOf)&&old.count!==a.count)continue;
        // Marker survives a refresh, changed count, zero, or temporary denial within the same day.
        // A hidden item is never presented again that day.
        a.marker=old?.marker??'new';
        history[a.kind]={date:a.date,marker:a.marker,asOf:a.asOf,count:a.count};
        if(a.count>0&&a.marker!=='hidden')current.push(a);
      }
      return snapshot();
    },
    mark(kind:Kind,marker:'seen'|'hidden'){
      if(!enabled||!scope||!kinds.includes(kind)||(marker!=='seen'&&marker!=='hidden'))return snapshot();
      const a=current.find(x=>x.kind===kind);
      if(!a)return snapshot();
      history[kind]={date:a.date,marker,asOf:a.asOf,count:a.count};
      current=marker==='hidden'?current.filter(x=>x.kind!==kind):current.map(x=>x.kind===kind?{...x,marker}:x);
      return snapshot();
    },
    snapshot,
  };
}
