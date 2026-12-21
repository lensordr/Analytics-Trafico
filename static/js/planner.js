'use strict';
// Daily planning: stops of the selected day.
// The day as a notebook: every tractor is a row, its trips of the day are cards of one size, one after the other
// (loading → unloading, no hours: the hours are in the details). A trip shows on its loading day and on its unloading day.
// Click a card for its actions on the right, drag it left/right to change the order, click an empty place on a row to plan
// a new load. The full lists stay below, folded.
const PT_FROM=5*60,PT_TO=21*60,PT_LANE=34,PT_SNAP=15;let plannerChip='all',plannerTab='timeline',plannerSel=null,ptDrag=null,ptJustDragged=false;
document.addEventListener('input',event=>{if(event.target.id==='filter-oc'){ocQuery=event.target.value;ocShow();}});
document.addEventListener('click',event=>{if(!event.target.closest?.('.pt-oc')){const box=$('#pt-oc-results');if(box)box.hidden=true;}else if(event.target.id==='filter-oc')ocShow();});
// OC = Witruck's loading order (load_order) or, for orders made here, the order number (as Billing reads it).
const orderOc=o=>String(o.load_order||o.number||'');
const ocFound=(o,q)=>orderOc(o).toLowerCase().includes(q)||String(o.number||'').toLowerCase().includes(q);
const ocLoadingDay=o=>dayOf(orderStops(o).find(s=>s.kind==='Loading')?.planned_at||o.pickup_at);
let ocQuery='';
// Orders whose OC or number contains the text (2+ characters): exact OC first, then the newest loading day.
function ocResults(){const q=ocQuery.trim().toLowerCase();if(q.length<2)return '';
  const found=state.orders.filter(o=>ocFound(o,q)).sort((a,b)=>(orderOc(b).toLowerCase()===q)-(orderOc(a).toLowerCase()===q)||ocLoadingDay(b).localeCompare(ocLoadingDay(a)));
  if(!found.length)return `<p class="pt-oc-none">No order with OC “${esc(ocQuery.trim())}”.</p>`;
  return found.slice(0,12).map(o=>{const stops=orderStops(o),from=getLocation(stops.find(s=>s.kind==='Loading')?.location_id),to=getLocation([...stops].reverse().find(s=>s.kind==='Unloading')?.location_id),day=ocLoadingDay(o);
    return `<button type="button" class="pt-oc-item" data-action="oc-go" data-id="${o.id}" data-tap-choose><strong>OC ${esc(orderOc(o))}${orderOc(o)!==String(o.number)?` <small>${esc(o.number)}</small>`:''}</strong><span class="pt-oc-day">${day?formatDay(day):'—'}</span><small>${esc(o.plate||'')} · ${esc(from?.city||'?')} → ${esc(to?.city||'?')} · ${esc(o.status)}</small></button>`;}).join('')+(found.length>12?`<p class="pt-oc-none">${found.length-12} more · type more of the OC</p>`:'');}
function ocShow(){const box=$('#pt-oc-results');if(!box)return;box.innerHTML=ocResults();box.hidden=!box.innerHTML;
  // Opens to the left of the box; when the box sits on the left (narrow screen), to the right.
  box.style.left=box.style.right='';if(!box.hidden&&box.getBoundingClientRect().left<($('#main')?.getBoundingClientRect().left||0)+8){box.style.left='0';box.style.right='auto';}}
// Go to the loading day of the order and select it on the timeline.
function ocGo(id){const o=state.orders.find(x=>x.id===Number(id));if(!o)return;ocQuery='';plannerTab='timeline';plannerChip='all';filters.plate='';
  const day=ocLoadingDay(o);if(day)selectedDay=day;plannerSel=o.id;render();
  const trip=document.querySelector(`.pt-trip[data-id="${o.id}"]`);if(trip)trip.scrollIntoView({block:'center',inline:'center'});else orderDetail(o.id);}
const madridClock=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function madridAt(value){const p=Object.fromEntries(madridClock.formatToParts(new Date(value)).map(x=>[x.type,x.value]));return {day:`${p.year}-${p.month}-${p.day}`,min:Number(p.hour)*60+Number(p.minute)};}
// Minutes on the selected day, clipped to the visible window.
function ptMinute(value){const t=madridAt(value);return t.day<selectedDay?PT_FROM:t.day>selectedDay?PT_TO:Math.min(PT_TO,Math.max(PT_FROM,t.min));}
function ptState(o,p){const stops=partStops(o,p);if(stops.every(s=>s.status==='Done'))return 'done';
  if(deliveryAlert(o)?.kind==='overdue'||stops.some(s=>s.status!=='Done'&&stopIsLate(s)))return 'late';return stops.some(s=>s.status==='Done')?'go':'plan';}
