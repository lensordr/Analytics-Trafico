'use strict';
// Planning: every tractor is a row with its trailer and its trips; the next step of a trip is a button on its card.
// Trailers wait on the right: drag one onto a tractor (or click it) to swap. Trips before DK_FROM are never brought up.
const DK_FROM='2027-01-01';
let dkChip='all',dkFind='',dkDrag=null,dkTrailerFind='';
const dkIcon={calendar:'<path d="M4 6h16v14H4zM4 10h16M8 3v4M16 3v4"/>',swap:'<path d="M4 8h13l-3.5-3.5M20 16H7l3.5 3.5"/>',check:'<path d="m5 12.5 4.5 4.5L19 7.5"/>',plus:'<path d="M12 5v14M5 12h14"/>',left:'<path d="m14.5 5-7 7 7 7"/>',right:'<path d="m9.5 5 7 7-7 7"/>',
  search:'<circle cx="11" cy="11" r="6"/><path d="m20 20-4.5-4.5"/>',pin:'<path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.500C5 14.800 12 21 12 21Z"/><circle cx="12" cy="9.500" r="2.300"/>',alert:'<path d="M12 4 2.500 20h19L12 4Z"/><path d="M12 10v4.500M12 17.200v.1"/>',edit:'<path d="m4 20 1-4L16.500 4.500l3 3L8 19l-4 1Z"/>'};
const dkSvg=name=>`<svg class="dk-i" viewBox="0 0 24 24" aria-hidden="true">${dkIcon[name]}</svg>`;
const dkToday=()=>dayOf(state.now);
const dkTruck=id=>state.trucks.find(t=>t.id===Number(id));
const dkTrailer=id=>(state.trailers||[]).find(t=>t.id===Number(id));
const dkDriver=t=>state.drivers.find(d=>d.id===t?.driver_id);
const dkPlace=id=>getLocation(id);
const dkDayName=day=>day===dkToday()?'today':day===addDays(dkToday(),1)?'tomorrow':day===addDays(dkToday(),-1)?'yesterday':formatDay(day);
const dkMine=o=>dayOf(o.pickup_at)>=DK_FROM;

// The board works by day, so two trips of a tractor on the same day are normal: only the other warnings are shown.
const dkWarn=text=>{const kept=String(text||'').split(/(?<=\.)\s+/).filter(s=>s&&!/overlap|Check the next order/i.test(s)||/trailer/i.test(s)).join(' ');return kept?' '+kept:'';};

// A short message at the bottom; with `undo`, a button takes the action back.
let dkSnackTimer;
function dkSnack(message,{error=false,undo=null}={}){let el=$('#dk-snack');if(!el){el=document.createElement('div');el.id='dk-snack';el.setAttribute('role','status');}
  ($('#modal').open?$('#modal'):document.body).append(el);el.className=error?'error':'';el.innerHTML=`<span>${esc(message)}</span>${undo?'<button type="button">Undo</button>':''}`;el.hidden=false;
  if(undo)el.querySelector('button').onclick=async()=>{el.hidden=true;try{await undo();await refresh();dkSnack('Undone.');}catch(e){dkSnack(e.message,{error:true});}};
  clearTimeout(dkSnackTimer);dkSnackTimer=setTimeout(()=>{el.hidden=true;},undo?12000:error?9000:5000);}

// The load a trailer has now: the trip on the road it belongs to, and whether it waits for a tractor.
function dkLoad(trailerId){if(!trailerId)return null;
  for(const o of state.orders){if(o.status!=='In transit')continue;const next=nextStop(o);if(!next||trailerAtStop(o,next.seq).id!==trailerId)continue;const last=lastDoneStop(o),stops=orderStops(o);
    return {o,to:dkPlace(stops[stops.length-1].location_id),waiting:last?.kind==='Tractor change'&&!last.picked_up_at,change:last};}
  return null;}
const dkCity=p=>esc(p?.city||'?');
// The trailer of each tractor on a day (`on`) and where the free ones are (`at`): what they have now plus the swaps
// planned up to that day (`skip`: one left out). Without a day, or before today: as it is now.
function dkHitches(day='',skip=0){const on=new Map(state.trucks.filter(t=>!t.archived_at).map(t=>[t.id,t.trailer_id||null])),at=new Map((state.trailers||[]).map(t=>[t.id,t.parked_location_id||null]));
  if(day>=dkToday())for(const p of state.trailer_plans||[]){if(p.day>day||p.id===skip||!on.has(p.truck_id))continue;const old=on.get(p.truck_id),next=p.trailer_id||null;if(old===next)continue;
    const other=next&&[...on].find(([,id])=>id===next)?.[0];on.set(p.truck_id,next);at.set(next,null);if(other)on.set(other,old);else if(old)at.set(old,p.location_id);}
  return {on,at};}
const dkTrailerOn=(t,day)=>t?dkTrailer(dkHitches(day).on.get(t.id)):null;
// The swap planned for a tractor on a later day; on today's board, the one that should be made by now.
const dkPlanOf=(truckId,day)=>(state.trailer_plans||[]).filter(p=>p.truck_id===truckId&&(day>dkToday()?p.day===day:day===dkToday()&&p.day<=day&&(p.trailer_id||null)!==(dkTruck(truckId)?.trailer_id||null))).pop()||null;
// A place in words: our own base is just “the base”.
const dkAt=p=>p&&p.id===homeBase()?.id?'the base':dkCity(p),dkIn=p=>p&&p.id===homeBase()?.id?'at the base':`in ${dkCity(p)}`;
// The load a tractor has with a trailer: on a later day, one it carries now or one that waits for it.
const dkLoadOn=(id,t)=>{const load=dkLoad(id);return load&&(t?.trailer_id===id||load.waiting)?load:null;};
const dkLoadText=load=>load?`Loaded for ${dkCity(load.to)}`:'Empty';
// Trips of January on whose next step is due before today.
function dkOpen(){const today=dkToday();return state.orders.filter(o=>dkMine(o)&&['Planned','In transit'].includes(o.status)).map(o=>({o,s:nextStop(o)})).filter(x=>x.s&&dayOf(x.s.planned_at)<today)
  .sort((a,b)=>a.s.planned_at.localeCompare(b.s.planned_at));}
const dkStepWord=(o,s)=>s.kind==='Loading'?'Loaded':s.kind==='Unloading'?'Unloaded':s.kind==='Tractor change'?'Swap trailer':'Swapped';
const dkEnds=o=>{const stops=orderStops(o);return [dkPlace(stops[0].location_id),dkPlace(stops[stops.length-1].location_id)];};

