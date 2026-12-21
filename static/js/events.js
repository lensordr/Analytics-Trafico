'use strict';
// Event handlers (click, submit, change, input), auto-refresh and start-up. Load last.
// Click anywhere on a journey card (Daily planning) to open the journey details; links, fields and selected text keep working.
function openCardJourney(event){const card=event.target.closest('.journey-row[data-order-id],.trailer-load[data-order-id],.today-row[data-order-id]');if(!card||event.target.closest('a,input,select,textarea,label,summary,details'))return;if(String(window.getSelection?.()||'').trim())return;orderDetail(card.dataset.orderId);}
document.addEventListener('click',async event=>{const nav=event.target.closest('[data-view]');if(nav){navigate(nav.dataset.view);return;}const button=event.target.closest('[data-action]');if(!button){openCardJourney(event);return;}const action=button.dataset.action,id=button.dataset.id;const form=button.closest('form');try{
  if(action==='close'){$('#modal').close();return;}
  if(action.startsWith('go-')){navigate(action.slice(3));return;}
  if(action==='new-material'){openMaterial();return;}
  if(action==='new-tariff'){openTariff();return;}
  if(action==='clear-tariff-filters'){Object.assign(tariffFilters,{client:'',kind:'',from:'',to:'',q:'',inactive:false});render();return;}
  if(action==='edit-tariff'){openTariff(id);return;}
  if(action==='duplicate-tariff'){const t=(state.tariffs||[]).find(x=>x.id===Number(id));if(t)openTariff(null,{...t,id:'',price_date:'',copy:true});return;}
  if(action==='delete-tariff'){const t=(state.tariffs||[]).find(x=>x.id===Number(id));if(!t||!window.confirm(`Delete this tariff of ${companyName(t.client_id)}? Orders that used it keep their price.`))return;button.disabled=true;const result=await api('/api/tariff-delete',{id:t.id});await refresh();toast(result.message);return;}
  if(action==='use-client-route'){const t=(state.tariffs||[]).find(x=>x.id===Number(id));if(t&&form)useClientRoute(form,t);return;}
  if(action==='use-tariff'){const t=(state.tariffs||[]).find(x=>x.id===Number(id));if(t)applyTariff(form,t);return;}
  if(action==='new-tariff-route'){const draft=orderData(form);openTariff(null,{from_id:draft.loading_id,to_id:draft.unloading_id,client_id:draft.client_id,via:JSON.stringify(formVia(form))});$('#tariff-form')._returnTo=draft;return;}
  if(action==='edit-material'){openMaterial(id);return;}
  if(action==='delete-material'){const m=(state.materials||[]).find(x=>x.id===Number(id));if(!m||!window.confirm(`Delete ${materialLabel(m)}? Orders that used it keep the name as text.`))return;button.disabled=true;const result=await api('/api/material-delete',{id:m.id});await refresh();toast(result.message);return;}
  if(action==='new-itv'){openItv();return;}
  if(action==='edit-itv'){openItv(id);return;}
  if(action==='delete-itv'){const v=(state.itv||[]).find(x=>x.id===Number(id));if(!v||!window.confirm(`Remove ${v.plate} from the ITV list?`))return;button.disabled=true;const result=await api('/api/itv-delete',{id:v.id});await refresh();toast(result.message);return;}
  if(action==='confirm-itv-import'){if(!itvImportFile)return;button.disabled=true;const result=await api('/api/itv-import',{file:itvImportFile,confirm:true});itvImportFile=null;$('#modal').close();await refresh();toast(result.message);return;}
  if(action==='nearby'){nextLoadsSearch='';const b=button.dataset;await openNearby({location_id:Number(id),context:b.context||'',radius_km:0,include_all:false,truck_id:b.truck?Number(b.truck):null,driver_id:b.driver?Number(b.driver):null,from:b.from||null,back:button.closest('#rf-result')?'route':null});return;}
  if(action==='nearby-tab'){await openNearby({...nearbyQuery,tab:button.dataset.tab});return;}
  // A load that is not a saved route: a new order for this truck from its free time; new places are added from the order form.
  if(action==='next-load-new'){const q=nearbyQuery||{};$('#modal').close();openOrder({truck_id:q.truck_id||'',driver_id:q.driver_id||'',pickup_at:q.from||undefined});return;}
  if(action==='next-load-order'){const r=nextLoadsData?.routes[Number(button.dataset.index)];if(!r)return;const t=r.tariff,q=nearbyQuery||{};$('#modal').close();openOrder({loading_id:t.from_id,unloading_id:t.to_id,via:tariffVia(t),client_id:t.client_id,tariff_id:t.id,rate_basis:t.basis,rate:t.rate,truck_id:q.truck_id||'',driver_id:q.driver_id||'',pickup_at:r.load_at||q.from||undefined});return;}
  if(action==='log-contact'){const slot=document.querySelector(`#modal [data-contact-slot="${id}"]`);if(slot){slot.innerHTML=contactForm(id);slot.querySelector('select').focus();return;}const p=getLocation(id);showModal('Log contact · '+(p?.company||''),`<p class="subtitle">${esc(placeLabel(p))}</p>${contactLines(p)}${contactForm(id)}`,'SAVED LOCATIONS / CONTACT');return;}
  if(action==='cancel-contact'){const slot=button.closest('[data-contact-slot]');if(slot)slot.innerHTML='';else $('#modal').close();return;}
  if(action==='edit-location'&&nearbyQuery&&button.closest('#nearby-results')){openMaster('locations',id,{nearby:nearbyQuery});return;}
  if(action==='new-order'){openOrder();return;}
  if(action==='service-done'){serviceDoneModal(id);return;}
  if(action==='km-truck'){kmTruckModal(id);return;}
  if(action==='km-edit'){kmEditing=true;render();$('#km-form input[name^=odo_]')?.focus();return;}
  if(action==='km-cancel'){kmEditing=false;render();return;}
  if(action==='print-page'){window.print();return;}
  const masterActions={'new-trailer':['trailers',null],'edit-trailer':['trailers',id],'new-driver':['drivers',null],'new-truck':['trucks',null],'new-location':['locations',null],'edit-driver':['drivers',id],'edit-truck':['trucks',id],'edit-location':['locations',id]};
  if(masterActions[action]){openMaster(...masterActions[action]);return;}
  if(action==='archive-master'){openArchive(button.dataset.type,id);return;}
  if(action==='restore-master'){const type=button.dataset.type,record=state[type].find(x=>x.id===Number(id));if(!record||!window.confirm(`Restore ${record.plate}? It becomes active again in planning.`))return;button.disabled=true;const result=await api('/api/restore',{kind:type,id:record.id});await refresh();toast(`${result.restored} restored.`);return;}
  if(action==='prev-day'||action==='next-day'){selectedDay=addDays(selectedDay,(action==='next-day'?1:-1));render();return;}
  if(action==='today'){selectedDay=dayOf(state.now);render();return;}
  if(action==='clear-filters'){for(const key of Object.keys(filters))filters[key]='';render();return;}
  if(action==='order-detail'){orderDetail(id);return;}
  if(action==='edit-order-data'){openOrderData(id);return;}
  if(action==='plan-select'){plannerSel=Number(id);for(const el of document.querySelectorAll('.pt-trip'))el.classList.toggle('sel',el.dataset.id===id);const side=$('.pt-side');if(side)side.innerHTML=plannerSide();return;}
  if(action==='plan-chip'){plannerChip=id;render();return;}
  if(action==='plan-tab'){plannerTab=id;render();return;}
  if(action==='plan-alerts'||action==='plan-todo'){const box=$(action==='plan-todo'?'#pt-todo':'#pt-alerts');if(box)box.hidden=!box.hidden;return;}
  if(action==='plan-cancel'){const o=state.orders.find(x=>x.id===Number(id));if(!o||!window.confirm(`Cancel ${o.number} (${o.plate})? It will stay in history.`))return;await api('/api/order-status',{id:Number(id),status:'Cancelled'});if(plannerSel===Number(id))plannerSel=null;await refresh();toast(`${o.number} cancelled.`);return;}
  if(action==='plan-slot'){planSlot(button,event.clientX);return;}
  if(action==='move-order'){button.disabled=true;const result=await api('/api/order-move',{order_id:Number(id),minutes:Number(button.dataset.minutes)});plannerSel=Number(id);await refresh();toast(result.message+(result.warning?' '+result.warning:''),!!result.warning);return;}
  if(action==='plan-truck'){const t=state.trucks.find(x=>x.id===Number(id));openOrder({truck_id:t.id,driver_id:t.driver_id,trailer_id:t.trailer_id,loading_id:t.location_id||'',pickup_at:selectedDay+'T08:00'});return;}
  if(action==='oc-go'){ocGo(id);return;}
  if(action==='open-deca'){const fromCard=!!button.closest('#modal');openDeca(id);if(fromCard)modalBack(id);return;}
  if(action==='map-marker'){mapMarkerClick(button.dataset.marker);return;}
  if(action==='map-focus'){focusTruck(id);return;}
  if(action==='map-unselect'){mapSelected=null;mapGroup=null;renderMapSide();drawFleetMap();return;}
  if(action==='map-exact'){await exactKm(closestAssemblies()||[]);return;}
  if(action==='map-order'){const r=(closestAssemblies()||[]).find(x=>x.t.id===Number(id));if(!r)return;const t=mapTarget();openOrder({truck_id:r.t.id,driver_id:r.driver?.id||r.t.driver_id,trailer_id:r.t.trailer_id||'',loading_id:t?.id||'',pickup_at:dispatchStamp(Math.max(r.arrive,mapSearch.at?Date.parse(mapSearch.at):0))});return;}
  if(action==='route-finder'){routeFinder();return;}
  if(action==='place-load-finder'){placeLoadFinder();return;}
  if(action==='route-order'){routeFinderOrder(id);return;}
  if(action==='suggest-tractor'){renderTractorSuggestions(form);return;}
  if(action==='close-suggest'){$('#tractor-suggest').innerHTML='';return;}
  if(action==='use-tractor'){setSearchSelectValue(form,'truck_id',id);form.elements.truck_id.dispatchEvent(new Event('change',{bubbles:true}));if(button.dataset.driver)form.elements.driver_id.value=button.dataset.driver;$('#tractor-suggest').innerHTML='';toast('Tractor chosen. Check the trailer and press Check times.');return;}
  if(action==='nav-requests'){view='requests';requestFilter='New';render();return;}
  if(action==='clients-sort'){clientsSort=id;render();return;}
  if(action==='client-routes'){Object.assign(tariffFilters,{client:String(id),kind:'',from:'',to:'',q:'',inactive:false});navigate('tariffs');return;}
  if(action==='client-new-route'){openTariff(null,{client_id:Number(id)});return;}
  if(action==='new-client'){openMaster('locations',null,{prefill:{kind:'Client'},newClient:true});return;}
  if(action==='client-copy'){await copyClientLink(id);return;}
  if(action==='client-wa'){await sendClientWhatsapp(id);return;}
  if(action==='witruck-import'){witruckImportModal();return;}
  if(action==='lane-order'){openLaneOrder(button.dataset.index);return;}
  if(action==='client-offer'){await sendClientWhatsapp(id,nextLoadOffer());return;}
  if(action==='name-fixes'){await openNameFixes();return;}
  if(action==='name-fixes-apply'){await applyNameFixes(button);return;}
  if(action==='req-filter'){requestFilter=id;render();return;}
  if(action==='req-order'){openRequestOrder(id);return;}
  if(action==='req-place'){openRequestPlace(id,button.dataset.side);return;}
  if(action==='req-tariff'){const r=loadRequests().find(x=>x.id===Number(id));if(r)openTariff(null,{from_id:r.from_id,to_id:r.to_id,client_id:r.client_id});return;}
  if(action==='req-status'){await api('/api/load-request',{id:Number(id),status:button.dataset.status});await refresh();toast(button.dataset.status==='New'?'Request open again.':'Request marked as planned.');return;}
  if(action==='req-reject'){const r=loadRequests().find(x=>x.id===Number(id));const reason=prompt('Why can we not do it? The client sees this reason on their page (optional).','');if(reason===null)return;await api('/api/load-request',{id:Number(id),status:'Rejected',reason});await refresh();const href=r&&requestReplyHref(r,'no',reason.trim());if(href&&confirm('Rejected. Tell the client on WhatsApp too?'))window.open(href,'_blank','noopener');else toast('Request rejected.');return;}
  if(action==='client-link'){await openClientLink(id);return;}
  if(action==='client-link-renew'){if(!confirm('Make a new link? The old one stops working at once.'))return;await openClientLink(id,true);toast('New link ready. Send it to the client.');return;}
  if(action==='client-link-revoke'){if(!confirm('Stop this link? The client can no longer send requests until you make a new one.'))return;await api('/api/client-link-revoke',{client_id:Number(id)});$('#modal').close();await refresh();toast('Link stopped.');return;}
  if(action==='copy-client-link'){const input=$('#client-link-url');try{await navigator.clipboard.writeText(input.value);toast('Link copied.');}catch{input.select();toast('Select and copy the link.');}return;}
  if(action==='geo-run'){runGeocoding().catch(error=>toast(error.message,true));return;}
  if(action==='geo-stop'){if(geoRun)geoRun.running=false;return;}
  if(action==='geo-accept'||action==='geo-accept-all'){const list=action==='geo-accept'?[geoRun.review[Number(button.dataset.index)]]:[...geoRun.review];button.disabled=true;for(const r of list){await saveCoordinates(r.p,r.m);geoRun.review.splice(geoRun.review.indexOf(r),1);geoRun.saved++;}await refresh();toast(`${list.length} ${list.length===1?'position':'positions'} saved.`);return;}
  if(action==='waiting-trailer-order'){openOrder({trailer_id:Number(id)});return;}
  if(action==='open-whatsapp'){const fromCard=!!button.closest('#modal');await openWhatsapp(id,button.dataset.part||1);if(fromCard)modalBack(id);return;}
  if(action==='park-trailer'){const box=button.closest('.park-edit'),when=box.querySelector('[data-park-time]')?.value;button.disabled=true;
    try{const result=await api('/api/order-park',{order_id:Number(id),seq:Number(button.dataset.seq),location_id:box.querySelector('[data-search-select^="park_place_"] [data-search-hidden]').value||null,done_at:when||null});await refresh();orderDetail(id);toast(result.message);}
    finally{button.disabled=false;}return;}
  if(action==='relay-picked-up'){const at=button.parentElement.querySelector('[data-relay-picked]')?.value;button.disabled=true;
    try{const result=await api('/api/relay-picked-up',{order_id:Number(id),seq:Number(button.dataset.seq),at:at||null});await refresh();orderDetail(id);toast(result.message);}finally{button.disabled=false;}return;}
  if(action==='assign-tractor'){const box=button.closest('.relay-edit'),seq=Number(button.dataset.seq);const result=await api('/api/assign-tractor',{order_id:Number(id),seq,truck_id:box.querySelector('[data-search-select^="relay_truck_"] [data-search-hidden]').value||null,driver_id:box.querySelector('[data-relay-driver]').value||null,pickup_at:box.querySelector('[data-relay-pickup]')?.value||null});await refresh();if(button.dataset.back)$('#modal').close();else orderDetail(id);toast(result.message+(result.warning?' ⚠ '+result.warning:''),!!result.warning);return;}
  if(action==='carrier-edit'){openCarrier(button.dataset.name);return;}
  if(action==='carrier-delete'){if(!window.confirm('Remove the saved company data? The drivers keep their carrier name.'))return;const result=await api('/api/carrier-delete',{id:Number(id)});$('#modal').close();await refresh();toast(result.message);return;}
  if(action==='parked-assign'){parkedAssign(id,button.dataset.seq);return;}
  if(action==='parked-hitch'){parkedHitch(id);return;}
  if(action==='hitch-trailer'){const truck=button.closest('.hitch-edit').querySelector('[data-search-select="hitch_truck"] [data-search-hidden]')?.value;if(!truck){toast('Choose the tractor.',true);return;}const result=await api('/api/hitch-trailer',{trailer_id:Number(id),truck_id:Number(truck)});await refresh();$('#modal').close();render();toast(result.message);return;}
  if(action==='park-truck-trailer'){const k=state.trucks.find(x=>x.id===Number(id)),base=homeBase();if(!k||!confirm(`Park ${k.trailer||'the trailer'} of ${k.plate} at ${base?.company||'the base'}?`))return;const result=await api('/api/park-truck-trailer',{truck_id:k.id,location_id:base?.id||null});await refresh();render();toast(result.message);return;}
  if(action==='parked-clear'){parkedDay='';parkedBy='';render();return;}
  if(action==='relay-take'){const f=button.closest('form'),r=f?._relay;if(!r)return;const truck=f.elements.truck_id.value;if(!truck)throw new Error('Choose the tractor first.');
    const at=f.elements.pickup_at?.value||'',pickup=at&&dispatchInputInstant(at)>=Date.parse(r.left)?at:null;
    const result=await api('/api/assign-tractor',{order_id:r.order_id,seq:r.seq,truck_id:Number(truck),driver_id:f.elements.driver_id.value||null,pickup_at:pickup});$('#modal').close();await refresh();toast(result.message+(result.warning?' ⚠ '+result.warning:''),!!result.warning);return;}
  if(action==='copy-wa'){const text=form.elements.text.value;try{await navigator.clipboard.writeText(text);toast('Message copied.');}catch{form.elements.text.select();toast('Select all and copy (Ctrl+C).',true);}return;}
  if(action==='edit-order'){const o=state.orders.find(x=>x.id===Number(id)),stops=orderStops(o),last=stops[stops.length-1],planned=s=>{const p=o.plan?.stops?.[s.seq-1];return !s.day_only?s.planned_at:p?.estimated&&!p.day_chosen?'':dayOf(s.planned_at);};openOrder({...o,pickup_at:o.day_only?dayOf(o.pickup_at):o.pickup_at,calculated_day:planned(last)?'':dayOf(last.planned_at),clock:o.clock_input,timing:o.plan?.end_state?'rules':'manual',unloading_arrive_at:planned(last),route_mode:o.route_source==='Manual'?'manual':'here',material_id:stops[0]?.material_id||'',loading_weight_kg:stops[0]?.weight_kg??'',unloading_weight_kg:last.weight_kg??'',via:stops.slice(1,-1).map(s=>({...s,arrive_at:planned(s)})),distance_km:last.leg_km??o.distance_km,driving_hours:last.leg_hours??o.driving_hours});return;}
  if(action==='add-via'){if(button.dataset.kind==='Tractor change'&&form?.elements.timing&&form.elements.timing.value!=='manual'){form.elements.timing.value='manual';toast('Arrival times set to “I enter them”: each tractor has its own driver.');}$('#via-stops').insertAdjacentHTML('beforeend',viaRow({kind:button.dataset.kind}));syncTiming();$('#order-preview').innerHTML='';$('#via-stops').lastElementChild.querySelector('select').focus();return;}
  if(action==='remove-via'){button.closest('[data-via]').remove();$('#order-preview').innerHTML='';if($('#order-form'))syncTariffBox($('#order-form'));return;}
  if(action==='add-tariff-via'){$('#tariff-via').insertAdjacentHTML('beforeend',tariffViaRow({kind:button.dataset.kind}));return;}
  if(action==='remove-tariff-via'){button.closest('[data-tariff-via]').remove();return;}
  if(action==='confirm-stop'||action==='undo-stop'){const done=action==='confirm-stop',o=state.orders.find(x=>x.id===Number(id)),stop=orderStops(o).find(s=>s.seq===Number(button.dataset.seq));if(!done&&!window.confirm(`Undo the confirmation of ${stopKindLabel(o,stop).toLowerCase()} in ${getLocation(stop.location_id)?.city}?`))return;const today=dayOf(dispatchStamp(Date.now())),day=button.parentElement.querySelector('[data-stop-time]')?.value||today,when=day===today?'':day;if(done&&dayOf(stop.planned_at)>day&&!window.confirm(`${stopKindLabel(o,stop)} in ${getLocation(stop.location_id)?.city} is planned for ${stopDate(stop)}, after the day you confirm (${formatDay(day)}). Confirm it as done anyway?`))return;button.disabled=true;const inDetail=$('#modal').open&&!!button.closest('#modal');const result=await api('/api/stop-status',{order_id:o.id,seq:stop.seq,done,...(done&&when?{done_at:when}:{}),...(done?{check_trailer:1}:{})});if(result.ask){button.disabled=false;askTrailer(o,stop.seq,result.ask,when);return;}await refresh();if(inDetail)orderDetail(o.id);toast(result.message+(result.status==='Completed'?` ${o.number} is completed; the truck is free from the confirmed time.`:'')+(result.warning?' '+result.warning:''),!!result.warning);return;}
  if(action==='complete-order'||action==='complete-trailer'){button.disabled=true;await completeOrder(id,action==='complete-trailer');return;}
  if(action==='change-trailer'){openTrailerChange(id,button.dataset.question||'');return;}
  if(action==='confirm-trailer'){button.disabled=true;const when=button.dataset.when,result=await api('/api/stop-status',{order_id:Number(id),seq:Number(button.dataset.seq),done:true,...(when?{done_at:when}:{})});await refresh();orderDetail(id);toast(result.message+(result.warning?' '+result.warning:''),!!result.warning);return;}
  if(action==='update-eta'){const when=button.parentElement.querySelector('[data-eta-time]')?.value;if(!when)throw new Error('Choose the new day.');button.disabled=true;const result=await api('/api/stop-eta',{order_id:Number(id),seq:Number(button.dataset.seq),planned_at:when,fixed:when.length>10});await refresh();orderDetail(Number(id));toast(result.message+(result.warning?' '+result.warning:''));return;}
  if(action==='print-order'){window.print();return;}
  if(action==='reload-order'){const o=state.orders.find(x=>x.id===Number(id));
    // The tractor of the row (the one that ends this part of the order), its own driver (as on the row) and the trailer
    // it has then; the next load starts where that part ends.
    const parts=orderParts(o),p=parts.find(x=>x.first===Number(button.dataset.first))||parts.at(-1),last=p===parts.at(-1),truck=state.trucks.find(t=>t.id===p.truck_id);
    const end=partStops(o,p).at(-1),until=last?o.available_at:p.end,free=until&&new Date(until)>new Date(state.now)?until:state.now;
    // Planned only by day: the next load is on the day of that unloading, whatever hour the app gave it.
    const ready=free===until&&end?.day_only&&end.status!=='Done'?dayOf(end.planned_at):free;
    const trailerId=last?finalTrailerId(o):truck?.trailer_id,trailer=(state.trailers||[]).find(t=>t.id===trailerId)?.plate||(last&&trailerId===o.trailer_id?o.trailer:'');
    openOrder({truck_id:p.truck_id||o.truck_id,driver_id:truck?.driver_id||p.driver_id||(p.first===1?o.driver_id:'')||'',trailer_id:trailerId||'',trailer,loading_id:end?.location_id||o.unloading_id,pickup_at:ready});await carryOrderClock($('#order-form'));return;}
  if(action==='back-to-tariff'){backToTariff(form._returnTo.tariff);return;}
  if(action==='tariff-place'){newTariffPlace(form,button.dataset.slot);return;}
  if(action==='quick-location'){const slot=button.dataset.slot,picker=form.querySelector(`[data-search-select="${slot}"]`),typed=picker&&!searchHidden(picker).value?picker.querySelector('.search-select-input').value.trim():'';openMaster('locations',null,{draft:orderData(form),slot,prefill:newPlace(slot,typed)});return;}
  if(action==='search-order-location'){button.disabled=true;const slot=button.dataset.slot;await searchOrderLocation(form,slot,$('#order-query-'+slot,form).value.trim());return;}
  if(action==='confirm-order-location'){button.disabled=true;await confirmOrderLocation(form,button.dataset.slot,Number(button.dataset.index));return;}
  if(action==='preview-order'){$('.form-error',form).textContent='';if(!validateSearchSelections(form))return;if(renderLoadingRestSuggestion(form)){$('#rest-suggestion').scrollIntoView({block:'nearest'});return;}button.disabled=true;if(!form.elements.loading_id.value||!form.elements.unloading_id.value)throw new Error('Choose both loading and unloading points before calculating the route.');if(!await ensureOrderCoordinates(form,true)){form.querySelector('.order-geo-box')?.scrollIntoView({block:'nearest'});return;}const data=orderData(form);const response=await api('/api/preview',data);$('#order-preview').innerHTML=previewHtml(response.plan,response.route,formAmount(form));return;}
  if(action==='carry-clock'){button.disabled=true;await carryOrderClock(form);return;}
  if(action==='apply-rest-suggestion'){const suggestion=loadingRestSuggestion(orderData(form),form._restCreditFrom);if(!suggestion)return;setDayHour(form.elements.pickup_at,suggestion.pickup_at);for(const [key,value] of Object.entries(suggestion.clock))form.elements['clock_'+key].value=Number(value).toFixed(2);form.elements.clock_confirmed.checked=false;$('#order-preview').innerHTML='';$('.form-error',form).textContent='';$('#rest-suggestion').innerHTML=notice(`Proposed loading moved to <strong>${formatDate(suggestion.pickup_at)}</strong>, after ${suggestion.rest_hours} hours of assumed uninterrupted rest. Review the appointment and confirm actual rest with the driver before saving.`);$('#clock-message').textContent='Daily driving and duty reset after assumed qualifying rest; calendar-week driving totals are preserved.';return;}
  if(action==='cancel-order'){if(!window.confirm('Cancel this loading order? It will stay in history.'))return;await api('/api/order-status',{id:Number(id),status:'Cancelled'});$('#modal').close();await refresh();toast('Order cancelled.');return;}
  if(action==='geocode'){button.disabled=true;const values=formObject(form);const query=[values.address,values.postal_code,values.city,values.country].filter(Boolean).join(', ');const response=await api('/api/geocode',{query});const container=$('#geocode-results');container._matches=response.matches;container.innerHTML=response.matches.length?'<p class="subtitle">Confirm the correct address:</p>'+response.matches.map((m,i)=>`<button type="button" class="geo-option" data-action="choose-geocode" data-index="${i}">${esc(m.label)}<br>${m.lat}, ${m.lon} · ${esc(m.result_type)}</button>`).join(''):notice('No address matches. Refine the address or enter verified coordinates.',true);return;}
  if(action==='choose-geocode'){const selected=$('#geocode-results')._matches[Number(button.dataset.index)];form.elements.lat.value=selected.lat;form.elements.lon.value=selected.lon;form.elements.geo_label.value=selected.label;$('#geocode-results').innerHTML=notice('Selected: '+esc(selected.label));return;}
}catch(error){showError(form||$('#modal-content'),error);}finally{button.disabled=false;}});

