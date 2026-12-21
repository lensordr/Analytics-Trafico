'use strict';
// Suggest the closest tractor (order form, client requests) and whether drivers opened their link.

// ---------------------------------------------------------------- Suggest tractor (order form)
// Where each tractor is at the loading time: busy until the end of a part that covers it, else after its last part.
function tractorAt(t,at){const parts=state.orders.filter(o=>o.status!=='Cancelled').flatMap(o=>orderParts(o).filter(p=>p.truck_id===t.id).map(p=>({o,p})));
  const busy=parts.find(x=>Date.parse(x.p.start)<=at&&Date.parse(x.p.end)>at),before=parts.filter(x=>Date.parse(x.p.end)<=at).sort((a,b)=>Date.parse(b.p.end)-Date.parse(a.p.end))[0],ref=busy||before;
  const next=parts.filter(x=>Date.parse(x.p.start)>at).sort((a,b)=>Date.parse(a.p.start)-Date.parse(b.p.start))[0];
  const place=ref?getLocation(orderStops(ref.o).find(s=>s.seq===ref.p.last)?.location_id||ref.o.unloading_id):getLocation(t.location_id);
  return {place,free:ref?Date.parse(ref.p.end):null,next,driverId:ref?.p.driver_id||t.driver_id};}
function suggestTractors(loadingId,at,exclude){const target=getLocation(loadingId);if(!target||target.lat==null)return null;const now=Date.now();
  return state.trucks.filter(t=>t.active&&!t.archived_at&&t.id!==exclude).map(t=>{const a=tractorAt(t,at);if(!a.place||a.place.lat==null)return null;
    const air=pointKm(a.place,target),km=air*1.25,hours=km/65,ready=Math.max(a.free??now,now),arrive=ready+hours*3600000,driver=state.drivers.find(d=>d.id===a.driverId);
    return {t,driver,from:a.place,km,hours,ready,arrive,late:arrive>at+30*60000,next:a.next,own:/malcom/i.test(driver?.carrier||'')||!driver?.carrier};}).filter(Boolean)
    .sort((x,y)=>(x.late-y.late)||(x.late?x.arrive-y.arrive:x.km-y.km));}
function renderTractorSuggestions(form){const box=$('#tractor-suggest',form);if(!box)return;const e=form.elements,pick=e.pickup_at.value,at=pick?dispatchInputInstant(pick.length===10?pick+'T18:00':pick):Date.now();
  if(!e.loading_id.value){box.innerHTML=notice('Choose the loading point first: the suggestion ranks the tractors by empty km to it.',true);return;}
  const list=suggestTractors(e.loading_id.value,at,0);if(!list){box.innerHTML=notice('The loading point has no coordinates yet. Save its position first (Data to complete).',true);return;}
  const shown=list.slice(0,6);box.innerHTML=`<div class="suggest-box"><div class="suggest-head"><strong>Closest tractors for ${esc(getLocation(e.loading_id.value)?.city||'')} · ${planDate(dispatchStamp(at),pick.length===10)}</strong><button type="button" class="link-button" data-action="close-suggest">Close</button></div>${shown.map(r=>`<div class="suggest-row ${r.late?'late':''}"><div><strong>${esc(r.t.plate)}</strong> ${r.own?'':badge('Subcontractor','amber')}<small>${esc(r.driver?.name||'no driver')} · trailer ${esc(r.t.trailer||'—')}</small></div><div><span class="suggest-km" data-suggest-km="${r.t.id}">≈ ${km(Math.round(r.km))} empty</span><small>from ${esc(r.from.city)} · free ${r.ready<=Date.now()+60000?'now':formatDate(dispatchStamp(r.ready))}</small></div><div><span class="${r.late?'late-text':''}">${r.late?'⚠ arrives ':'✓ can be there '}${formatDate(dispatchStamp(r.arrive))}</span>${r.next?`<small>next booking ${esc(r.next.o.number)} ${formatDate(r.next.p.start)}</small>`:''}</div><button type="button" class="btn small primary" data-action="use-tractor" data-id="${r.t.id}" data-driver="${r.driver?.id||''}">Use</button></div>`).join('')||'<p class="subtitle">No tractor with a known position.</p>'}<small class="subtitle">Ranked by empty km for tractors that arrive in time, then by arrival. Km are straight line × 1.25; the top 3 are being checked with HERE.</small></div>`;
  // Exact truck road km for the first three (HERE), when configured.
  const target=getLocation(e.loading_id.value);if(state.here_configured)for(const r of shown.slice(0,3))api('/api/road-km',{truck_id:r.t.id,from_lat:r.from.lat,from_lon:r.from.lon,to_lat:target.lat,to_lon:target.lon}).then(v=>{const el=box.querySelector(`[data-suggest-km="${r.t.id}"]`);if(el)el.textContent=`${km(v.distance_km)} empty · ${hours(v.driving_hours)}`;}).catch(()=>{});}