const PT_ORDER={late:0,go:1,plan:2,done:3};
function plannerRows(){const rows=new Map();
  // Every active tractor has its row, also with nothing planned yet (like a page of the notebook).
  for(const t of state.trucks)if(t.active&&!t.archived_at)rows.set(t.id,{truck:t,trips:[]});
  for(const o of filteredOrders())for(const p of orderParts(o)){if(!p.truck_id)continue;const start=madridAt(p.start).day,ended=p.end?madridAt(p.end).day:start,end=ended<start?start:ended;if(start>selectedDay||end<selectedDay)continue;
    const row=rows.get(p.truck_id)||{truck:state.trucks.find(t=>t.id===p.truck_id),trips:[]};const stops=partStops(o,p);
    row.trips.push({o,p,state:ptState(o,p),from:getLocation(stops[0]?.location_id),to:getLocation(stops[stops.length-1]?.location_id),at:madridAt(p.start).min,startsBefore:start<selectedDay,endsAfter:end>selectedDay,middle:start<selectedDay&&end>selectedDay});rows.set(p.truck_id,row);}
  const placed=new Map((state.card_order||[]).filter(c=>c.day===selectedDay).map(c=>[`${c.truck_id}|${c.order_id}|${c.first_seq}`,c.pos]));
  const pos=(r,t)=>placed.get(`${r.truck.id}|${t.o.id}|${t.p.first}`);
  return [...rows.values()].filter(r=>r.truck&&r.truck.plate.toLowerCase().includes(filters.plate.toLowerCase())).map(r=>{r.trips.sort((x,y)=>Date.parse(x.p.start)-Date.parse(y.p.start));
    // Cards the dispatcher placed keep their place; new ones follow by time.
    if(r.trips.some(t=>pos(r,t)!=null)){const timed=r.trips.slice();r.trips.sort((x,y)=>(pos(r,x)??1e6+timed.indexOf(x))-(pos(r,y)??1e6+timed.indexOf(y)));}const last=r.trips[r.trips.length-1];
    r.idle=!r.trips.length;
    r.state=r.idle?'idle':r.trips.some(t=>t.state==='late')?'late':r.trips.some(t=>t.state==='go')?'go':r.trips.every(t=>t.state==='done')?'done':'plan';
    // Free after the last trip of the day, when it is unloaded the same day and not late.
    r.free=last&&!last.endsAfter&&last.state!=='late'?last:null;return r;})
    .sort((a,b)=>(a.truck.plan_order??1e9)-(b.truck.plan_order??1e9)||a.truck.plate.localeCompare(b.truck.plate));}