function fillClock(response){const form=$('#order-form');for(const [key,value] of Object.entries(response.clock))form.elements['clock_'+key].value=Number(value).toFixed(2);$('#clock-message').textContent=response.message;$('details',form).open=true;$('#order-preview').innerHTML='';form._restCreditFrom=null;form._plannedClock=false;renderLoadingRestSuggestion(form);}
document.addEventListener('submit',async event=>{event.preventDefault();const form=event.target;if(!validateSearchSelections(form))return;const button=$('[type=submit]',form);if(button)button.disabled=true;const error=$('.form-error',form);if(error)error.textContent='';try{
  if(form.getAttribute('id')==='master-form'){const data=formObject(form),returnTo=form._returnTo;if(data.id)data.id=Number(data.id);if(returnTo?.tariff&&!data.company?.trim())data.company=data.city;const result=await api('/api/'+form.dataset.type,data);if(returnTo?.request)await api('/api/request-place',{...returnTo.request,location_id:result.id});$('#modal').close();await refresh();if(returnTo?.request){render();toast('Place saved and set on the request.');return;}if(returnTo?.tariff){backToTariff(returnTo.tariff,result.id);toast('Place saved and chosen in the tariff. Save the tariff too.');return;}if(returnTo?.newClient){openTariff(null,{client_id:result.id});toast('Client saved. Add its first route: it shows under Clients once it has one.');return;}if(returnTo?.nearby)await openNearby(returnTo.nearby);else if(returnTo)openOrder({...returnTo.draft,[returnTo.slot]:result.id});toast('Saved successfully.'+(result.warning?' ⚠ '+result.warning:''),!!result.warning);}
  if(form.getAttribute('id')==='route-finder')await routeFinderRun();
  if(form.getAttribute('id')==='place-load-finder')await placeLoadRun();
  if(form.getAttribute('id')==='trailer-form')await saveTrailerChange(form);
  if(form.getAttribute('id')==='order-data-form')await saveOrderData(form);
  if(form.getAttribute('id')==='observations-form')await saveObservations(form);
  if(form.getAttribute('id')==='workshop-form')await saveWorkshopJob(form);
  if(form.getAttribute('id')==='ws-review-form')await saveWorkshopReview(form);
  if(form.getAttribute('id')==='carrier-form'){const data=formObject(form);if(data.id)data.id=Number(data.id);else delete data.id;await api('/api/carriers',data);$('#modal').close();await refresh();toast('Company data saved.');}
  if(form.getAttribute('id')==='settings-form'){await api('/api/settings',formObject(form));await refresh();toast('Settings saved.');}
  if(form.getAttribute('id')==='deca-form'){const data=formObject(form);data.order_id=Number(data.order_id);data.loads=Object.keys(data).filter(k=>k.startsWith('deca_kg_')).map(k=>{const seq=Number(k.slice(8));return {seq,material_id:data['deca_mat_'+seq]||null,weight_kg:data[k]};});for(const k of Object.keys(data))if(/^deca_(mat|kg)_/.test(k))delete data[k];const result=await api('/api/deca',data);await refresh();$('#deca-result',form).innerHTML=notice(`<strong>DeCA ready.</strong> Identificador ${esc(result.id)}<br><a class="btn primary" href="${esc(result.url)}" target="_blank" rel="noopener">Open PDF ↗</a> <a class="btn" href="${esc(result.url)}" download>Download</a>`);$('[type=submit]',form).textContent='Update & open PDF';}
  if(form.getAttribute('id')==='material-form'){const data=formObject(form);data.active=!!form.elements.active.checked;if(data.id)data.id=Number(data.id);else delete data.id;await api('/api/materials',data);$('#modal').close();await refresh();toast('Material saved.');}
  if(form.getAttribute('id')==='tariff-form'){const data=formObject(form);for(const key of Object.keys(data))if(key.startsWith('tvia_'))delete data[key];data.via=tariffFormVia(form);data.active=!!form.elements.active.checked;if(data.id)data.id=Number(data.id);else delete data.id;const returnTo=form._returnTo;const saved=await api('/api/tariffs',data);$('#modal').close();await refresh();if(returnTo)openOrder({...returnTo,tariff_id:'',rate:''});toast('Tariff saved.'+(saved&&saved.warning?' ⚠ '+saved.warning:''),!!(saved&&saved.warning));}
  if(form.getAttribute('id')==='service-form'){await saveServiceDone(form);}
  if(form.getAttribute('id')==='km-form'){await saveKmList(form);}
  if(form.getAttribute('id')==='km-truck-form'){await saveKmTruck(form);}
  if(form.getAttribute('id')==='itv-form'){const data=formObject(form);if(data.id)data.id=Number(data.id);else delete data.id;await api('/api/itv',data);$('#modal').close();await refresh();toast('ITV saved.');}
  if(form.classList.contains('contact-form')){const data=formObject(form),inNearby=!!form.closest('#nearby-results');const result=await api('/api/location-contact',{location_id:Number(form.dataset.location),result:data.result,note:data.note||''});await refresh();if(inNearby&&nearbyQuery)await openNearby(nearbyQuery);else $('#modal').close();toast(result.message);}
  if(form.getAttribute('id')==='order-form'){if(!form.elements.id.value&&form._relay&&!confirm('This trailer is waiting on another trip that already has the client, price and unloading. A new order bills the same load twice.\n\nUse "Take it on" instead. Create a new order anyway?'))return;if(renderLoadingRestSuggestion(form)){$('#rest-suggestion').scrollIntoView({block:'nearest'});return;}if(!await ensureOrderCoordinates(form,true)){form.querySelector('.order-geo-box')?.scrollIntoView({block:'nearest'});return;}const data=orderData(form),times=manualTiming(form)?Math.min(4,Math.max(1,Number(data.repeat)||1)):1;delete data.repeat;
    // The same trip several times in a row: each next one starts when the previous one leaves the tractor free.
    const made=[],warnings=[];let result=null,batch={...data,repeat_next:times>1};
    for(let i=0;i<times;i++){try{result=await api('/api/orders',batch);}catch(error){if(!made.length)throw error;warnings.push(`Trip ${i+1} not created: ${error.message}`);break;}
      made.push(result.id);if(result.warning)warnings.push(result.warning);if(i===times-1||!result.next_pickup_at)break;
      let next=dispatchStamp(Date.parse(result.next_pickup_at)).slice(0,16);if(next.slice(11)<'08:00')next=next.slice(0,11)+'08:00';next=workingDayTime(next);
      // A day moves by whole days, a fixed hour by the same time as the trip.
      const shift=dispatchInputInstant(next)-dispatchInputInstant(batch.pickup_at),days=Math.round((Date.parse(dayOf(next))-Date.parse(dayOf(batch.pickup_at)))/86400000),move=v=>!v?v:v.length===10?addDays(v,days):dispatchStamp(dispatchInputInstant(v)+shift);
      batch={...batch,pickup_at:move(batch.pickup_at),unloading_arrive_at:move(batch.unloading_arrive_at),via:(batch.via||[]).map(v=>({...v,arrive_at:move(v.arrive_at)})),repeat_next:i+2<times};delete batch.request_id;}
    result={...result,id:made[0],warning:warnings.join(' ')};let tariffNote='';if(data.save_tariff&&!form.elements.save_tariff.closest('[hidden]')){try{await api('/api/tariffs',{client_id:data.client_id,from_id:data.loading_id,to_id:data.unloading_id,via:formVia(form),basis:data.rate_basis,rate:data.rate,km:data.distance_km||0,reference:data.reference||'',unload_reference:data.unload_reference||''});tariffNote=' Route saved as a tariff.';}catch(error){tariffNote=' The tariff was not saved: '+error.message;}}$('#modal').close();await refresh();orderDetail(result.id);toast((made.length>1?`${made.length} trips created one after another.`:'Loading order saved. Every stop now appears in the daily planning.')+tariffNote+(result.warning?' ⚠ '+result.warning:''),!!result.warning);}
  if(form.getAttribute('id')==='archive-form'){const data=formObject(form);const result=await api('/api/archive',{kind:form.dataset.type,id:Number(form.dataset.id),reason:data.reason,note:data.note||''});$('#modal').close();await refresh();toast(`${result.archived} deleted (${data.reason}). History is kept; restore it from Show archived.`);}
}catch(error){showError(form,error);if(error.status===409)toast(error.message,true);}finally{if(button)button.disabled=false;}});
document.addEventListener('change',event=>{const input=event.target;
  if(input.id==='witruck-files'&&input.files?.length){const files=[...input.files];input.value='';importWitruckFiles(files);return;}
  if(input.id==='nf-all'){for(const c of document.querySelectorAll('.nf-row:not([hidden]) [data-nf-check]'))c.checked=input.checked;return;}
  if(input.id==='f-wa-lang'){const form=$('#wa-form');setWaLang(input.value,Number(form.dataset.driver)||0);const o=state.orders.find(x=>x.id===Number(form.dataset.order));form.elements.text.value=whatsappText(o,waLang,form.dataset.link,form.dataset.part);syncWhatsapp();return;}
  if(input.id==='itv-kind'||input.id==='itv-status'){itvFilter[input.id==='itv-kind'?'kind':'status']=input.value;render();return;}
  if(input.id==='itv-file'&&input.files?.[0]){const file=input.files[0];input.value='';(async()=>{try{if(file.size>2000000)throw new Error('The Excel file is too large (max 2 MB).');itvImportFile=await readFileBase64(file);itvImportModal(await api('/api/itv-import',{file:itvImportFile}));}catch(error){itvImportFile=null;toast(error.message,true);}})();return;}
  if(input.id==='show-archived'){showArchived=input.checked;render();return;}
  if(['nearby-radius','nearby-all','nearby-load','nearby-away'].includes(input.id)&&nearbyQuery){const all=$('#nearby-all'),load=$('#nearby-load'),away=$('#nearby-away');openNearby({...nearbyQuery,radius_km:Number($('#nearby-radius').value),...(all?{include_all:all.checked}:{}),...(load?{load_t:Number(load.value)}:{}),...(away?{weekend_away:away.checked}:{})});return;}
  if(input.id==='planning-date'&&input.value){selectedDay=input.value;render();}
  if(input.dataset.filter){filters[input.dataset.filter]=input.value;render();}
  if(input.name==='truck_id'&&input.closest('#order-form')){const truck=state.trucks.find(t=>t.id===Number(input.value));if(truck){const form=$('#order-form'),at=truckAt(truck,form.elements.pickup_at?.value);form.elements.driver_id.value=at.driver_id||'';setSearchSelectValue(form,'trailer_id',at.trailer_id);preloadFromTrailer(form,at.trailer_id);}}
  if(input.name==='loading_id'&&input.closest('#order-form')?._pickupPlace&&input.value!==input.form._pickupPlace){input.form.elements.trailer_pickup.value='';input.form._pickupPlace=null;$('#trailer-preload').innerHTML='';}
  if(input.name==='trailer_id'&&input.closest('#order-form'))preloadFromTrailer(input.closest('#order-form'),input.value);
  if(input.dataset?.mapLayer){mapLayers[input.dataset.mapLayer]=input.checked;drawFleetMap();return;}
  if(input.name==='map_loading'){mapSearch.loading_id=input.value;mapSearch.coords=null;mapSearch.exact={};const c=$('#map-coords');if(c)c.value='';renderMapSide();drawFleetMap();const t=mapTarget();if(t&&fleetMap){fleetMap.center=t;fleetMap.onmove?.();drawFleetMap();}return;}
  if(input.id==='map-at'){mapSearch.at=input.value;renderMapSide();drawFleetMap();return;}
  if(input.name==='route_mode')syncRouteMode();
  if(input.name==='timing'&&input.closest('#order-form')){if(input.value==='rules')input.form.elements.clock_confirmed.checked=true;syncTiming();}
  if(input.id==='tariff-client'){tariffFilters.client=input.value;refreshTariffList();return;}
  if(input.id==='tariff-kind'){tariffFilters.kind=input.value;refreshTariffList();return;}
  if(input.id==='tariff-inactive'){tariffFilters.inactive=input.checked;refreshTariffList();return;}
  if(input.name==='route_client'&&input.closest('#order-form')){const form=input.closest('#order-form');form._clientRoutesQuery='';renderClientRoutes(form);return;}
  if(input.name==='loading_id'&&input.closest('#order-form'))refreshUnloadingPicker(input.closest('#order-form'));
  if((['loading_id','unloading_id','client_id'].includes(input.name)||(input.name||'').startsWith('via_loc_'))&&input.closest('#order-form')){syncTariffBox(input.closest('#order-form'));loadUsualTrucks(input.closest('#order-form'));}
  if(['route_mode','loading_id','unloading_id'].includes(input.name)&&input.closest('#order-form')){const form=input.closest('#order-form');ensureOrderCoordinates(form,true).catch(error=>showError(form,error));}
  if(input.closest('#order-form')&&input.name!=='clock_confirmed'){const form=input.closest('#order-form');$('#order-preview').innerHTML='';if((input.name||'').startsWith('clock_')||input.name==='truck_id'){form._restCreditFrom=null;form._plannedClock=false;}if(['pickup_at','driver_id'].includes(input.name)&&form._plannedClock){carryOrderClock(form).catch(error=>showError(form,error));}else renderLoadingRestSuggestion(form);}
});
document.addEventListener('input',event=>{const input=event.target;if(input.id==='client-routes-search'){const form=input.closest('#order-form');form._clientRoutesQuery=input.value;renderClientRoutes(form);const el=$('#client-routes-search',form);if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}return;}if(input.closest('#km-form'))kmRowInput(input);if(input.closest('#km-truck-form'))kmTruckPreview(input.form);if(input.id==='clients-search'){clientsQuery=input.value;clearTimeout(filterTimer);filterTimer=setTimeout(()=>{render();const el=$('#clients-search');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}},200);return;}if(input.id==='nf-search'){nameFixFilter(input.value);return;}if(input.name==='coords_paste'){const form=input.form,point=parseCoordinates(input.value),out=$('#coords-paste-result');if(point){form.elements.lat.value=point.lat;form.elements.lon.value=point.lon;form.elements.geo_label.value='Google Maps coordinates';if(out)out.textContent=`✓ Latitude ${point.lat} · longitude ${point.lon}`;}else if(out)out.textContent=input.value.trim()?'Not recognised: paste the two numbers, e.g. 37.4739, -4.4749':'';return;}if(input.id==='map-coords'){const p=parseCoordinates(input.value);if(p||!input.value.trim()){mapSearch.coords=p?{lat:+p.lat,lon:+p.lon}:null;if(p)mapSearch.loading_id='';mapSearch.exact={};clearTimeout(filterTimer);filterTimer=setTimeout(()=>{renderMapSide();drawFleetMap();const c=$('#map-coords');if(c){c.focus();c.setSelectionRange(c.value.length,c.value.length);}if(p&&fleetMap){fleetMap.center=mapSearch.coords;fleetMap.onmove?.();drawFleetMap();}},300);}return;}if(input.id==='map-find'){clearTimeout(filterTimer);filterTimer=setTimeout(()=>{drawFleetMap();const q=searchNorm(input.value);if(!q)return;const hit=fleetAssemblies().find(a=>searchNorm(a.t.plate+' '+a.trailer).includes(q));if(hit)focusTruck(hit.t.id);},300);return;}if(input.id==='nearby-sort'){nextLoadsSort=input.value;renderNextLoads();return;}if(input.dataset?.nearbyFilter){const key=input.dataset.nearbyFilter;nearbyFilters[key]=input.type==='checkbox'?input.checked:input.value;clearTimeout(filterTimer);filterTimer=setTimeout(renderNearby,key==='q'?200:0);return;}if(input.id==='nearby-route-search'){nextLoadsSearch=input.value;clearTimeout(filterTimer);filterTimer=setTimeout(renderNextLoads,200);return;}if(input.dataset?.tariffFilter){tariffFilters[input.dataset.tariffFilter]=input.value;clearTimeout(filterTimer);filterTimer=setTimeout(refreshTariffList,200);return;}if(input.closest?.('#order-form')&&(['rate_basis','rate','price_eur','loading_weight_kg','unloading_weight_kg'].includes(input.name)||input.dataset.viaField==='weight_kg'))updatePricePreview(input.closest('#order-form'));if(input.dataset.filter){clearTimeout(filterTimer);const key=input.dataset.filter,value=input.value,start=input.selectionStart;filterTimer=setTimeout(()=>{filters[key]=value;render();const replacement=document.querySelector('[data-filter='+key+']');if(!replacement)return;replacement.focus();if(replacement.setSelectionRange)replacement.setSelectionRange(start,start);},250);}if(input.closest?.('#wa-form'))syncWhatsapp();if(input.id==='material-search'){const q=normName(input.value).toLowerCase();for(const row of document.querySelectorAll('[data-material-row]'))row.hidden=!!q&&!row.dataset.terms.includes(q);}if(input.id==='itv-search'){const q=input.value.toLowerCase().replace(/\s+/g,'');for(const row of document.querySelectorAll('[data-itv-row]'))row.hidden=!row.textContent.toLowerCase().replace(/\s+/g,'').includes(q);}if(input.id==='directory-search'&&view==='locations'){locationQuery=input.value;clearTimeout(filterTimer);filterTimer=setTimeout(()=>{const box=document.querySelector('.directory-cards');if(box)box.innerHTML=locationCards();},150);return;}if(input.id==='directory-search'){const query=input.value.toLowerCase();for(const card of document.querySelectorAll('.directory-card'))card.hidden=!card.textContent.toLowerCase().includes(query);}});
// "+ Add new tractor" typed in an order: open the tractor form, then return to the draft order.
// A location or client typed in an order that is not saved yet: open the location form with the name filled in,
// save it, and come back to the order with it chosen.
const newPlace=(slot,typed)=>({company:typed||'',kind:slot==='unloading_id'?'Unloading only':'Client'});
document.addEventListener('search-select-new',event=>{const tariff=event.target.closest('#tariff-form');if(tariff){newTariffPlace(tariff,event.detail.name,event.detail.value);return;}const form=event.target.closest('#order-form');if(!form)return;const {name,value}=event.detail;
  if(name==='truck_id'){openMaster('trucks',null,{draft:orderData(form),slot:'truck_id',prefill:{plate:value}});return;}
  if(['loading_id','unloading_id','client_id'].includes(name))openMaster('locations',null,{draft:orderData(form),slot:name,prefill:newPlace(name,value)});});