// A swap planned ahead: once loaded, the trailer is left (usually at the base) and another one is taken.
const dkPlanned=o=>orderStops(o).find(s=>s.kind==='Tractor change'&&s.status!=='Done')||null;
const dkPlannedText=s=>`leaves it ${dkIn(dkPlace(s.location_id))}${s.next_trailer_id?`, takes ${esc(dkTrailer(s.next_trailer_id)?.plate||'?')}`:''}`;
function dkCard(t,row){const {o,p,state:st}=t,[from,to]=dkEnds(o),next=nextStop(o),mine=next&&next.seq>=p.first&&next.seq<=p.last&&(p.first===1||next.seq>p.first)&&t.turn,relay=hasRelay(o)&&p.last<orderStops(o).length;
  const waits=hasRelay(o)&&next&&orderStops(o).find(s=>s.seq===p.first&&s.kind==='Tractor change'&&!s.picked_up_at),overdue=mine&&dayOf(next.planned_at)<dkToday()&&dkMine(o);
  const done=st==='done',cls=done?'done':overdue?'late':o.status==='In transit'&&mine?'road':'plan';
  const planned=dkPlanned(o);const note=planned&&!done&&!waits?`${dkSvg('swap')} Then ${dkPlannedText(planned)}`:done?(relay?'Trailer left for another tractor':'Finished'):waits?`Takes ${esc(trailerAtStop(o,p.first+1).plate)} ${dkIn(dkPlace(waits.location_id))}`:t.endsAfter?`Unloads ${esc(dkDayName(dayOf(o.unloading_at)))}`:t.startsBefore?`${o.status==='Planned'?'Loads':'Loaded'} ${esc(dkDayName(dayOf(o.pickup_at)))}`:o.client_id?esc(companyName(o.client_id)):'';
  return `<div class="dk-trip ${cls}" data-trip="${o.id}" ${o.status==='Planned'?'draggable="true"':''}><button type="button" class="dk-trip-main" data-dk="trip" data-id="${o.id}"><strong>${dkCity(from)} <span>→</span> ${dkCity(to)}</strong><small>${note}</small></button>${mine&&selectedDay<=dkToday()?`<button type="button" class="dk-step" data-dk="step" data-id="${o.id}" data-seq="${next.seq}" title="Mark as ${dkStepWord(o,next).toLowerCase()}">${dkSvg('check')}${waits?'Took trailer':dkStepWord(o,next)}</button>`:''}</div>`;}
function dkRow(r){const t=r.truck,driver=dkDriver(t),trailer=dkTrailer(r.trailer),plan=dkPlanOf(t.id,selectedDay),load=dkLoadOn(r.trailer,t),due=plan&&selectedDay===dkToday();
  return `<div class="dk-row" data-dk-truck="${t.id}"><div class="dk-truck"><strong>${esc(t.plate)}</strong><small>${esc(driver?.name||'No driver')}</small></div>
    <button type="button" class="dk-hitch ${trailer?load?'loaded':'':'none'} ${plan?'planned':''}" data-dk="swap" data-truck="${t.id}" title="Swap the trailer of ${esc(t.plate)}">${dkSvg('swap')}<span><strong>${trailer?esc(trailer.plate):'No trailer'}</strong><small>${due?plan.trailer_id?`Takes ${esc(dkTrailer(plan.trailer_id)?.plate||'?')} ${esc(dkDayName(plan.day))}`:`Leaves it ${esc(dkDayName(plan.day))}`:plan?`From ${esc(dkDayName(plan.day))}`:!trailer?'Click to give it one':load?`To ${dkCity(load.to)}`:'Empty'}</small></span></button>
    <div class="dk-trips">${r.trips.map(x=>dkCard(x,r)).join('')}<button type="button" class="dk-add ${r.trips.length?'':'wide'}" data-dk="new-trip" data-truck="${t.id}" aria-label="New trip for ${esc(t.plate)}">${dkSvg('plus')}${r.trips.length?'':'Give it a trip'}</button></div></div>`;}
// The board's rows: on today's board a tractor also shows its trip still open from an earlier day, and only the first
// trip not finished has its button (one step at a time).
function dkRows(){const keep=filters.plate;filters.plate='';const rows=plannerRows();filters.plate=keep;const open=selectedDay===dkToday()?dkOpen():[],{on}=dkHitches(selectedDay>dkToday()?selectedDay:'');
  for(const r of rows){r.trailer=on.get(r.truck.id)||null;for(const {o,s} of [...open].reverse()){const p=partStopOf(o,s);if(p?.truck_id===r.truck.id&&!r.trips.some(t=>t.o.id===o.id))r.trips=[{o,p,state:'late'},...r.trips];}
    const first=r.trips.find(t=>t.state!=='done'&&!['Completed','Cancelled'].includes(t.o.status));for(const t of r.trips)t.turn=t===first;}
  return rows;}
const partStopOf=(o,s)=>orderParts(o).find(p=>s.seq>=p.first&&s.seq<=p.last&&(p.first===1||s.seq>p.first));
function dkMatches(r){const q=searchNorm(dkFind);if(!q)return true;const text=searchNorm([r.truck.plate,dkDriver(r.truck)?.name,dkTrailer(r.trailer)?.plate,...r.trips.flatMap(t=>[t.o.number,t.o.load_order,t.o.client_id?companyName(t.o.client_id):'',...dkEnds(t.o).flatMap(p=>[p?.city,p?.company])])].join(' '));return q.split(' ').every(w=>text.includes(w));}
const dkChips=[['all','All tractors',()=>true],['free','Without a trip',r=>!r.trips.length],['road','On the road',r=>r.trips.some(t=>t.o.status==='In transit')],['done','Finished',r=>r.trips.length&&r.trips.every(t=>t.state==='done')],['bare','Without a trailer',r=>!r.trailer]];

function dkWeek(){const start=weekStart(selectedDay);return `<div class="dk-week">${[0,1,2,3,4,5,6].map(i=>{const day=addDays(start,i),n=state.orders.filter(o=>o.status!=='Cancelled'&&dayOf(o.pickup_at)===day).length;
  return `<button type="button" data-dk="day" data-day="${day}" class="${day===selectedDay?'on':''} ${day===dkToday()?'today':''}"><span>${formatDay(day).split(' ')[0].replace(',','')}</span><strong>${Number(day.slice(8))}</strong><small>${n?n+(n===1?' trip':' trips'):'–'}</small></button>`;}).join('')}</div>`;}
function dkOpenHtml(){const list=dkOpen();if(!list.length||selectedDay>dkToday())return '';
  return `<section class="dk-open"><header>${dkSvg('alert')}<h2>${list.length===1?'1 trip is':list.length+' trips are'} not finished from earlier days</h2></header>${list.map(({o,s})=>{const [from,to]=dkEnds(o),v=liveVehicle(o),waiting=dkLoad(trailerAtStop(o,s.seq).id)?.waiting;
    return `<div class="dk-open-row"><button type="button" class="dk-plain" data-dk="trip" data-id="${o.id}"><strong>${esc(waiting?trailerAtStop(o,s.seq).plate:v.plate)}</strong><span>${dkCity(from)} → ${dkCity(to)}</span><small>${waiting?`Trailer waits ${dkIn(dkPlace(lastDoneStop(o).location_id))}`:s.kind==='Loading'?'Never marked as loaded':s.kind==='Tractor change'?'Trailer swap not done':'Never marked as unloaded'} · planned ${esc(dkDayName(dayOf(s.planned_at)))}</small></button>
    ${waiting?`<button type="button" class="dk-btn" data-dk="give" data-trailer="${trailerAtStop(o,s.seq).id}">Choose a tractor</button>`:`<button type="button" class="dk-btn" data-dk="today" data-id="${o.id}" data-seq="${s.seq}">${s.kind==='Loading'?'Move to today':'Still on the road'}</button>${dkPlanned(o)?`<button type="button" class="dk-btn go" data-dk="step" data-id="${o.id}" data-seq="${s.seq}">${dkStepWord(o,s)}</button>`:`<button type="button" class="dk-btn go" data-dk="finish" data-id="${o.id}">${dkSvg('check')}Finished</button>`}`}</div>`;}).join('')}</section>`;}