// ⚠ on a card: the order overlaps another one of the same tractor, driver or trailer (the server's list).
function ptOverlap(o){const list=(state.overlaps||{})[o.id];return list?.length?`<span class="pt-warn" title="${esc(`Overlaps with ${list.join(', ')} (same tractor, driver or trailer at the same time)`)}">⚠</span>`:'';}
function plannerView(){const rows=plannerRows(),isFree=r=>r.free||r.idle,count=k=>rows.filter(r=>k==='free'?isFree(r):r.state===k).length,shown=rows.filter(r=>plannerChip==='all'||(plannerChip==='free'?isFree(r):r.state===plannerChip));
  const all=rows.flatMap(r=>r.trips);if(!all.some(t=>t.o.id===plannerSel))plannerSel=(all.find(t=>t.state==='late')||all.find(t=>t.state==='go')||all[0])?.o.id??null;
  const alerts=deliveryAlerts(),overdue=alerts.filter(x=>x.alert.kind==='overdue').length,today=selectedDay===dayOf(state.now);
  const chip=(k,label,n)=>`<button class="pt-chip ${k} ${plannerChip===k?'on':''}" data-action="plan-chip" data-id="${k}">${label} <b>${n}</b></button>`;
  const orders=filteredOrders(),loading=dayStops(orders,'Loading'),unloading=dayStops(orders,'Unloading'),swaps=dayStops(orders,'Trailer swap');
  const tripButton=t=>`<button class="pt-trip ${t.state} ${t.o.id===plannerSel?'sel':''} ${t.startsBefore?'cut-l':''} ${t.endsAfter?'cut-r':''}" data-action="plan-select" data-id="${t.o.id}" data-at="${t.at}" ${t.startsBefore?'data-earlier="1"':''} ${ptMovable(t.o)?'data-drag="1"':''} data-first="${t.p.first}" title="${esc(`${t.o.number} · ${t.from?.city||'?'} → ${t.to?.city||'?'}${t.startsBefore?' · loaded on an earlier day':''}${t.endsAfter?' · unloads on a later day':''} · double-click for details`)}">${ptOverlap(t.o)}${t.middle?`⇢ In transit · ${esc(t.to?.city||'?')} ›`:t.startsBefore?`↓ Desc · ${esc(t.to?.city||'?')}`:`${esc(t.from?.city||'?')} → ${esc(t.to?.city||'?')}${t.endsAfter?' ›':''}`}${t.o.status==='Planned'&&!t.o.invoice_id?`<span class="pt-x" data-action="plan-cancel" data-id="${t.o.id}" role="button" title="Cancel ${esc(t.o.number)}">×</span>`:''}</button>`;
  const row=r=>`<div class="pt-row ${r.state}" data-truck-row="${r.truck.id}"><div class="pt-who" data-row-grip title="Drag up or down to change the order"><strong>${esc(r.truck.plate)}</strong><small>${esc(state.drivers.find(d=>d.id===r.truck.driver_id)?.name||(r.trips[0]?partVehicle(r.trips[0].o,r.trips[0].p).driver_name:''))}</small></div><div class="pt-track" data-action="plan-slot" data-truck="${r.truck.id}" title="Click to plan a load for ${esc(r.truck.plate)}">${r.trips.map(tripButton).join('')}${r.free?`<button class="pt-free" data-action="reload-order" data-id="${r.free.o.id}" data-first="${r.free.p.first}" title="Plan the next load for ${esc(r.truck.plate)}">＋ next · ${esc(r.free.to?.city||'')}</button>`:''}</div></div>`;
  return `<div class="pt-bar"><button class="btn small" data-action="prev-day" aria-label="Previous day">‹</button><input type="date" id="planning-date" value="${selectedDay}" aria-label="Planning day"><button class="btn small" data-action="next-day" aria-label="Next day">›</button><button class="btn small ${today?'':'primary'}" data-action="today">Today</button>
  <h1 class="pt-title">${formatDay(selectedDay,true)}${today?' <small>today</small>':''}</h1><span class="pt-spacer"></span>${alerts.length?`<button class="pt-alert ${overdue?'overdue':''}" data-action="plan-alerts">${overdue?'⚠':'⏱'} ${alerts.length} to follow up</button>`:''}${todoButton()}<button class="btn" data-action="route-finder" title="Choose a loading and an unloading place: the tractors that did it before, and who is free">🔎 Who can do a route</button><button class="btn" data-action="place-load-finder" title="Choose only the unloading place: the saved routes loading nearby and the clients to contact">📞 Next load after an unloading</button><button class="btn primary" data-action="new-order">＋ New order</button></div>
  <div id="pt-todo" hidden>${todoPanel()}${itvPanel()}</div><div id="pt-alerts" hidden>${alertsPanel()}</div>
  ${plannerTabs()}${plannerTab==='parked'?parkedTrailersView():`
  <div class="pt-chips">${chip('all','All',rows.length)}${chip('late','Late',count('late'))}${chip('go','On the road',count('go'))}${chip('plan','Planned',count('plan'))}${chip('done','Done',count('done'))}${chip('free','Free',count('free'))}
  <span class="pt-spacer"></span><input id="filter-plate" class="pt-search" data-filter="plate" data-suggest="plates" autocomplete="off" placeholder="Find a tractor…" value="${esc(filters.plate)}" aria-label="Find a tractor"><div class="pt-oc"><input id="filter-oc" class="pt-search" type="search" autocomplete="off" placeholder="Find an OC…" value="${esc(ocQuery)}" aria-label="Find a loading order (OC)"><div id="pt-oc-results" class="pt-oc-results" ${ocResults()?'':'hidden'}>${ocResults()}</div></div></div>
  <div class="pt-layout"><section class="panel pt-board"><div class="pt-scroll"><div class="pt-grid">
  ${shown.map(row).join('')||`<div class="pt-empty">${empty(rows.length?'No tractor in this filter':'No trips on this day',rows.length?'Choose another filter above.':'Add a loading order, or pick another day.','new-order','New order')}</div>`}
  </div></div>
  <div class="pt-legend"><span class="done">done</span><span class="go">on the road</span><span class="plan">planned</span><span class="late">late</span><span class="free">free · click to plan</span><span class="tip">Click an empty place on a row for a new load · drag a card left or right to change the order · double-click for details · drag a tractor up or down</span></div></section>
  <aside class="panel pt-side">${plannerSide()}</aside></div>
  <details class="panel pt-lists"><summary>Loading and unloading lists · ${loading.length} loadings · ${unloading.length} unloadings${swaps.length?` · ${swaps.length} swaps`:''} · more filters</summary>
  <div class="filters">${[['loading','Loading place'],['unloading','Unloading place']].map(([k,l])=>`<div class="filter wide"><label for="filter-${k}">${l}</label><input id="filter-${k}" data-filter="${k}" data-suggest="places" autocomplete="off" placeholder="City, company or postcode" value="${esc(filters[k])}"></div>`).join('')}<div class="filter"><label for="filter-operation">Operation</label><select id="filter-operation" data-filter="operation"><option value="">All operations</option>${['International','National','Local'].map(v=>`<option ${filters.operation===v?'selected':''}>${v}</option>`).join('')}</select></div><div class="filter"><label for="filter-status">Order status</label><select id="filter-status" data-filter="status"><option value="">All active</option>${['Planned','In transit','Completed','Cancelled'].map(v=>`<option ${filters.status===v?'selected':''}>${v}</option>`).join('')}</select></div><button class="btn small" data-action="clear-filters">Reset</button></div>
  ${dailyStopSection(loading,'Loading')}${dailyStopSection(swaps,'Trailer swap')}${dailyStopSection(unloading,'Unloading')}</details>`}`;}
function plannerTabs(){const n=parkedTrailers().filter(x=>x.when==='now').length;
  return `<div class="pt-tabs" role="tablist">${[['timeline','Timeline'],['parked',`🅿 Parked trailers${n?` <b>${n}</b>`:''}`]].map(([k,l])=>`<button role="tab" aria-selected="${plannerTab===k}" class="${plannerTab===k?'on':''}" data-action="plan-tab" data-id="${k}">${l}</button>`).join('')}</div>`;}
// The trailer of an order at a stop: the order's trailer, or the one picked up at an earlier swap.
function trailerAtStop(o,seq){let id=o.trailer_id,plate=o.trailer;for(const s of orderStops(o))if(s.seq<seq&&s.kind==='Trailer swap'&&(s.pick_trailer_id||s.pick_trailer)){id=s.pick_trailer_id||null;plate=s.pick_trailer||'';}
  return {id,plate:(state.trailers||[]).find(t=>t.id===id)?.plate||plate||'?'};}