// ---------------------------------------------------------------- Who can do a route (Daily planning)
// Loading + unloading + day: the tractors that did it before (Witruck history and the app's orders, /api/route-trucks),
// with where each one is that day and the empty km to the loading. "Create order" opens the order form filled in.
let routeFinderAsk=null;
function routeFinder(){const a=routeFinderAsk||{from:'',to:'',day:selectedDay};
  showModal('Who can do a route',`<form id="route-finder" class="form-grid">${locationPicker('Loading place','rf_from',a.from)}${locationPicker('Unloading place','rf_to',a.to)}
  <div class="field"><label for="rf-day">Loading day</label><input id="rf-day" name="rf_day" type="date" value="${esc(a.day)}" required></div>
  <div class="form-actions span-2"><button class="btn primary" type="submit">🔎 Find tractors</button></div></form><div id="rf-result"></div>`,'DAILY PLANNING');
  if(a.from&&a.to)routeFinderRun();}
// Only the unloading place (and the day): opens "Next loads" there, the saved routes loading nearby and the companies to call.
let placeLoadAsk=null;
function placeLoadFinder(){const a=placeLoadAsk||{to:'',day:selectedDay};
  showModal('Next load after an unloading',`<form id="place-load-finder" class="form-grid">${locationPicker('Unloading place','pl_to',a.to)}
  <div class="field"><label for="pl-day">Unloading day</label><input id="pl-day" name="pl_day" type="date" value="${esc(a.day)}" required></div>
  <div class="form-actions span-2"><button class="btn primary" type="submit">📞 Who to contact</button></div></form>`,'DAILY PLANNING');}
async function placeLoadRun(){const form=$('#place-load-finder');if(!form)return;const e=form.elements,to=Number(e.pl_to.value)||'',day=e.pl_day.value||selectedDay;
  if(!to){toast('Choose the unloading place.',true);return;}placeLoadAsk={to,day};const dest=getLocation(to);nextLoadsSearch='';
  await openNearby({location_id:to,context:`Next load after unloading at ${dest?.company||''} · ${formatDay(day)}`,radius_km:0,include_all:false,truck_id:null,driver_id:null,from:dispatchStamp(dispatchInputInstant(day+'T14:00')),back:'place'});}