// Trailers not behind a tractor, by place: loaded ones first, then the base, then the rest.
function dkRail(){const base=homeBase(),q=searchNorm(dkTrailerFind),later=selectedDay>dkToday(),day=dkHitches(later?selectedDay:''),on=new Set(day.on.values());
  const free=(state.trailers||[]).filter(t=>t.active&&!t.archived_at&&!on.has(t.id)).map(t=>{const load=dkLoad(t.id),place=dkPlace(day.at.get(t.id));return {t,load:later&&!load?.waiting?null:load,place};}).filter(x=>!q||searchNorm(x.t.plate+' '+(x.place?.city||'')+' '+(x.place?.company||'')).includes(q));
  const chip=x=>`<div role="button" tabindex="0" class="dk-trailer ${x.load?'loaded':x.place?'':'lost'}" draggable="true" data-dk-trailer="${x.t.id}" data-dk="${x.place||x.load?'give':'locate'}" data-trailer="${x.t.id}"><strong>${esc(x.t.plate)}</strong><small>${x.load?`${dkLoadText(x.load)}${x.load.change?.truck_id?` · ${esc(dkTruck(x.load.change.truck_id)?.plate||'')} takes it`:''}`:x.place?`Empty${x.t.parked_at&&x.place.id===x.t.parked_location_id?' · since '+esc(formatDay(dayOf(x.t.parked_at))):''}`:'Say where it is'}</small></div>`;
  const group=(title,list,note='')=>list.length?`<div class="dk-group"><h3>${title}<span>${list.length}</span></h3>${note?`<p>${note}</p>`:''}<div class="dk-trailers">${list.map(chip).join('')}</div></div>`:'';
  const loaded=free.filter(x=>x.load),rest=free.filter(x=>!x.load),places=new Map();for(const x of rest)if(x.place&&x.place.id!==base?.id)(places.get(x.place.id)||places.set(x.place.id,[]).get(x.place.id)).push(x);
  return `<aside class="dk-rail"><header><h2>Trailers without a tractor</h2></header><label class="dk-search">${dkSvg('search')}<input id="dk-trailer-find" type="search" placeholder="Plate or place" value="${esc(dkTrailerFind)}" autocomplete="off" aria-label="Find a trailer"></label>
    ${group('Loaded, need a tractor',loaded)}${group(esc(base?.company.replace(/[()]/g,'')||'Base'),rest.filter(x=>x.place&&x.place.id===base?.id))}${[...places.values()].map(l=>group(`${dkCity(l[0].place)} <em>${esc(l[0].place.company)}</em>`,l)).join('')}${group('Place not known',rest.filter(x=>!x.place))}
    ${free.length?'<p class="dk-hint">Drag a trailer onto a tractor to hitch it.</p>':`<p class="dk-hint">${q?'No trailer matches.':'Every trailer is behind a tractor.'}</p>`}
    ${(state.swaps||[]).some(s=>!s.undone_at)?`<div class="dk-group"><h3>Last swaps</h3>${state.swaps.filter(s=>!s.undone_at).slice(0,4).map(s=>`<div class="dk-swap-log"><span><small>${esc(formatDate(s.at))}</small>${esc(s.text)}</span><button type="button" class="dk-link" data-dk="swap-undo" data-id="${s.id}">Undo</button></div>`).join('')}</div>`:''}</aside>`;}

// Next load: from the place where the driver unloads, our own routes that load closest to it, in two lists by the km of the
// route. Up to DK_LOCAL_KM is the work of the local tractors (almost no local trip is longer); the rest is long distance.
const DK_LOCAL_KM=200,DK_NEXT_SHOWN=5;
let dkNext={place:null,truck:null,local:DK_NEXT_SHOWN,long:DK_NEXT_SHOWN};
function dkNextRoutes(placeId){const at=dkPlace(placeId),town=p=>searchNorm(`${p?.city||''} ${String(p?.postal_code||'').slice(0,2)}`),lists={local:[],long:[],unknown:0};
  for(const r of ntRoutes()){const empty=r.from===at.id?0:ntAir(at.id,r.from)??(town(at)===town(dkPlace(r.from))?0:null),km=Number(r.km)||ntAir(r.from,r.to);if(empty==null||!km){lists.unknown++;continue;}
    const income=r.basis==='trip'?Number(r.rate):['loading_t','unloading_t'].includes(r.basis)?Number(r.rate)*MIN_BILLED_T:0;lists[km<=DK_LOCAL_KM?'local':'long'].push({r,empty,km:Math.round(km),income,perKm:income>0?income/(empty+km):null});}
  for(const k of ['local','long'])lists[k].sort((a,b)=>a.empty-b.empty||b.r.n-a.r.n||(b.perKm||0)-(a.perKm||0));return lists;}
function dkNextList(key,title,hint,list){const shown=list.slice(0,dkNext[key]);
  return `<div><h3>${title} <small>${hint}</small></h3><div class="dk-next-list">${shown.map(({r,empty,km,income,perKm})=>`<button type="button" class="dk-route" data-dk="next-pick" data-key="${r.key}"><span><strong>${dkCity(dkPlace(r.from))} <i>→</i> ${r.via.length?`<em>${r.via.map(v=>dkCity(dkPlace(v.location_id))).join(' → ')} →</em> `:''}${dkCity(dkPlace(r.to))}</strong><small>${esc(companyName(r.client))}${r.n?` · done ${r.n}× lately`:''}</small><small>Loads at ${esc(dkPlace(r.from).company)}</small></span><span class="dk-next-km"><strong>${empty?`${empty} km empty`:'Loads right there'}</strong><small>${km} km loaded</small><small class="${Number(r.rate)>0?'':'late'}">${ntPrice(r.basis,r.rate)}${!perKm?'':key==='long'?` · ${euro(perKm)} / km`:r.basis==='trip'?'':` · about ${euro(income)}`}</small></span></button>`).join('')||'<p class="dk-empty">No saved route of this kind.</p>'}</div>
    ${list.length>shown.length?`<button type="button" class="dk-link" data-dk="next-more" data-id="${key}">Show more</button>`:''}</div>`;}
function dkNextHtml(){const at=dkNext.place&&dkPlace(dkNext.place),t=at&&dkNext.truck?dkTruck(dkNext.truck):null,lists=at?dkNextRoutes(at.id):null,lost=at&&(at.lat==null||at.lon==null);
  return `<section class="dk-next" id="dk-next"><div class="dk-next-ask"><h2>Next load</h2>${locationPicker('Where does the driver unload?','dk_next_place',at?.id||'',{placeholder:'Company or town',noResults:'No saved place matches.'})}${t?`<p>For <b>${esc(t.plate)}</b>${dkDriver(t)?' · '+esc(dkDriver(t).name):''}</p>`:''}${at?'<button type="button" class="dk-btn" data-dk="next-clear">Close</button>':''}</div>
    ${lists?`${lost?`<p class="dk-hint">${esc(at.company)} has no position on the map, so only routes loading in the same town are shown. <button type="button" class="dk-link" data-action="edit-location" data-id="${at.id}">Add its position</button></p>`:''}<div class="dk-next-cols">${dkNextList('local','Local',`up to ${DK_LOCAL_KM} km`,lists.local)}${dkNextList('long','International and long distance',`over ${DK_LOCAL_KM} km`,lists.long)}</div><p class="dk-hint">Closest loading first. Empty km are an estimate; amounts are for ${MIN_BILLED_T} t, and € / km counts the empty km too.${lists.unknown&&!lost?` ${lists.unknown} routes are left out: their places have no position on the map.`:''}</p>`:''}</section>`;}