// Trailers left loaded for another tractor: parked now, to be parked, and picked up in the last 30 days.
function parkedTrailers(){const list=[],since=Date.now()-30*864e5;
  for(const o of state.orders){if(o.status==='Cancelled')continue;const stops=orderStops(o);
    for(const s of stops){if(s.kind!=='Tractor change')continue;
      const when=s.status!=='Done'?'soon':s.picked_up_at?'past':'now';if(when==='past'&&Date.parse(s.picked_up_at)<since)continue;
      const loads=stops.filter(x=>x.seq<s.seq&&x.kind==='Loading'),next=nextPart(o,s);
      list.push({when,o,s,trailer:trailerAtStop(o,s.seq),place:getLocation(s.location_id),at:s.done_at||s.planned_at,loads,
        loadedBy:loads[0]?partVehicle(o,stopPart(o,loads[0])):null,leftBy:partVehicle(o,stopPart(o,s)),
        taker:next?.truck_id?partVehicle(o,next):null,takeAt:s.picked_up_at||s.pickup_at,
        to:stops.filter(x=>x.seq>s.seq&&x.kind==='Unloading')});}}
  // Trailers parked some other way (dropped at a swap, or set by hand): what they carry, when known.
  const listed=new Set(list.filter(x=>x.when==='now').map(x=>x.trailer.id));
  for(const t of state.trailers||[]){if(!t.active||t.archived_at||!t.parked_location_id||listed.has(t.id))continue;const c=parkedTrailerCargo(t.id);
    list.push({when:'now',o:c?.order||null,s:null,trailer:{id:t.id,plate:t.plate},place:getLocation(t.parked_location_id),at:t.parked_at||c?.at,loads:c?.loads||[],
      loadedBy:c?.order?partVehicle(c.order,orderParts(c.order)[0]):null,leftBy:c?.order?partVehicle(c.order,orderParts(c.order)[0]):null,taker:null,takeAt:null,to:c?.unloading?[c.unloading]:[]});}
  return list.sort((a,b)=>(Date.parse(a.at)||0)-(Date.parse(b.at)||0));}
// Filters of the Parked trailers tab: the day it was parked (last 30 days) and who parked it (the driver who left it).
let parkedDay='',parkedBy='';
const parkedWho=x=>x.leftBy&&x.leftBy.driver_name!=='Driver not set'?x.leftBy.driver_name:(x.leftBy?.plate||'');
function parkedFilters(all){const since=dayOf(dispatchStamp(Date.now()-29*864e5)),count=(list,key)=>list.reduce((m,v)=>m.set(v,(m.get(v)||0)+1),new Map());
  const days=count(all.map(x=>dayOf(x.at)).filter(d=>d&&d>=since&&d<=dayOf(state.now)),null),who=count(all.map(parkedWho).filter(Boolean),null);
  const opt=(value,label,n,sel)=>`<option value="${esc(value)}" ${value===sel?'selected':''}>${esc(label)}${n!=null?` (${n})`:''}</option>`;
  return `<section class="panel padded parked-filters"><div class="field"><label for="parked-day">Day parked · last 30 days</label><select id="parked-day">${opt('','All days',null,parkedDay)}${[...days].sort((a,b)=>b[0].localeCompare(a[0])).map(([d,n])=>opt(d,formatDay(d),n,parkedDay)).join('')}</select></div>`
    +`<div class="field"><label for="parked-by">Parked by</label><select id="parked-by">${opt('','Everyone',null,parkedBy)}${[...who].sort((a,b)=>a[0].localeCompare(b[0])).map(([w,n])=>opt(w,w,n,parkedBy)).join('')}</select></div>`
    +`${parkedDay||parkedBy?'<button type="button" class="btn small" data-action="parked-clear">Clear filters</button>':''}</section>`;}
document.addEventListener('change',event=>{const id=event.target.id;if(id==='parked-day'){parkedDay=event.target.value;render();}else if(id==='parked-by'){parkedBy=event.target.value;render();}});
// Assign tractor from the Parked trailers tab: the same tractor change as in the trip details (/api/assign-tractor).
function parkedAssign(orderId,seq){const o=state.orders.find(x=>x.id===Number(orderId)),s=o&&orderStops(o).find(x=>x.seq===Number(seq));if(!s)return;
  const stops=orderStops(o),last=stops[stops.length-1],trailer=trailerAtStop(o,s.seq);
  showModal('Assign tractor',`<div class="relay-edit">${notice(`<strong>${esc(trailer?.plate||'Trailer')}</strong> · trip <strong>${esc(o.number)}</strong>${o.client_id?` · ${esc(companyName(o.client_id))}`:''}<br>Parked at ${esc(placeLabel(getLocation(s.location_id)))} since ${formatDate(s.done_at||s.planned_at)} → final unloading ${esc(placeLabel(getLocation(last?.location_id)))}. The trip's card shows in the chosen tractor's row.`)}`
    +`<div class="form-grid">${searchSelectField('Tractor that takes the trailer','relay_truck_'+s.seq,state.trucks.filter(t=>t.active&&!t.archived_at).map(t=>({id:t.id,label:t.plate,hint:[t.operation,state.drivers.find(d=>d.id===t.driver_id)?.name].filter(Boolean).join(' · ')})),s.truck_id,{empty:'Not chosen yet',placeholder:'Search a tractor…'})}`
    +`<div class="field"><label>Driver</label><select data-relay-driver><option value="">Tractor's driver</option>${state.drivers.filter(d=>d.active).map(d=>`<option value="${d.id}" ${d.id===s.driver_id?'selected':''}>${esc(d.name)} · ${esc(d.carrier)}</option>`).join('')}</select></div>`
    +`<div class="field"><label>Pickup day</label><input type="date" data-relay-pickup value="${dayOf(s.pickup_at||(s.status==='Done'?dispatchStamp(Date.now()):s.planned_end_at))}"></div></div>`
    +`<div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="button" class="btn primary" data-action="assign-tractor" data-id="${o.id}" data-seq="${s.seq}" data-back="1">Save</button></div></div>`,'PARKED TRAILERS');}