async function routeFinderRun(){const form=$('#route-finder'),box=$('#rf-result');if(!form||!box)return;const e=form.elements;
  const ask={from:Number(e.rf_from.value)||'',to:Number(e.rf_to.value)||'',day:e.rf_day.value||selectedDay};routeFinderAsk=ask;
  if(!ask.from||!ask.to){box.innerHTML=notice('Choose the loading and the unloading place.',true);return;}
  box.innerHTML='<p class="subtitle">Looking in the history…</p>';let d;
  try{d=await api('/api/route-trucks',{from_id:ask.from,to_id:ask.to});}catch(error){box.innerHTML=notice(esc(error.message),true);return;}
  if(routeFinderAsk!==ask)return;const target=getLocation(ask.from),dest=getLocation(ask.to),at=dispatchInputInstant(ask.day+'T18:00'),now=Date.now(),loaded=pointKm(target,dest)==null?null:pointKm(target,dest)*1.25;
  const rows=d.trucks.map(h=>{const t=state.trucks.find(x=>x.id===h.truck_id&&x.active&&!x.archived_at);if(!t)return {h};
    const w=tractorAt(t,at),air=w.place&&w.place.lat!=null&&target?.lat!=null?pointKm(w.place,target)*1.25:null,ready=Math.max(w.free??now,now),arrive=air==null?null:ready+air/65*3600000;
    const loadAt=arrive==null?null:Math.max(arrive,dispatchInputInstant(ask.day+'T08:00')),empty=loadAt==null||loaded==null?null:loadAt+(2+loaded/65+2)*3600000;
    return {h,t,w,km:air,ready,late:arrive!=null&&arrive>at,driver:state.drivers.find(x=>x.id===w.driverId),empty};});
  const rank=r=>!r.t?2:r.late||r.km==null?1:0;
  rows.sort((x,y)=>rank(x)-rank(y)||y.h.route-x.h.route||(y.h.loading+y.h.unloading)-(x.h.loading+x.h.unloading)||(x.km??1e9)-(y.km??1e9));
  const place=id=>esc(placeLabel(getLocation(id))||'');
  box.innerHTML=!rows.length?notice(`No tractor in the last ${d.days} days loaded at ${place(ask.from)} or unloaded at ${place(ask.to)}. Use ＋ New order and ✨ Suggest the closest tractor.`,true):
  `<div class="inline-actions"><button type="button" class="btn small" data-action="nearby" data-id="${ask.to}" data-context="${esc(`Next load after unloading at ${dest?.company||''}`)}" title="Saved routes that load near the unloading, and the companies there to call">📞 Next load near ${esc(dest?.city||'the unloading')}</button></div>
<p class="subtitle"><strong>${place(ask.from)} → ${place(ask.to)}</strong> · ${d.route_trips} trip${d.route_trips===1?'':'s'} on this exact route in the last ${d.days} days. First the tractors free on ${esc(formatDay(ask.day))}, then by trips on the route.</p>
  <div class="table-wrap"><table class="bill-table"><thead><tr><th>Tractor</th><th>Done before</th><th>On ${esc(formatDay(ask.day))}</th><th></th></tr></thead><tbody>
  ${rows.map(r=>`<tr${rank(r)?' class="cancelled"':''}><td><strong>${esc(r.t?.plate||r.h.plate)}</strong> ${r.h.own?'':badge('Partner','amber')}<small>${esc(r.driver?.name||r.h.driver||'')}</small></td>
  <td><strong>${r.h.route}× this route</strong>${r.h.last?`<small>last ${esc(formatDay(r.h.last))}</small>`:''}<small>${r.h.loading}× only this loading · ${r.h.unloading}× only this unloading</small></td>
  <td>${!r.t?'<small>Not in Tractors</small>':r.km==null?'<small>Position not known</small>':`${r.late?'⚠ busy':'✓ free'} ${r.ready<=now+60000?'now':formatDate(dispatchStamp(r.ready))}<small>≈ ${km(Math.round(r.km))} empty from ${esc(r.w.place.city||'')}</small>${r.w.next?`<small>next ${esc(r.w.next.o.number)} ${formatDate(r.w.next.p.start)}</small>`:''}`}</td>
  <td class="bill-actions">${r.t?`<button type="button" class="btn small primary" data-action="route-order" data-id="${r.t.id}">Create order</button><button type="button" class="btn small" data-action="nearby" data-id="${ask.to}" data-truck="${r.t.id}" data-driver="${r.driver?.id||''}" data-from="${r.empty?esc(dispatchStamp(r.empty)):''}" data-context="${esc(`${r.t.plate} · ${r.driver?.name||''} · after unloading at ${dest?.company||''}${r.empty?' ≈ '+formatDate(dispatchStamp(r.empty)):''}`)}" title="Who to call for the next load after this unloading">📞 Next load</button>`:''}</td></tr>`).join('')}</tbody></table></div>
  <small class="subtitle">History: Witruck and the app's orders, last ${d.days} days. Empty km are straight line × 1.25.</small>`;}
function routeFinderOrder(truckId){const t=state.trucks.find(x=>x.id===Number(truckId)),a=routeFinderAsk;if(!t||!a)return;
  openOrder({...truckDayDraft(t,a.day),loading_id:a.from,unloading_id:a.to});}

// ---------------------------------------------------------------- Driver link opened
// The order's link (or a tractor-change driver's link): when the driver opened it.
function linkOpen(token){return token?(state.link_opens||{})[token]||null:null;}
function linkStatusHtml(o,part){const token=part&&part.first>1?orderStops(o).find(s=>s.seq===part.first)?.driver_token:o.driver_token;if(!token)return '<span class="link-status none" title="The WhatsApp message with the link was not prepared yet">✉ not sent</span>';const open=linkOpen(token);return open?`<span class="link-status opened" title="Opened ${open.views}× · last ${formatDate(open.last_at)}">👁 opened ${formatDate(open.first_at)}</span>`:'<span class="link-status waiting" title="The link was prepared but the driver has not opened it yet">✉ sent · not opened</span>';}