function dkNextFor(place,truck=null){dkNext={place:Number(place)||null,truck,local:DK_NEXT_SHOWN,long:DK_NEXT_SHOWN};render();}

function dispatchView(){const all=dkRows(),test=dkChips.find(c=>c[0]===dkChip)[2],rows=all.filter(r=>test(r)&&dkMatches(r));
  return `<div class="dk"><header class="dk-head"><div class="dk-date"><button type="button" class="dk-round" data-dk="shift" data-n="-1" aria-label="Previous day">${dkSvg('left')}</button><h1><button type="button" class="dk-pick-day" data-dk="pick-day" title="Choose a date">${formatDay(selectedDay,true)}${dkSvg('calendar')}</button><input id="dk-day" type="date" value="${selectedDay}" tabindex="-1" aria-label="Choose a date"></h1><button type="button" class="dk-round" data-dk="shift" data-n="1" aria-label="Next day">${dkSvg('right')}</button>${selectedDay===dkToday()?'':'<button type="button" class="dk-btn" data-dk="day" data-day="'+dkToday()+'">Back to today</button>'}</div>
    ${dkWeek()}</header>
  ${dkNextHtml()}
  ${dkOpenHtml()}
  <div class="dk-main"><section class="dk-board"><div class="dk-tools"><div class="dk-chips">${dkChips.map(([k,label,f])=>`<button type="button" class="${k===dkChip?'on':''}" data-dk="chip" data-id="${k}">${label}<b>${all.filter(f).length}</b></button>`).join('')}</div><label class="dk-search">${dkSvg('search')}<input id="dk-find" type="search" placeholder="Tractor, driver, town, OC" value="${esc(dkFind)}" autocomplete="off" aria-label="Find on the board"></label></div>
  <div class="dk-rows">${rows.map(dkRow).join('')||`<p class="dk-empty">${dkFind?'Nothing on this day matches your search.':'No tractor here.'}</p>`}</div></section>${dkRail()}</div></div>`;}

// ---------------------------------------------------------------- Steps of a trip
// A step planned for an earlier day, or marked on the board of an earlier day, may have been done then: the day is asked.
function dkAskDay(o,s,card){const today=dkToday(),done=lastDoneStop(o),min=done?dayOf(done.done_at):'',word=dkStepWord(o,s).toLowerCase(),[from,to]=dkEnds(o);
  const days=[...new Set([dayOf(s.planned_at),selectedDay,addDays(today,-1),today])].filter(d=>d<=today&&d>=min).sort().slice(-4),name=d=>{const n=dkDayName(d);return n[0].toUpperCase()+n.slice(1);};
  showModal(`When was it ${word}?`,`<div class="dk dk-form"><p class="dk-now"><b>${dkCity(from)} → ${dkCity(to)}</b> · ${esc(liveVehicle(o).plate)} · planned ${esc(dkDayName(dayOf(s.planned_at)))}</p><div class="dk-places">${days.map(d=>`<button type="button" data-dk="step-day" data-id="${o.id}" data-seq="${s.seq}" data-day="${d}" data-card="${card||''}">${esc(name(d))}${name(d)===formatDay(d)?'':`<small>${esc(formatDay(d))}</small>`}</button>`).join('')}</div>
    <div class="dk-with"><div class="field"><label for="dk-step-day">Another day</label><input id="dk-step-day" type="date" min="${min}" max="${today}"></div><button type="button" class="dk-btn go" data-dk="step-day" data-id="${o.id}" data-seq="${s.seq}" data-card="${card||''}">Save</button></div></div>`,`TRIP ${o.number}`);}
async function dkStep(id,seq,day='',card=''){const o=state.orders.find(x=>x.id===Number(id)),s=orderStops(o).find(x=>x.seq===Number(seq));
  if(s.kind==='Tractor change'&&s.status!=='Done'){const truck=liveVehicle(o)&&livePart(o).truck_id;dkOpenSwap(truck,s.next_trailer_id,'now');dkSwap.place=s.location_id;dkSwapPlace();dkDrawSwap();return;}
  const today=dkToday();if(!day&&(dayOf(s.planned_at)<today||selectedDay<today)){dkAskDay(o,s,card);return;}
  const result=await api('/api/stop-status',{order_id:o.id,seq:s.seq,done:true,...(day&&day!==today?{done_at:day}:{}),check_trailer:1});if(result.ask){askTrailer(o,s.seq,result.ask,day&&day!==today?day:'');return;}
  if(day&&!card)$('#modal').close();await refresh();const [from,to]=dkEnds(o);dkSnack(`${from?.city} → ${to?.city}: ${dkStepWord(o,s).toLowerCase()}${day?' '+dkDayName(day):''}.${dkWarn(result.warning)}`,{undo:()=>api('/api/stop-status',{order_id:o.id,seq:s.seq,done:false})});return true;}
async function dkFinish(id){const o=state.orders.find(x=>x.id===Number(id)),before=orderStops(o).filter(s=>s.status!=='Done').map(s=>s.seq);const result=await api('/api/order-complete',{order_id:o.id});await refresh();
  const [from,to]=dkEnds(o);dkSnack(`${from?.city} → ${to?.city} is finished.`,{undo:async()=>{for(const seq of before.reverse())await api('/api/stop-status',{order_id:o.id,seq,done:false});}});return result;}