// A tractor takes a parked trailer now (/api/hitch-trailer); the trailer it had stays parked there.
function parkedHitch(trailerId){const t=(state.trailers||[]).find(x=>x.id===Number(trailerId));if(!t)return;const place=getLocation(t.parked_location_id);
  showModal('Attach tractor',`<div class="hitch-edit">${notice(`<strong>${esc(t.plate)}</strong> · parked at ${esc(placeLabel(place))}${t.parked_at?' since '+formatDate(t.parked_at):''}.<br>The tractor takes it now. If the tractor has a trailer, that one stays parked here.`)}`
    +`<div class="form-grid">${searchSelectField('Tractor','hitch_truck',state.trucks.filter(k=>k.active&&!k.archived_at).map(k=>({id:k.id,label:k.plate,hint:[state.drivers.find(d=>d.id===k.driver_id)?.name,k.trailer?'has '+k.trailer:'no trailer'].filter(Boolean).join(' · ')})),'',{empty:'Not chosen yet',placeholder:'Search a tractor…'})}</div>`
    +`<div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="button" class="btn primary" data-action="hitch-trailer" data-id="${t.id}">Attach</button></div></div>`,'PARKED TRAILERS');}
// Trailers on a tractor now: each can be left at the base (/api/park-truck-trailer).
let parkedTruckQuery='';
function trailersOnTractors(){const base=homeBase(),q=searchNorm(parkedTruckQuery);
  const list=state.trucks.filter(k=>k.active&&!k.archived_at&&k.trailer_id).map(k=>({k,driver:state.drivers.find(d=>d.id===k.driver_id),trailer:(state.trailers||[]).find(x=>x.id===k.trailer_id)}))
    .filter(x=>!q||searchNorm([x.k.plate,x.trailer?.plate||x.k.trailer,x.driver?.name].join(' ')).includes(q)).sort((a,b)=>a.k.plate.localeCompare(b.k.plate));
  const row=x=>`<tr><td><strong>${esc(x.trailer?.plate||x.k.trailer||'?')}</strong></td><td><strong>${esc(x.k.plate)}</strong><small>${esc(x.driver?.name||'No driver')}</small></td>
    <td>${base?`<button type="button" class="btn small" data-action="park-truck-trailer" data-id="${x.k.id}">🅿 Park at ${esc(base.company)}</button>`:'<small>Set the home base in Settings</small>'}</td></tr>`;
  return `<section class="panel parked-section"><h2>On a tractor <small>${list.length}</small></h2><p class="subtitle">The trailer each tractor has now. Park it at the base and the tractor stays without a trailer.</p>
    <div class="field nearby-search"><label for="parked-truck-search">Search</label><input id="parked-truck-search" type="search" value="${esc(parkedTruckQuery)}" placeholder="Tractor, trailer or driver…" autocomplete="off"></div>
    ${list.length?`<div class="table-scroll"><table class="clients-table parked-table"><thead><tr><th>Trailer</th><th>Tractor · driver</th><th></th></tr></thead><tbody>${list.map(row).join('')}</tbody></table></div>`:'<p class="subtitle">None.</p>'}</section>`;}
document.addEventListener('input',event=>{if(event.target.id!=='parked-truck-search')return;parkedTruckQuery=event.target.value;clearTimeout(filterTimer);filterTimer=setTimeout(()=>{render();const el=$('#parked-truck-search');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}},200);});
function parkedTrailersView(){const all=parkedTrailers().filter(x=>(!parkedDay||dayOf(x.at)===parkedDay)&&(!parkedBy||parkedWho(x)===parkedBy)),when=s=>s?formatDate(s):'';
  const stopsText=(stops,empty)=>stops.length?stops.map(x=>`<div>${esc(getLocation(x.location_id)?.city||'?')}<small>${x.status==='Done'?'✓ '+when(x.done_at):stopDate(x)}</small></div>`).join(''):`<small>${empty}</small>`;
  const who=v=>v?`<strong>${esc(v.plate)}</strong><small>${esc(v.driver_name)}</small>`:'<small>—</small>';
  const row=x=>`<tr ${x.o?`data-action="order-detail" data-id="${x.o.id}" class="clickable" title="Open ${esc(x.o.number)}"`:''}>
    <td><strong>${esc(x.trailer.plate)}</strong>${x.o?`<small>${esc(x.o.number)} · ${esc(x.o.client_id?companyName(x.o.client_id):'')}</small>`:'<small>No trip · empty or not known</small>'}</td>
    <td>${esc(x.place?.city||'?')}<small>${esc(x.place?.name||'')}</small><small>${x.when==='soon'?'planned ':x.when==='past'?'left ':'since '}${when(x.at)}</small></td>
    <td>${stopsText(x.loads,'—')}${x.loadedBy?`<small>by ${esc(x.loadedBy.plate)} · ${esc(x.loadedBy.driver_name)}</small>`:''}</td>
    <td>${who(x.leftBy)}</td>
    <td>${stopsText(x.to,'—')}</td>
    <td>${x.taker?`${who(x.taker)}<small>${x.when==='past'?'took it ':'takes it '}${when(x.takeAt)}</small>`:x.o&&x.s?'<span class="need-tractor">No tractor yet</span>':'<small>—</small>'}${x.when==='now'&&x.o&&x.s?`<button type="button" class="btn small ${x.taker?'':'primary'} parked-assign" data-action="parked-assign" data-id="${x.o.id}" data-seq="${x.s.seq}">⛟ ${x.taker?'Change tractor':'Assign tractor'}</button>`:''}${x.when==='now'&&!x.s&&x.trailer.id?`<button type="button" class="btn small primary parked-assign" data-action="parked-hitch" data-id="${x.trailer.id}">🔗 Attach tractor</button>`:''}</td></tr>`;
  const section=(k,title,help)=>{const items=all.filter(x=>x.when===k);if(k==='past')items.reverse();
    return `<section class="panel parked-section"><h2>${title} <small>${items.length}</small></h2><p class="subtitle">${help}</p>${items.length?`<div class="table-scroll"><table class="clients-table parked-table"><thead><tr><th>Trailer · trip</th><th>Parked at</th><th>Loaded</th><th>Left by</th><th>Goes to</th><th>Picked up by</th></tr></thead><tbody>${items.map(row).join('')}</tbody></table></div>`:'<p class="subtitle">None.</p>'}</section>`;};
  return parkedFilters(parkedTrailers())+section('now','🅿 Parked now','Click a row to open the trip: choose the tractor that takes the trailer on, or confirm the pickup.')
    +trailersOnTractors()
    +section('soon','To be parked','Trips planned to leave their trailer for another tractor.')
    +section('past','Picked up · last 30 days','Who left each trailer, and who took it on.');}