// Plain-text filters keep working as typed; these lists only recommend values.
suggestSources.plates=()=>[...state.trucks.map(t=>t.plate),...state.orders.map(o=>o.plate)];
suggestSources.places=()=>state.locations.flatMap(p=>[p.city,p.company,p.postal_code,placeLabel(p),...(p.alias?[p.alias]:[])]);
$('#close-modal').addEventListener('click',()=>$('#modal').close());
// A click outside the window (on the dark background) closes it, unless something was typed in a form there:
// a half-filled order is never lost by a stray click. A drag that starts inside (selecting text) does not close it.
{const modal=$('#modal');let downOutside=false;
  const outside=event=>{if(event.target!==modal)return false;const r=modal.getBoundingClientRect();return event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom;};
  modal.addEventListener('mousedown',event=>{downOutside=outside(event);});
  modal.addEventListener('input',()=>{modal._dirty=true;});
  modal.addEventListener('click',event=>{if(downOutside&&outside(event)&&!modal._dirty)modal.close();downOutside=false;});}
// Every minute: fetch the latest data so delivery alerts appear on time (not while a form is open or a field is in use).
// Live updates: every 5 s each open page asks the server whether anything was saved (a tiny answer). If so it reloads
// the data and redraws the page, so other computers see a change without refreshing. Never while a form is open,
// something is typed or a card is dragged (it is retried 5 s later). Map, Analytics, Billing and Settings only update
// their counters (they keep their own data, zoom or typing). Every minute the data is checked anyway.
let seenChanges='';
const LIVE_SKIP_VIEWS=['map','analytics','billing','settings','datacheck'];
async function liveUpdate(full=false){if(!state||document.hidden)return;let mark='';
  if(!full){try{const response=await fetch('/api/changes',{cache:'no-store'});if(!response.ok)return;const c=await response.json();mark=c.boot+':'+c.n;}catch(error){return;}if(mark===seenChanges)return;}
  if($('#modal').open||kmEditing||ptDrag||ptRowDrag||document.activeElement?.matches?.('input,select,textarea')){updateAlertCount();return;}
  try{const changed=await loadState();if(mark)seenChanges=mark;if(!changed){updateAlertCount();return;}$('#nav-count').textContent=state.orders.filter(x=>x.status==='Planned'||x.status==='In transit').length;
    if(LIVE_SKIP_VIEWS.includes(view)){updateAlertCount();updateItvCount();updateBillingCount();return;}
    const main=$('#main'),y=window.scrollY,inner=main?main.scrollTop:0;render();window.scrollTo(0,y);if(main)main.scrollTop=inner;}catch(error){}}
setInterval(()=>liveUpdate(),5000);
setInterval(()=>liveUpdate(true),60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)liveUpdate();});
// Installable app: opens from the home screen in its own window (the worker caches nothing).
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
restorePage();
refresh().then(()=>{if(view==='billing')loadBilling();}).catch(error=>{$('#main').innerHTML=empty('Could not connect to the local server',esc(error.message));toast(error.message,true);});