// One trip, with only what is used every day; the full page of the trip is one link away.
function dkTripCard(id){const o=state.orders.find(x=>x.id===Number(id));if(!o)return;const stops=orderStops(o),next=nextStop(o),last=lastDoneStop(o),[from,to]=dkEnds(o),v=liveVehicle(o),amount=orderAmount(o),load=next?trailerAtStop(o,next.seq):null;
  const step=s=>{const p=dkPlace(s.location_id),done=s.status==='Done',is=next?.seq===s.seq;return `<li class="${done?'done':is?'next':''}"><span class="dk-dot">${done?dkSvg('check'):''}</span><div><strong>${s.kind==='Tractor change'?(done?'Trailer left':'Leaves the loaded trailer'):s.kind==='Trailer swap'?'Trailer swap':s.kind} · ${dkCity(p)}</strong><small>${esc(p?.company||'')}</small><small>${done?`Done ${esc(formatDate(s.done_at))}`:`Planned ${esc(stopDate(s))}`}${s.kind!=='Tractor change'?'':done?` · ${esc(relayText(o,s))}`:s.next_trailer_id?` · takes ${esc(dkTrailer(s.next_trailer_id)?.plate||'?')}`:' · next trailer not chosen'}</small></div>
    ${is&&dayOf(o.pickup_at)<=dkToday()?`<button type="button" class="dk-btn go" data-dk="step" data-id="${o.id}" data-seq="${s.seq}" data-card="1">${dkSvg('check')}${dkStepWord(o,s)}</button>`:done&&last?.seq===s.seq&&!o.invoice_id&&s.kind!=='Tractor change'?`<button type="button" class="dk-link" data-dk="unstep" data-id="${o.id}" data-seq="${s.seq}">Undo</button>`:''}</li>`;};
  showModal(`${from?.city||'?'} → ${to?.city||'?'}`,`<div class="dk dk-card"><dl><div><dt>Client</dt><dd>${o.client_id?esc(companyName(o.client_id)):'Not set'}</dd></div><div><dt>Price</dt><dd>${o.rate?esc(rateText(o.rate_basis,o.rate)):''}${amount?`<small>${o.rate_basis==='trip'?'':'about '+euro(amount)}</small>`:'Not set'}</dd></div><div><dt>Tractor</dt><dd>${esc(v.plate)}<small>${esc(v.driver_name)}</small></dd></div><div><dt>Trailer</dt><dd>${esc(load?.plate||o.trailer||'None')}</dd></div></dl>
    <ol class="dk-steps">${stops.map(step).join('')}</ol>${o.notes?`<p class="dk-note">${esc(o.notes)}</p>`:''}
    <div class="dk-actions">${next&&next.kind!=='Tractor change'&&!hasRelay(o)||dkPlanned(o)?`<button type="button" class="dk-btn" data-dk="plan-swap" data-id="${o.id}">${dkSvg('swap')}${dkPlanned(o)?'Change planned swap':'Plan a trailer swap'}</button>`:''}<button type="button" class="dk-btn" data-action="open-whatsapp" data-id="${o.id}" data-part="${livePart(o).truck_id?livePart(o).first:1}">Send to driver</button>${o.status==='Planned'?`<button type="button" class="dk-btn" data-dk="move" data-id="${o.id}">Change tractor or day</button>`:''}<button type="button" class="dk-btn" data-dk="again" data-id="${o.id}">Same trip again</button><button type="button" class="dk-btn" data-dk="next-from" data-id="${o.id}">Next load from there</button><span></span>${o.status==='Planned'?`<button type="button" class="dk-link bad" data-dk="cancel" data-id="${o.id}">Cancel trip</button>`:''}<button type="button" class="dk-link" data-action="order-detail" data-id="${o.id}">All details</button></div></div>`,`TRIP ${o.number}`);}

// A trip not loaded yet, on another tractor or another day. Trips with extra stops go through the full form.
async function dkMove(o,truckId,day){const t=dkTruck(truckId),stops=orderStops(o);const planned=dkPlanned(o);if(stops.length>(planned?3:2)||o.plan?.end_state){document.dispatchEvent(new Event('dk-none'));const b=document.createElement('button');b.dataset.action='edit-order';b.dataset.id=o.id;document.body.append(b);b.click();b.remove();return;}
  if(!t.driver_id)throw new Error(`${t.plate} has no driver. Set it under Tractors first.`);
  // A planned swap is taken off, the trip moved with its direct km, and the swap planned again on it.
  if(planned){const again=()=>api('/api/plan-swap',{order_id:o.id,location_id:planned.location_id,trailer_id:planned.next_trailer_id});await api('/api/plan-swap',{order_id:o.id,remove:1});await loadState();try{await dkMove(state.orders.find(x=>x.id===o.id),truckId,day);}finally{await again();await refresh();}return;}
  const same=t.id===o.truck_id&&(dkTrailerOn(t,day)?.id||null)===(dkTrailerOn(t,dayOf(o.pickup_at))?.id||null),data={id:o.id,version:o.version,truck_id:t.id,driver_id:t.id===o.truck_id?o.driver_id:t.driver_id,trailer_id:same?o.trailer_id||'':dkTrailerOn(t,day)?.id||'',loading_id:o.loading_id,unloading_id:o.unloading_id,client_id:o.client_id||'',tariff_id:o.tariff_id||'',rate_basis:o.rate_basis||'',rate:o.rate??'',price_eur:o.price_eur??'',
    reference:o.reference||'',unload_reference:o.unload_reference||'',notes:o.notes||'',material_id:stops[0].material_id||'',loading_weight_kg:stops[0].weight_kg??'',unloading_weight_kg:stops[stops.length-1].weight_kg??'',loading_hours:o.loading_hours,unloading_hours:o.unloading_hours,distance_km:o.distance_km,driving_hours:o.driving_hours,pickup_at:day,timing:'manual',route_mode:'manual',trailer_pickup:o.trailer_pickup?1:''};
  const result=await api('/api/orders',data);await refresh();dkSnack(`Trip moved to ${t.plate}, ${dkDayName(day)}.${dkWarn(result.warning)}`);}
function dkMoveCard(id){const o=state.orders.find(x=>x.id===Number(id)),[from,to]=dkEnds(o);showModal(`${from?.city} → ${to?.city}`,`<form id="dk-move" class="dk dk-form" data-id="${o.id}">${dkTruckPicker('Tractor','dk_truck',o.truck_id)}<div class="field"><label for="dk-move-day">Loading day</label><input id="dk-move-day" name="day" type="date" required value="${dayOf(o.pickup_at)}"></div><div class="dk-foot"><button type="button" class="dk-btn" data-dk="trip" data-id="${o.id}">Back</button><button class="dk-btn go">Move trip</button></div></form>`,'CHANGE TRACTOR OR DAY');}
function dkTruckPicker(label,name,value){return searchSelectField(label,name,state.trucks.filter(t=>t.active&&!t.archived_at).map(t=>({id:t.id,label:t.plate,hint:[dkDriver(t)?.name||'no driver',t.trailer||'no trailer'].join(' · ')})),value,{required:true,empty:'Choose a tractor',placeholder:'Plate or driver'});}

// ---------------------------------------------------------------- Swap
// Fields shared by the trip card and the new trip: where the loaded trailer stays and which one the tractor takes.
function dkPlanFields(prefix,place,trailer,own){const list=(state.trailers||[]).filter(t=>t.active&&!t.archived_at&&t.id!==own).map(t=>{const on=state.trucks.find(k=>k.trailer_id===t.id&&!k.archived_at),p=dkPlace(t.parked_location_id),home=p&&p.id===homeBase()?.id;return {t,rank:on?2:home?0:1,hint:`${on?'on '+on.plate:p?(home?'at the base':'in '+p.city):'place not known'} · ${dkLoad(t.id)?'loaded for '+dkLoad(t.id).to?.city:'empty'}`};}).sort((a,b)=>a.rank-b.rank||a.t.plate.localeCompare(b.t.plate)).map(x=>({id:x.t.id,label:x.t.plate,hint:x.hint}));
  return `${locationPicker('Leaves the loaded trailer in',prefix+'_place',place||homeBase()?.id,{required:true})}${searchSelectField('Then takes',prefix+'_trailer',list,trailer||'',{empty:'Choose when it arrives',placeholder:'Plate, or leave empty and choose when it arrives',noResults:'No trailer matches.'})}`;}