// The selected trip: its stops and what can be done now.
function plannerSide(){const o=state.orders.find(x=>x.id===plannerSel);if(!o)return `<p class="subtitle">Click a trip on the timeline to see its stops and confirm them.</p>`;
  const next=nextStop(o),parts=orderParts(o),part=parts.find(p=>next&&next.seq>p.first&&next.seq<=p.last)||parts.at(-1),driver=state.drivers.find(d=>d.id===(part.first===1?o.driver_id:part.driver_id)),client=o.client_id?getLocation(o.client_id):null;
  return `<div class="pt-side-head"><button class="link-button" data-action="order-detail" data-id="${o.id}">${esc(o.number)}</button>${orderStatusBadge(o)}</div>
  <h3>${hasRelay(o)?orderParts(o).map(p=>{const v=partVehicle(o,p);return `${esc(v.plate)} · ${esc(v.driver_name)}`;}).join(' → '):`${esc(o.plate)} · ${esc(o.driver_name)}`}</h3><p class="subtitle">Trailer ${esc(trailerChain(o))}${o.status==='Planned'?' '+trailerButton(o):''}${client?` · ${esc(client.company)}`:''}</p>
  <ol class="pt-stops">${orderStops(o).map(s=>{const place=getLocation(s.location_id);return `<li class="${s.status==='Done'?'done':s.seq===next?.seq?'next':''} ${s.status!=='Done'&&stopIsLate(s)&&o.status!=='Cancelled'?'late':''}"><span>${stopIcon[s.kind]}</span><div><strong>${esc(place?.city||'?')}</strong><small>${esc(place?.company||'')}</small><small>${s.status==='Done'?`✓ ${formatDate(s.done_at||s.planned_at)}`:`${s.seq>1&&!s.day_only?'≈ ':''}${stopDate(s)}`}</small></div></li>`;}).join('')}</ol>
  <div class="pt-actions">${next&&o.status!=='Cancelled'?`<button class="btn primary" data-action="confirm-stop" data-id="${o.id}" data-seq="${next.seq}">${confirmLabel(o,next)}</button>`:''}
  <button class="btn" data-action="order-detail" data-id="${o.id}">Change ETA · details</button>
  ${o.status!=='Cancelled'?`<button class="btn" data-action="open-whatsapp" data-id="${o.id}" data-part="${part.first}">💬 WhatsApp driver</button>`:''}${driver?.phone?`<a class="btn" href="${esc(telHref(driver.phone))}">☎ Call ${esc(driver.name)}</a>`:''}
  ${o.status!=='Cancelled'?`<button class="btn" data-action="reload-order" data-id="${o.id}">＋ Next load after this</button>`:''}
  ${ptMovable(o)?`<div class="pt-move"><button class="btn small" data-action="move-order" data-id="${o.id}" data-minutes="-1440">◀ 1 day earlier</button><button class="btn small" data-action="move-order" data-id="${o.id}" data-minutes="1440">1 day later ▶</button></div>`:''}</div>`;}
// Every trip but a cancelled one can be moved; a completed one moves with the driver's confirmed times.
const ptMovable=o=>o.status!=='Cancelled'&&!o.invoice_id;
// The cards flow one after the other (no hours), so there is nothing to place.
function placeTimeline(){}
// The tractor's last part of a trip started by that moment, also a part it took over at a tractor change
// (that trip is on the other tractor's name): the next load starts there, with the trailer it has then.
function ptLastPart(truckId,at){let best=null;for(const o of state.orders){if(o.status==='Cancelled')continue;const parts=orderParts(o);
  for(const p of parts){if(p.truck_id!==truckId||Date.parse(p.start)>at)continue;const end=Date.parse(p.end)||Date.parse(p.start);if(!best||end>best.end)best={o,p,end,last:p===parts.at(-1)};}}return best;}