function dkPlanCard(id){const o=state.orders.find(x=>x.id===Number(id)),p=dkPlanned(o),[from,to]=dkEnds(o);
  showModal(`${from?.city} → ${to?.city}`,`<form id="dk-plan" class="dk dk-form" data-id="${o.id}"><p class="dk-now">After loading, <b>${esc(liveVehicle(o).plate)}</b> leaves the trailer loaded and goes on with another one. The load then waits for a tractor to take it to ${dkCity(to)}.</p>${dkPlanFields('dk_plan',p?.location_id,p?.next_trailer_id,o.trailer_id)}<div class="dk-foot"><button type="button" class="dk-btn" data-dk="trip" data-id="${o.id}">Back</button>${p?`<button type="button" class="dk-link bad" data-dk="plan-remove" data-id="${o.id}">Remove swap</button>`:''}<button class="dk-btn go">Plan swap</button></div></form>`,'TRAILER SWAP AFTER LOADING');}
let dkSwap=null;
// `when`: now, or the later day it is planned for (the day open on the board).
function dkOpenSwap(truckId,trailerId=null,when=selectedDay>dkToday()?selectedDay:'now'){
  dkSwap={truck:dkTruck(truckId)?.id||null,mode:'swap',trailer:trailerId?Number(trailerId):null,place:null,find:'',when};dkSwapFill();dkSwapPlace();dkDrawSwap();}
// The swap already planned for that day (or due today) fills the window in.
const dkSwapPlan=()=>dkSwap.truck?dkPlanOf(dkSwap.truck,dkSwap.when==='now'?dkToday():dkSwap.when):null;
// Trailers as they are just before this swap.
const dkSwapDay=()=>dkSwap.when==='now'?dkHitches():dkHitches(dkSwap.when,dkSwapPlan()?.id);
const dkSwapOther=(day,tr)=>tr&&state.trucks.find(k=>k.id!==dkSwap.truck&&day.on.get(k.id)===tr.id);
function dkSwapFill(){const s=dkSwap,plan=dkSwapPlan(),old=dkSwapDay().on.get(s.truck);if(plan&&(!s.trailer||s.trailer===plan.trailer_id)){s.trailer=plan.trailer_id;s.place=plan.location_id;}
  if(s.trailer&&s.trailer===old)s.trailer=null;s.mode=!old?'take':plan&&!plan.trailer_id&&!s.trailer?'leave':'swap';}
// Where it happens: where the chosen trailer is parked, else where the tractor is, else the base.
function dkSwapPlace(){const s=dkSwap,t=dkTruck(s.truck),tr=dkTrailer(s.trailer);s.place=(s.mode!=='leave'&&tr&&dkSwapDay().at.get(tr.id))||s.place||homeBase()?.id||null;return t;}
function dkTruckPlace(t){if(!t)return null;const parts=state.orders.filter(o=>o.status!=='Cancelled'&&o.status!=='Planned').flatMap(o=>orderStops(o).filter(s=>s.status==='Done'&&stopPart(o,s)?.truck_id===t.id));return parts.sort((a,b)=>String(b.done_at).localeCompare(String(a.done_at)))[0]?.location_id||null;}
function dkSwapResult(){const s=dkSwap,t=dkTruck(s.truck);if(!t)return [];const day=dkSwapDay(),later=s.when!=='now',loadOf=id=>{const l=dkLoad(id);return later&&!l?.waiting?null:l;},old=s.mode!=='take'?dkTrailer(day.on.get(t.id)):null,tr=s.mode!=='leave'?dkTrailer(s.trailer):null,other=dkSwapOther(day,tr),place=dkPlace(s.place),out=[];
  if(tr){const load=loadOf(tr.id);out.push([t.plate,`goes on with <b>${esc(tr.plate)}</b>${load?`, to ${dkCity(load.to)}`:', empty'}`]);}else if(s.mode==='leave')out.push([t.plate,'has no trailer']);
  if(old){const load=loadOf(old.id);if(other)out.push([other.plate,`goes on with <b>${esc(old.plate)}</b>${load?`, to ${dkCity(load.to)}`:', empty'}`]);else out.push([old.plate,`stays ${dkIn(place)}${load?`, loaded for ${dkCity(load.to)}, and needs a tractor`:', empty'}`]);}
  else if(other)out.push([other.plate,'has no trailer']);
  const plans=state.orders.filter(o=>o.status==='Planned'&&o.truck_id===t.id&&dkMine(o)&&(!later||dayOf(o.pickup_at)>=s.when)).length;if(plans&&tr)out.push([plans===1?'1 planned trip':plans+' planned trips',`of ${esc(t.plate)} ${later?`from ${esc(dkDayName(s.when))} `:''}change${plans===1?'s':''} to <b>${esc(tr.plate)}</b>`]);if(later)out.push(['Before that day','nothing changes']);return out;}
function dkSwapList(){const s=dkSwap,t=dkTruck(s.truck),q=searchNorm(s.find),day=dkSwapDay(),own=day.on.get(t?.id);const all=(state.trailers||[]).filter(x=>x.active&&!x.archived_at&&x.id!==own).map(x=>{const on=dkSwapOther(day,x),now=dkLoad(x.id),load=s.when!=='now'&&!now?.waiting?null:now,place=dkPlace(day.at.get(x.id));
    return {x,on,load,place,rank:on?3:load?0:place?(place.id===homeBase()?.id?1:2):4,text:on?`on ${on.plate}${dkDriver(on)?' · '+dkDriver(on).name:''}`:place?(place.id===homeBase()?.id?'at the base':`in ${place.city}`):'place not known'};}).filter(e=>!q||q.split(' ').every(w=>searchNorm(e.x.plate+' '+e.text+' '+(e.place?.company||'')).includes(w))).sort((a,b)=>(b.x.id===s.trailer)-(a.x.id===s.trailer)||a.rank-b.rank||a.x.plate.localeCompare(b.x.plate));
  return all.map(e=>`<button type="button" role="radio" aria-checked="${e.x.id===s.trailer}" class="dk-pick ${e.x.id===s.trailer?'on':''}" data-dk="swap-trailer" data-id="${e.x.id}"><strong>${esc(e.x.plate)}</strong><span>${esc(e.text)}</span><small class="${e.load?'loaded':''}">${dkLoadText(e.load)}</small></button>`).join('')||'<p class="dk-empty">No trailer matches.</p>';}