// A new load on a row goes after the tractor's other trips of the day (the app sets its hour). Same trailer as "+ next":
// the one it has at the end of that part (after any trailer swap); a part it handed over leaves it with its own trailer.
// A new order for tractor t on a day: the driver and trailer it really has by then, loading where it last unloaded.
function truckDayDraft(t,day){const prev=ptLastPart(t.id,dispatchInputInstant(day+'T23:59')),o=prev?.o,p=prev?.p;
  const trailerId=prev?(prev.last?finalTrailerId(o):t.trailer_id):t.trailer_id,trailer=(state.trailers||[]).find(x=>x.id===trailerId)?.plate||(prev?.last&&trailerId===o.trailer_id?o.trailer:'');
  const loading=prev?(partStops(o,p).at(-1)?.location_id||o.unloading_id):t.location_id;
  return {truck_id:t.id,driver_id:(prev&&(p.driver_id||(p.first===1?o.driver_id:'')))||t.driver_id,trailer_id:trailerId||'',trailer,loading_id:loading||'',pickup_at:day,timing:'manual'};}
function planSlot(track){const t=state.trucks.find(v=>v.id===Number(track.dataset.truck));if(!t)return;openOrder(truckDayDraft(t,selectedDay));}
// Drag a card left/right among the tractor's cards of the day: it takes that place, freehand. Only the order of
// the cards is saved; the times stay as they are (change them in the details or with the day buttons).
document.addEventListener('pointerdown',event=>{const el=event.target.closest?.('.pt-trip[data-drag]');if(!el||event.button!==0||event.target.closest('.pt-x'))return;
  ptDrag={el,x:event.clientX,id:Number(el.dataset.id),at:Number(el.dataset.at)};el.setPointerCapture(event.pointerId);});
document.addEventListener('pointermove',event=>{if(!ptDrag)return;const dx=event.clientX-ptDrag.x;if(Math.abs(dx)<5&&!ptDrag.moving)return;ptDrag.moving=true;
  ptDrag.el.classList.add('dragging');ptDrag.el.style.transform=`translateX(${dx}px)`;});
function ptDropOrder(drag){const box=drag.el.getBoundingClientRect(),mid=box.left+box.width/2;
  const cards=[...drag.el.parentElement.querySelectorAll('.pt-trip[data-id]')].map(x=>{const r=x.getBoundingClientRect();return {el:x,mid:x===drag.el?mid:r.left+r.width/2};}).sort((a,b)=>a.mid-b.mid);
  return cards.map(c=>({order_id:Number(c.el.dataset.id),first:Number(c.el.dataset.first||1)}));}
document.addEventListener('pointerup',async()=>{const drag=ptDrag;ptDrag=null;if(!drag?.moving)return;ptJustDragged=true;setTimeout(()=>{ptJustDragged=false;},300);
  const reset=()=>{drag.el.classList.remove('dragging');drag.el.style.transform='';};
  const items=ptDropOrder(drag),before=[...drag.el.parentElement.querySelectorAll('.pt-trip[data-id]')].map(x=>`${x.dataset.id}|${x.dataset.first||1}`).join(),after=items.map(i=>`${i.order_id}|${i.first}`).join();
  if(before===after){reset();return;}
  const truck=Number(drag.el.closest('[data-truck]').dataset.truck);
  try{await api('/api/card-order',{day:selectedDay,truck_id:truck,items});
    state.card_order=(state.card_order||[]).filter(c=>!(c.day===selectedDay&&c.truck_id===truck)).concat(items.map((i,pos)=>({day:selectedDay,truck_id:truck,order_id:i.order_id,first_seq:i.first,pos})));
    plannerSel=drag.id;render();}
  catch(error){reset();toast(error.message,true);}});
// Drag a tractor (its name) up or down: the rows keep that order, for everyone.
let ptRowDrag=null;
document.addEventListener('pointerdown',event=>{const grip=event.target.closest?.('[data-row-grip]');if(!grip||event.button!==0)return;const row=grip.closest('[data-truck-row]');
  ptRowDrag={row,y:event.clientY,moved:false};row.classList.add('row-drag');grip.setPointerCapture(event.pointerId);event.preventDefault();});
document.addEventListener('pointermove',event=>{if(!ptRowDrag)return;if(Math.abs(event.clientY-ptRowDrag.y)<4&&!ptRowDrag.moved)return;ptRowDrag.moved=true;
  const rows=[...document.querySelectorAll('[data-truck-row]')].filter(r=>r!==ptRowDrag.row);
  const after=rows.find(r=>{const box=r.getBoundingClientRect();return event.clientY<box.top+box.height/2;});
  if(after)after.before(ptRowDrag.row);else rows.at(-1)?.after(ptRowDrag.row);});
document.addEventListener('pointerup',async()=>{const drag=ptRowDrag;ptRowDrag=null;if(!drag)return;drag.row.classList.remove('row-drag');if(!drag.moved)return;
  // The rows shown now (perhaps filtered) take their new order; the hidden ones keep their places around them.
  const shown=[...document.querySelectorAll('[data-truck-row]')].map(r=>Number(r.dataset.truckRow)),all=plannerRows().map(r=>r.truck.id),set=new Set(shown);let i=0;
  const ids=all.map(id=>set.has(id)?shown[i++]:id);
  try{await api('/api/truck-order',{ids});await refresh();}catch(error){toast(error.message,true);await refresh();}});