function dkDrawSwap(){const s=dkSwap,t=dkTruck(s.truck),day=dkSwapDay(),later=s.when!=='now',plan=dkSwapPlan(),old=dkTrailer(day.on.get(t?.id)),load=later?null:dkLoad(old?.id),base=homeBase(),tr=dkTrailer(s.trailer),here=dkTruckPlace(t);
  const other=dkSwapOther(day,tr),needPlace=t&&(s.mode!=='take'||other)&&!(s.mode==='swap'&&tr&&day.at.get(tr.id)),tomorrow=addDays(dkToday(),1),next=new Date(tomorrow+'T12:00Z').getUTCDay()===0?addDays(tomorrow,1):tomorrow;
  const modes=old?[['swap','Leaves it and takes another'],['leave','Only leaves it']]:[['take','Takes a trailer']];
  const places=[...new Set([base?.id,here,s.place].filter(Boolean))];
  const scroll=$('.dk-picks')?.scrollTop||0;
  showModal(t?`${t.plate} · ${dkDriver(t)?.name||'no driver'}`:`Who takes ${tr?.plate||'the trailer'}?`,`<div class="dk dk-swap">${t?`<p class="dk-now">${old?`Has <b>${esc(old.plate)}</b> ${later?esc(dkDayName(s.when)):`now. ${dkLoadText(load)}`}.`:`Has no trailer ${later?esc(dkDayName(s.when)):'now'}.`} <button type="button" class="dk-link" data-dk="swap-truck">Another tractor</button></p>`:`<p class="dk-now"><b>${esc(tr?.plate||'')}</b> is ${dkIn(dkPlace(tr?.parked_location_id))}. ${dkLoadText(dkLoad(tr?.id))}.</p><div class="dk-form">${dkTruckPicker('Tractor','dk_swap_truck','')}</div>`}
    ${t?`<h3>When?</h3><div class="dk-places"><button type="button" class="${later?'':'on'}" data-dk="swap-when" data-id="now">Now</button><button type="button" class="${later?'on':''}" data-dk="swap-when" data-id="${later?s.when:selectedDay>dkToday()?selectedDay:next}">${later?`From ${esc(dkDayName(s.when))}`:selectedDay>dkToday()?`From ${esc(dkDayName(selectedDay))}`:`From ${esc(dkDayName(next))}`}</button>${later?`<input id="dk-swap-day" type="date" min="${tomorrow}" value="${s.when}" aria-label="Day of the swap">`:''}</div>${plan?`<p class="dk-now">Planned for ${esc(dkDayName(plan.day))}, not made yet. <button type="button" class="dk-link bad" data-dk="swap-unplan" data-id="${plan.id}">Remove planned swap</button></p>`:''}`:''}
    ${t&&modes.length>1?`<div class="dk-modes" role="radiogroup" aria-label="What happens">${modes.map(([k,l])=>`<button type="button" role="radio" aria-checked="${s.mode===k}" class="${s.mode===k?'on':''}" data-dk="swap-mode" data-id="${k}">${l}</button>`).join('')}</div>`:''}
    ${t&&s.mode!=='leave'?`<h3>Which trailer does it take?</h3><label class="dk-search">${dkSvg('search')}<input id="dk-swap-find" type="search" placeholder="Plate, tractor or place" autocomplete="off" value="${esc(s.find)}" aria-label="Find a trailer"></label><div class="dk-picks" role="radiogroup" aria-label="Trailer">${dkSwapList()}</div>`:''}
    ${needPlace?`<h3>Where?</h3><div class="dk-places">${places.map(id=>`<button type="button" class="${id===s.place?'on':''}" data-dk="swap-place" data-id="${id}">${id===base?.id?'Our base':dkCity(dkPlace(id))}<small>${id===base?.id?dkCity(base):esc(dkPlace(id)?.company||'')}</small></button>`).join('')}</div><div class="dk-form">${locationPicker('Or another place','dk_swap_place','')}</div>`:''}
    <div id="dk-swap-result">${dkSwapResultHtml()}</div></div>`,'SWAP TRAILER');const picks=$('.dk-picks');if(picks)picks.scrollTop=scroll;}
function dkSwapWhen(when){dkSwap.when=when;dkSwapFill();dkSwapPlace();dkDrawSwap();}
function dkSwapReady(){const s=dkSwap;return !!s.truck&&(s.mode==='leave'||!!s.trailer);}
function dkSwapResultHtml(){const s=dkSwap,ready=dkSwapReady(),later=s.when!=='now';return `${ready?`<div class="dk-result"><h3>${later?'From '+esc(formatDay(s.when)):'After you save'}</h3>${dkSwapResult().map(([a,b])=>`<p><strong>${esc(a)}</strong> ${b}</p>`).join('')}</div>`:''}<div class="dk-foot"><button type="button" class="dk-btn" data-action="close">Close</button><button type="button" class="dk-btn go" data-dk="swap-save">${later?'Plan swap':'Save swap'}</button></div>`;}
async function dkSaveSwap(){const s=dkSwap;if(!s.truck)throw new Error('Choose the tractor.');if(s.mode!=='leave'&&!s.trailer)throw new Error('Choose the trailer it takes.');
  if(s.when!=='now'){const r=await api('/api/plan-hitch',{truck_id:s.truck,mode:s.mode,trailer_id:s.mode==='leave'?null:s.trailer,location_id:s.place,day:s.when});$('#modal').close();await refresh();dkSnack(r.message,r.replaced?{}:{undo:()=>api('/api/plan-hitch',{remove:r.id})});if(s.back){nt=s.back;ntDraw();}return;}
  const r=await api('/api/swap',{truck_id:s.truck,mode:s.mode,trailer_id:s.mode==='leave'?null:s.trailer,location_id:(s.mode!=='leave'&&dkTrailer(s.trailer)?.parked_location_id)||s.place});
  $('#modal').close();await refresh();dkSnack(r.message,{undo:()=>api('/api/swap-undo',{id:r.id})});if(s.back){nt=s.back;ntDraw();}}
function dkLocate(id){const t=dkTrailer(id),base=homeBase();showModal(`Where is ${t.plate}?`,`<form id="dk-locate" class="dk dk-form" data-id="${t.id}">${locationPicker('It is parked in','dk_place',base?.id,{required:true})}<div class="dk-foot"><button type="button" class="dk-btn" data-dk="give" data-trailer="${t.id}">It is behind a tractor</button><button class="dk-btn go">Save place</button></div></form>`,'TRAILER WITHOUT A PLACE');}