document.addEventListener('pointercancel',()=>{if(ptDrag){ptDrag.el.classList.remove('dragging');ptDrag.el.style.transform='';ptDrag=null;}});
// The click that ends a drag does not also select the card.
// Double-click a card to open the journey details.
document.addEventListener('dblclick',event=>{const el=event.target.closest?.('.pt-trip[data-id]');if(!el||event.target.closest('.pt-x'))return;event.preventDefault();orderDetail(el.dataset.id);});
document.addEventListener('click',event=>{if(ptJustDragged&&event.target.closest?.('.pt-trip')){event.stopImmediatePropagation();event.preventDefault();ptJustDragged=false;}},true);
function journeyStop(o,s,active){const point=getLocation(s.location_id),kindClass=s.kind==='Loading'?'loading-stop':['Trailer swap','Tractor change'].includes(s.kind)?'swap-stop':'unloading-stop',done=s.status==='Done';return `<div class="journey-stop ${kindClass} ${active?'active-stop':'context-stop'} ${done?'done-stop':''} ${stopIsLate(s)&&o.status!=='Cancelled'?'late-stop':''}"><div class="stop-label">${stopIcon[s.kind]} ${stopKindLabel(o,s)}${active?'<span>THIS STOP</span>':''}</div><strong>${esc(point?.city||'Unknown location')}</strong><div class="stop-company">${esc(point?.company)}</div><div class="stop-address">${esc(point?.postal_code)} · ${esc(point?.country)}</div>${s.material||s.weight_kg?`<div class="stop-material">▣ ${esc([s.material,s.weight_kg?formatKg(s.weight_kg):''].filter(Boolean).join(' · '))}</div>`:''}${s.kind==='Trailer swap'?`<div class="stop-swap">Leave ${esc(s.drop_trailer||'—')} · take ${esc(s.pick_trailer)}</div>`:''}${s.kind==='Tractor change'?`<div class="stop-swap">→ ${esc(relayText(o,s))}</div>`:''}<div class="stop-time">${done?`✓ ${s.done_at?formatDate(s.done_at):'Done'}`:(active&&!s.day_only?formatTime(s.planned_at):stopDate(s))}${!done&&s.seq>1&&!s.day_only?'<span>estimated</span>':''}</div></div>`;}
function journeyChain(o,activeSeq){return orderStops(o).map((s,i)=>(i?`<div class="journey-connector"><span>→</span><small>${km(s.leg_km)}</small></div>`:'')+journeyStop(o,s,s.seq===activeSeq)).join('');}
function stopAction(o,s){if(o.status==='Cancelled')return '';if(s.status==='Done')return `<span class="stop-confirmed">${confirmLabel(o,s)} ${s.done_at?formatTime(s.done_at):''}</span>`;const next=nextStop(o);return next?.seq===s.seq?`<button class="btn small primary confirm-stop" data-action="confirm-stop" data-id="${o.id}" data-seq="${s.seq}">${confirmLabel(o,s)}</button>`:`<small class="muted">After stop ${next?.seq} is confirmed</small>`;}
function completedTripsOnDay(truckId,day){return state.orders.filter(order=>order.truck_id===truckId&&order.status==='Completed'&&deliveryDay(order)===day).length;}
function tripProgressBadge(order,day){const count=completedTripsOnDay(order.truck_id,day),done=count>=4,label=`${order.plate}: ${count} completed trips out of a daily target of 4 on ${formatDay(day,true)}. Counts completed orders by unloading date, across all locations.`;return `<div class="journey-progress"><span class="daily-trip-progress ${done?'target-reached':'target-pending'}" title="${esc(label)}" aria-label="${esc(label)}">${done?'✓':'◷'} ${count} / 4 trips</span></div>`;}
function journeyRow({order:o,stop:s,day}){const stops=orderStops(o),activityClass=s.kind==='Loading'?'loading-activity':['Trailer swap','Tractor change'].includes(s.kind)?'swap-activity':'unloading-activity',v=partVehicle(o,stopPart(o,s));return `<tr class="journey-row" data-order-id="${o.id}" title="Open journey details" data-stop-seq="${s.seq}" data-planning-day="${day}"><td class="vehicle-cell"><strong>${esc(v.plate)}</strong>${s.kind==='Tractor change'?`<small>→ ${esc(partVehicle(o,nextPart(o,s)||{}).plate)}</small>`:''}<small>Trailer ${esc(trailerChain(o))}</small><div class="journey-driver">${esc(v.driver_name)}</div><small>${esc(v.carrier)}</small><small>${badge(o.operation,'gray')}</small><div class="vehicle-activity"><div class="activity-label ${activityClass}">${stopIcon[s.kind]} ${stopKindLabel(o,s)} <b>${s.status==='Done'&&s.done_at?formatTime(s.done_at):s.day_only?'':(s.seq>1?'≈ ':'')+formatTime(s.planned_at)}</b>${nextDayMark(o,s)}</div><small>Stop ${s.seq} of ${stops.length}</small></div></td><td class="journey-cell">${tripProgressBadge(o,day)}<div class="journey-stops">${journeyChain(o,s.seq)}</div></td><td class="ready-cell"><div class="ready-label">${o.status==='Cancelled'?'Cancelled order':o.status==='Completed'?'Delivered':'Planned availability'}</div><strong>${o.status==='Completed'&&o.delivered_at?formatDate(o.delivered_at):planDate(o.available_at,lastStopDayOnly(o))}</strong><small>At ${esc(getLocation(o.unloading_id)?.city)}</small>${['Planned','In transit'].includes(o.status)?'<small>Check remaining driver hours</small>':''}</td><td class="order-cell"><button class="link-button" data-action="order-detail" data-id="${o.id}">${esc(o.number)}</button><small>${orderStatusBadge(o)}</small>${stopAction(o,s)}<button class="journey-open" data-action="order-detail" data-id="${o.id}">View journey ↗</button></td></tr>`;}