// ---------------------------------------------------------------- Clicks, typing, dragging
const dkActions={
  shift:b=>{selectedDay=addDays(selectedDay,Number(b.dataset.n));render();},
  'pick-day':()=>{const i=$('#dk-day');try{i.showPicker();}catch{i.focus();}},
  day:b=>{selectedDay=b.dataset.day;render();},chip:b=>{dkChip=b.dataset.id;render();},trip:b=>dkTripCard(b.dataset.id),
  step:async b=>{const ok=await dkStep(b.dataset.id,b.dataset.seq,'',b.dataset.card);if(ok&&b.dataset.card)dkTripCard(b.dataset.id);},
  'step-day':async b=>{const i=$('#dk-step-day'),day=b.dataset.day||i.value;if(!day)throw new Error('Choose the day.');if(!b.dataset.day&&!i.checkValidity())throw new Error(day>dkToday()?'The day cannot be in the future.':'That is before the previous step of this trip.');
    if(await dkStep(b.dataset.id,b.dataset.seq,day,b.dataset.card)&&b.dataset.card)dkTripCard(b.dataset.id);},
  unstep:async b=>{await api('/api/stop-status',{order_id:Number(b.dataset.id),seq:Number(b.dataset.seq),done:false});await refresh();dkTripCard(b.dataset.id);},
  finish:b=>dkFinish(b.dataset.id),today:async b=>{const r=await api('/api/stop-eta',{order_id:Number(b.dataset.id),seq:Number(b.dataset.seq),planned_at:dkToday()});await refresh();dkSnack('Moved to today.'+dkWarn(r.warning));},
  'plan-swap':b=>dkPlanCard(b.dataset.id),'plan-remove':async b=>{const r=await api('/api/plan-swap',{order_id:Number(b.dataset.id),remove:1});await refresh();dkTripCard(b.dataset.id);dkSnack(r.message);},
  move:b=>dkMoveCard(b.dataset.id),cancel:async b=>{const o=state.orders.find(x=>x.id===Number(b.dataset.id));if(!confirm(`Cancel trip ${o.number}?`))return;await api('/api/order-status',{id:o.id,status:'Cancelled'});$('#modal').close();await refresh();dkSnack(`Trip ${o.number} cancelled.`);},
  again:b=>{const o=state.orders.find(x=>x.id===Number(b.dataset.id));ntOpen({truck:liveVehicle(o)&&livePart(o).truck_id,from:o});},
  'next-from':b=>{const o=state.orders.find(x=>x.id===Number(b.dataset.id)),stops=orderStops(o),parts=orderParts(o);$('#modal').close();view='dispatch';dkNextFor(stops[stops.length-1].location_id,parts[parts.length-1].truck_id||null);$('#dk-next').scrollIntoView({block:'start'});},
  'next-clear':()=>dkNextFor(null),'next-more':b=>{dkNext[b.dataset.id]+=10;render();},'next-pick':b=>ntOpen({truck:dkNext.truck,route:ntRoutes().find(r=>r.key===b.dataset.key)}),
  'new-trip':b=>ntOpen({truck:Number(b.dataset.truck)||null}),
  swap:b=>dkOpenSwap(b.dataset.truck),give:b=>dkOpenSwap(null,b.dataset.trailer),locate:b=>dkLocate(b.dataset.trailer),
  'swap-truck':()=>{dkSwap.truck=null;if(!dkSwap.trailer){$('#modal').close();return;}dkDrawSwap();},'swap-mode':b=>{dkSwap.mode=b.dataset.id;dkSwapPlace();dkDrawSwap();},
  'swap-trailer':b=>{dkSwap.trailer=Number(b.dataset.id);dkSwapPlace();dkDrawSwap();},'swap-place':b=>{dkSwap.place=Number(b.dataset.id);dkDrawSwap();},'swap-when':b=>dkSwapWhen(b.dataset.id),'swap-unplan':async b=>{const r=await api('/api/plan-hitch',{remove:Number(b.dataset.id)});$('#modal').close();await refresh();dkSnack(r.message);},
  'swap-save':()=>dkSaveSwap(),'swap-undo':async b=>{const r=await api('/api/swap-undo',{id:Number(b.dataset.id)});await refresh();dkSnack(r.message);}};
document.addEventListener('click',async event=>{const b=event.target.closest?.('[data-dk]');if(!b||!dkActions[b.dataset.dk])return;const busy=b.matches('.go,.dk-step');if(b.dataset.busy)return;if(busy)b.dataset.busy='1';
  try{await dkActions[b.dataset.dk](b);}catch(error){dkSnack(error.message,{error:true});}finally{delete b.dataset.busy;}});
document.addEventListener('submit',async event=>{const f=event.target,id=f.getAttribute('id');if(!['dk-move','dk-locate','dk-plan'].includes(id))return;event.preventDefault();event.stopImmediatePropagation();if(!validateSearchSelections(f))return;
  try{if(id==='dk-plan'){const r=await api('/api/plan-swap',{order_id:Number(f.dataset.id),location_id:f.elements.dk_plan_place.value,trailer_id:f.elements.dk_plan_trailer.value||null});await refresh();dkTripCard(f.dataset.id);dkSnack(r.message);}
    else if(id==='dk-move'){const o=state.orders.find(x=>x.id===Number(f.dataset.id));await dkMove(o,f.elements.dk_truck.value,f.elements.day.value);if(f.isConnected)$('#modal').close();}
    else{const r=await api('/api/trailer-place',{trailer_id:Number(f.dataset.id),location_id:f.elements.dk_place.value});$('#modal').close();await refresh();dkSnack(r.message);}}catch(error){dkSnack(error.message,{error:true});}},true);
document.addEventListener('change',event=>{const i=event.target;if(i.id==='dk-day'){if(i.value>='2020'&&i.value!==selectedDay){selectedDay=i.value;setTimeout(render);}return;}if(i.name==='dk_next_place'){if((Number(i.value)||null)!==dkNext.place)setTimeout(()=>dkNextFor(i.value));return;}if(i.name==='dk_swap_truck'&&i.value){const t=dkTruck(i.value);dkSwap.truck=t.id;dkSwapFill();dkSwapPlace();setTimeout(dkDrawSwap);}
  else if(i.name==='dk_swap_place'&&i.value){dkSwap.place=Number(i.value);setTimeout(dkDrawSwap);}else if(i.id==='dk-swap-day'&&i.value>dkToday())dkSwapWhen(i.value);});
document.addEventListener('input',event=>{const i=event.target;if(i.id==='dk-swap-find'){dkSwap.find=i.value;$('.dk-picks').innerHTML=dkSwapList();return;}
  if(!['dk-find','dk-trailer-find'].includes(i.id))return;if(i.id==='dk-find')dkFind=i.value;else dkTrailerFind=i.value;clearTimeout(filterTimer);filterTimer=setTimeout(()=>{render();const el=$('#'+i.id);el?.focus();el?.setSelectionRange(el.value.length,el.value.length);},150);});
document.addEventListener('keydown',event=>{if(['Enter',' '].includes(event.key)&&event.target.matches?.('.dk-trailer')){event.preventDefault();event.target.click();}});
// Drag: a trailer onto a tractor opens the swap filled in; a trip not loaded yet onto another tractor or another day moves it.
document.addEventListener('dragstart',event=>{const tr=event.target.closest?.('[data-dk-trailer]'),trip=event.target.closest?.('[data-trip]');if(!tr&&!trip)return;dkDrag=tr?{trailer:Number(tr.dataset.dkTrailer)}:{trip:Number(trip.dataset.trip)};event.dataTransfer.setData('text/plain','x');event.dataTransfer.effectAllowed='move';document.body.classList.add(tr?'dk-drag-trailer':'dk-drag-trip');});
const dkTarget=event=>event.target.closest?.(dkDrag?.trip?'[data-dk-truck],.dk-week [data-day]':'[data-dk-truck]');
document.addEventListener('dragover',event=>{if(!dkDrag)return;const el=dkTarget(event);for(const x of document.querySelectorAll('.dk-over'))if(x!==el)x.classList.remove('dk-over');if(el){event.preventDefault();el.classList.add('dk-over');}});
document.addEventListener('dragend',()=>{dkDrag=null;document.body.classList.remove('dk-drag-trailer','dk-drag-trip');for(const x of document.querySelectorAll('.dk-over'))x.classList.remove('dk-over');});
document.addEventListener('drop',async event=>{if(!dkDrag)return;const el=dkTarget(event),drag=dkDrag;if(!el)return;event.preventDefault();dkDrag=null;document.body.classList.remove('dk-drag-trailer','dk-drag-trip');el.classList.remove('dk-over');try{if(drag.trailer)dkOpenSwap(el.dataset.dkTruck,drag.trailer);
  else{const o=state.orders.find(x=>x.id===drag.trip),truck=Number(el.dataset.dkTruck)||o.truck_id,day=el.dataset.day||dayOf(o.pickup_at);if(truck!==o.truck_id||day!==dayOf(o.pickup_at))await dkMove(o,truck,day);}}catch(error){dkSnack(error.message,{error:true});}});
