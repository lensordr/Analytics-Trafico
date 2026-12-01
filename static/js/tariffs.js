'use strict';
// Tariffs tab (what each client pays per route), location pickers, and the client & price part of the order form.
const tariffBases=[['loading_t','€ per tonne · loading weight'],['unloading_t','€ per tonne · unloading weight'],['trip','€ per trip (fixed)'],['hour','€ per hour']];
const euro=v=>v==null||v===''?'—':Number(v).toLocaleString('es-ES',{style:'currency',currency:'EUR'});
const rateText=(basis,rate)=>rate==null||rate===''||!basis?'—':basis==='trip'?`${euro(rate)} / trip`:basis==='hour'?`${euro(rate)} / h`:`${euro(rate)} / t · ${basis==='loading_t'?'loading':'unloading'} weight`;
const tariffFilters={client:'',kind:'',from:'',to:'',q:'',inactive:false};
const TARIFF_ROWS=300;

// ---------------------------------------------------------------- Location pickers (searchable: there are many)
// `first`: [{id, hint}] shown at the top with a ★ (unloadings of saved routes from the chosen loading).
function locationEntries(first=[]){const top=new Map(first.map(s=>[s.id,s.hint]));const all=state.locations.map(p=>({id:p.id,label:placeLabel(p),hint:[top.has(p.id)?'★ '+top.get(p.id):'',p.alias?'alias '+p.alias:'',top.has(p.id)?'':p.address,top.has(p.id)?'':kindLabel(p.kind)].filter(Boolean).join(' · ')})).sort((a,b)=>a.label.localeCompare(b.label,'es'));
  return [...all.filter(e=>top.has(e.id)),...all.filter(e=>!top.has(e.id))];}
function locationPicker(label,name,value,settings={},first=[]){return searchSelectField(label,name,locationEntries(first),value,{empty:'Choose a location',placeholder:'Search city, company or postal code…',noResults:'No matching location. Add it with ＋ New.',...settings});}
// Unloadings of the saved routes (active tariffs) that start at this loading point.
function routeDestinations(from){const by=new Map();for(const t of state.tariffs||[])if(t.active&&t.from_id===Number(from))(by.get(t.to_id)||by.set(t.to_id,[]).get(t.to_id)).push(t);
  return [...by].map(([id,list])=>({id,hint:'Saved route · '+(list.length===1?`${companyName(list[0].client_id)} · ${rateText(list[0].basis,list[0].rate)}`:`${list.length} tariffs`)}));}
function refreshUnloadingPicker(form){const wrapper=form.querySelector('[data-search-select="unloading_id"]');if(!wrapper)return;const routes=routeDestinations(form.elements.loading_id.value);
  wrapper.closest('.field').outerHTML=locationPicker(`Unloading point · city & company${routes.length?` · ★ ${routes.length} saved ${routes.length===1?'route':'routes'} from this loading`:''}`,'unloading_id',form.elements.unloading_id.value,{required:true,newLabel:'location'},routes);}
const companyName=id=>getLocation(id)?.company||'Unknown';

// ---------------------------------------------------------------- Price of an order (same rules as tariffs.order_amount)
// Per-tonne prices are billed on the real weight; while it is unknown, on MIN_BILLED_T as an estimate
// (same rule as tariffs.MIN_BILLED_KG).
const MIN_BILLED_T=24;
function billedKg(basis,loads,unloads,finalUnload){const loaded=loads.reduce((sum,w)=>sum+(Number(w)||0),0);if(basis==='loading_t')return loaded;
  let unloaded=unloads.reduce((sum,w)=>sum+(Number(w)||0),0);unloaded+=Number(finalUnload)||Math.max(loaded-unloaded,0);return unloaded;}
function priceFromWeights(basis,rate,loads,unloads,finalUnload){if(rate==null||rate===''||!basis)return null;rate=Number(rate);if(basis==='trip')return rate;if(basis==='hour')return null;
  return Math.round((billedKg(basis,loads,unloads,finalUnload)||MIN_BILLED_T*1000)/1000*rate*100)/100;}
const minimumNote=(basis,kg)=>['loading_t','unloading_t'].includes(basis)&&!kg?` · estimated on ${MIN_BILLED_T} t until the weight is known`:'';
function orderBilledKg(o){const stops=orderStops(o),unloads=stops.filter(s=>s.kind==='Unloading');return billedKg(o.rate_basis,stops.filter(s=>s.kind==='Loading').map(s=>s.weight_kg),unloads.slice(0,-1).map(s=>s.weight_kg),unloads.at(-1)?.weight_kg);}
function orderAmount(o){if(o.price_eur!=null)return o.price_eur;const stops=orderStops(o),unloads=stops.filter(s=>s.kind==='Unloading');
  return priceFromWeights(o.rate_basis,o.rate,stops.filter(s=>s.kind==='Loading').map(s=>s.weight_kg),unloads.slice(0,-1).map(s=>s.weight_kg),unloads.at(-1)?.weight_kg);}
function orderPriceLine(o){const amount=orderAmount(o);if(amount==null&&!o.rate_basis&&o.price_eur==null)return routeRefs(o)?`<div class="detail-grid"><div><h3>Reference</h3><p><strong>${esc(routeRefs(o))}</strong> · shown to the driver</p></div></div>`:'';return `<div class="detail-grid"><div><h3>Client & price</h3><p><strong>${esc(o.client_id?companyName(o.client_id):'Client not set')}</strong> · ${o.price_eur!=null?'agreed total':esc(rateText(o.rate_basis,o.rate))}</p>${routeRefs(o)?`<p>Ref. <strong>${esc(routeRefs(o))}</strong> · shown to the driver</p>`:''}<p class="price-total">${amount!=null?euro(amount)+(o.price_eur==null?minimumNote(o.rate_basis,orderBilledKg(o)):''):o.rate_basis==='hour'?'Enter the total when the hours are known (Edit).':'Enter the weight to calculate the price.'}</p></div></div>`;}

// ---------------------------------------------------------------- Tariffs tab
const searchWords=value=>searchNorm(value||'').split(' ').filter(Boolean);
const placeTerms=id=>{const p=getLocation(id);return p?searchNorm([placeLabel(p),p.company,p.city,p.postal_code,p.address,p.alias].join(' ')):'';};
// Every typed word must appear (any order): Client, Loading point, Unloading point and Search narrow the list together.
function tariffMatches(t){if(tariffFilters.client&&String(t.client_id)!==tariffFilters.client)return false;if(tariffFilters.kind&&(!!getLocation(t.client_id)?.transport_company)!==(tariffFilters.kind==='transport'))return false;if(!tariffFilters.inactive&&!t.active)return false;
  const has=(words,terms)=>words.every(w=>terms.includes(w));const from=searchWords(tariffFilters.from),to=searchWords(tariffFilters.to),q=searchWords(tariffFilters.q);
  if(from.length&&!has(from,placeTerms(t.from_id)))return false;if(to.length&&!has(to,placeTerms(t.to_id)))return false;if(!q.length)return true;
  return has(q,searchNorm([companyName(t.client_id),placeTerms(t.from_id),placeTerms(t.to_id),t.notes].join(' ')));}
function tariffRows(){const list=(state.tariffs||[]).filter(tariffMatches).sort((a,b)=>companyName(a.client_id).localeCompare(companyName(b.client_id),'es')||placeLabel(getLocation(a.from_id)).localeCompare(placeLabel(getLocation(b.from_id)),'es')||String(b.price_date).localeCompare(String(a.price_date)));
  const place=id=>{const p=getLocation(id);return p?`<strong>${esc(p.city)} <span class="muted">${esc(p.postal_code)}</span></strong><small>${esc(p.company)}</small>`:'—';};
  const row=t=>`<div class="tariff-row ${t.active?'':'inactive'}"><div class="tariff-client">${esc(companyName(t.client_id))}${t.active?'':' <span class="badge">Inactive</span>'}${getLocation(t.client_id)?.transport_company?' <span class="badge amber">Transport co.</span>':''}</div><div class="tariff-place">${place(t.from_id)}</div><div class="tariff-arrow">→</div><div class="tariff-place">${place(t.to_id)}</div><div class="tariff-km">${t.km?km(t.km):''}</div><div class="tariff-rate"><strong>${esc(rateText(t.basis,t.rate))}</strong><small>${t.price_date?'Price from '+esc(t.price_date):''}${t.rate?'':' · <span class="material-warning">no price</span>'}</small>${t.notes?`<small>${esc(t.notes)}</small>`:''}</div><div class="actions"><button class="btn small" data-action="edit-tariff" data-id="${t.id}">Edit</button><button class="btn small" data-action="delete-tariff" data-id="${t.id}">Delete</button></div></div>`;
  return `<div class="panel-head"><div><h2>Tariffs <span class="section-count">${list.length}</span></h2><p>${list.length>TARIFF_ROWS?`Showing the first ${TARIFF_ROWS}. Choose a client or search to narrow the list.`:'Sorted by client and loading point.'}</p></div></div>${list.length?`<div class="tariff-list">${list.slice(0,TARIFF_ROWS).map(row).join('')}</div>`:'<p class="padded">No tariffs match.</p>'}`;}
function tariffsView(){const counts={};for(const t of state.tariffs||[])counts[t.client_id]=(counts[t.client_id]||0)+1;const clients=Object.keys(counts).map(Number).sort((a,b)=>companyName(a).localeCompare(companyName(b),'es'));
  return heading('Tariffs','What each client pays per route. The order form finds the tariff from the loading and unloading point.','new-tariff','Add tariff')+
  `<section class="panel padded"><div class="filters"><div class="filter"><label for="tariff-client">Client</label><select id="tariff-client"><option value="">All clients</option>${clients.map(id=>`<option value="${id}" ${String(id)===tariffFilters.client?'selected':''}>${esc(companyName(id))} (${counts[id]})</option>`).join('')}</select></div><div class="filter"><label for="tariff-kind">Client type</label><select id="tariff-kind"><option value="">All</option><option value="direct" ${tariffFilters.kind==='direct'?'selected':''}>Direct clients</option><option value="transport" ${tariffFilters.kind==='transport'?'selected':''}>Transport companies</option></select></div><div class="filter"><label for="tariff-from">Loading point</label><input id="tariff-from" data-tariff-filter="from" type="search" value="${esc(tariffFilters.from)}" placeholder="e.g. Granollers, Ferimet, 08400…" autocomplete="off"></div><div class="filter"><label for="tariff-to">Unloading point</label><input id="tariff-to" data-tariff-filter="to" type="search" value="${esc(tariffFilters.to)}" placeholder="e.g. Sabadell, Celsa…" autocomplete="off"></div><div class="filter"><label for="tariff-search">Search anywhere</label><input id="tariff-search" data-tariff-filter="q" type="search" value="${esc(tariffFilters.q)}" placeholder="City, company or postal code…" autocomplete="off"></div><label class="checkbox"><input type="checkbox" id="tariff-inactive" ${tariffFilters.inactive?'checked':''}><span>Show inactive (older prices)</span></label><button type="button" class="btn small" data-action="clear-tariff-filters">Clear filters</button></div></section>
  <section class="panel" id="tariff-results">${(state.tariffs||[]).length?tariffRows():empty('No tariffs yet','Add what a client pays for a route.','new-tariff','Add tariff')}</section>`;}
function refreshTariffList(){const box=$('#tariff-results');if(box)box.innerHTML=tariffRows();}
function openTariff(id=null,draft={}){const t=(state.tariffs||[]).find(x=>x.id===Number(id))||{active:1,basis:'loading_t',...draft};
  showModal(id?'Edit tariff':'Add tariff',`<form id="tariff-form">${errorBox}<input type="hidden" name="id" value="${t.id||''}"><div class="form-grid"><div class="span-2">${locationPicker('Client · who pays','client_id',t.client_id,{required:true,empty:'Choose the client'})}</div>${locationPicker('Loading point','from_id',t.from_id,{required:true})}${locationPicker('Unloading point','to_id',t.to_id,{required:true})}${referenceField('reference',t.reference,'Copied to each order on this route. The driver sees it before confirming “loaded”.')}${referenceField('unload_reference',t.unload_reference,'Copied to each order on this route. The driver sees it before confirming “unloaded”.')}
  ${selectField('Price calculated','basis',tariffBases.map(([v,l])=>`<option value="${v}" ${t.basis===v?'selected':''}>${esc(l)}</option>`).join(''))}${field('Price (€)','rate',t.rate??'','number','required min="0" max="100000" step="0.001"','Per tonne, per trip or per hour, as chosen.')}${field('Distance (km, optional)','km',t.km||'','number','min="0" max="15000" step="1"')}${field('Price date','price_date',t.price_date||new Date().toISOString().slice(0,10),'date','','When this price was agreed.')}
  <label class="checkbox span-2"><input type="checkbox" name="active" ${t.active?'checked':''}><span>Active · used for new orders (untick for an older price)</span></label><div class="field span-2"><label for="f-tariff-notes">Notes (optional)</label><textarea id="f-tariff-notes" name="notes" maxlength="1000">${esc(t.notes||'')}</textarea></div></div><div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button class="btn primary" type="submit">Save</button></div></form>`,'TARIFFS');}

// ---------------------------------------------------------------- Order form: the client's saved routes first
// Choose the client, then one of its routes (as on the client's own order page): loading, unloading and tariff are filled in.
const clientRoutes=client=>(state.tariffs||[]).filter(t=>t.active&&t.client_id===Number(client)).sort((a,b)=>placeLabel(getLocation(a.from_id)).localeCompare(placeLabel(getLocation(b.from_id)),'es')||placeLabel(getLocation(a.to_id)).localeCompare(placeLabel(getLocation(b.to_id)),'es')||String(b.price_date).localeCompare(String(a.price_date)));
// Reference codes under the loading and the unloading place (order and tariff forms). The driver sees each one
// before confirming that stop.
const REF_KINDS={reference:['Loading reference (optional)','loaded'],unload_reference:['Unloading reference (optional)','unloaded']};
const referenceField=(name,value,hint)=>`<div class="ref-field">${field(REF_KINDS[name][0],name,value||'','text','maxlength="80" autocomplete="off" placeholder="e.g. order / pickup code"',hint||`The driver sees it before confirming “${REF_KINDS[name][1]}”.`)}</div>`;
const routeRefs=t=>[t.reference&&`load ${t.reference}`,t.unload_reference&&`unload ${t.unload_reference}`].filter(Boolean).join(' · ');
function clientRoutesSection(draft){const counts=new Map();for(const t of state.tariffs||[])if(t.active)counts.set(t.client_id,(counts.get(t.client_id)||0)+1);
  const clients=[...counts].map(([id,n])=>({id,label:companyName(id),hint:`${n} saved ${n===1?'route':'routes'} · ${getLocation(id)?.city||''}`})).filter(c=>getLocation(c.id)).sort((a,b)=>a.label.localeCompare(b.label,'es'));
  return `<div class="span-2 section-title">Client · choose one of its saved routes</div><div class="span-2 client-routes-pick">${searchSelectField('Client','route_client',clients,draft.client_id&&counts.has(Number(draft.client_id))?draft.client_id:'',{empty:'Choose a client to see its routes (optional)',placeholder:'Search client…'})}</div><div class="span-2" id="client-routes"></div>`;}
function renderClientRoutes(form){const box=$('#client-routes',form);if(!box)return;const client=form.elements.route_client?.value;if(!client){box.innerHTML='';return;}
  const words=searchNorm(form.querySelector('#client-routes-search')?.value||'').split(' ').filter(Boolean),routes=clientRoutes(client);
  const shown=routes.filter(t=>!words.length||words.every(w=>searchNorm(`${placeLabel(getLocation(t.from_id))} ${placeLabel(getLocation(t.to_id))} ${t.reference||''} ${t.unload_reference||''}`).includes(w)));
  const chosen=form.elements.tariff_id?.value,place=id=>{const p=getLocation(id);return `<strong>${esc(p?.city||'?')}</strong> <small>${esc(p?.company||'')}</small>`;};
  const list=shown.map(t=>`<button type="button" class="client-route ${String(t.id)===chosen?'chosen':''}" data-action="use-client-route" data-id="${t.id}"><span class="client-route-way">${place(t.from_id)} <b>→</b> ${place(t.to_id)}${routeRefs(t)?`<span class="client-route-ref">Ref. ${esc(routeRefs(t))}</span>`:''}</span><span class="client-route-price">${esc(rateText(t.basis,t.rate))}${t.km?' · '+km(t.km):''}</span></button>`).join('');
  box.innerHTML=!routes.length?notice('This client has no saved routes yet. Fill in the loading and unloading below.'):
    `${routes.length>6?`<input type="search" id="client-routes-search" class="client-routes-search" placeholder="Search a town, company or reference in its ${routes.length} routes…" value="${esc(form._clientRoutesQuery||'')}" aria-label="Search the client's routes">`:''}<div class="client-route-list">${list||'<p class="subtitle">No route matches.</p>'}</div><small class="subtitle">Tap a route: loading, unloading, client and price are filled in. You can still change them below.</small>`;}
function useClientRoute(form,t){const e=form.elements;
  setSearchSelectValue(form,'client_id',t.client_id);e.client_id.dispatchEvent(new Event('change',{bubbles:true}));
  setSearchSelectValue(form,'loading_id',t.from_id);e.loading_id.dispatchEvent(new Event('change',{bubbles:true}));
  setSearchSelectValue(form,'unloading_id',t.to_id);e.unloading_id.dispatchEvent(new Event('change',{bubbles:true}));
  applyTariff(form,t);if(!e.distance_km.value&&t.km)e.distance_km.value=t.km;renderClientRoutes(form);
  toast(`${companyName(t.client_id)}: ${getLocation(t.from_id)?.city||''} → ${getLocation(t.to_id)?.city||''} filled in.`);}

// ---------------------------------------------------------------- Order form: who usually does this route (Witruck history)
// Only in the dispatcher's form: the tractors that did the route before, with their share; a click assigns tractor and driver.
const USUAL_BASIS={route:'this route',loading:'this client from this loading place',unloading:'this client to this unloading place',loading_any:'this loading place (any client)',client:'this client'};
async function loadUsualTrucks(form){const box=$('#usual-trucks',form);if(!box)return;const e=form.elements,ask={client_id:Number(e.client_id?.value)||null,from_id:Number(e.loading_id?.value)||null,to_id:Number(e.unloading_id?.value)||null};
  const key=JSON.stringify(ask);if(form._usualKey===key)return;form._usualKey=key;if(!ask.from_id&&!ask.to_id&&!ask.client_id){box.innerHTML='';return;}
  let d;try{d=await api('/api/usual-trucks',ask);}catch{box.innerHTML='';return;}if(form._usualKey!==key)return;
  box.innerHTML=!d.trucks.length?'':`<div class="usual-trucks"><span class="usual-title">🚛 Usually on ${esc(USUAL_BASIS[d.basis]||'this route')} · ${d.trips} ${d.trips===1?'trip':'trips'} in Witruck:</span>${d.trucks.map(t=>t.truck_id?`<button type="button" class="usual-truck ${t.own?'own':''}" data-action="use-tractor" data-id="${t.truck_id}" data-driver="${t.driver_id||''}" title="Last time ${esc(formatDay(t.last))}"><strong>${esc(t.plate)}</strong> ${esc(t.driver||'')} <b>${t.share}%</b> <small>${t.trips}×${t.own?'':' · partner'}</small></button>`:`<span class="usual-truck missing" title="Not in Tractors"><strong>${esc(t.plate)}</strong> ${esc(t.driver||'')} <b>${t.share}%</b></span>`).join('')}</div>`;}

// ---------------------------------------------------------------- Order form: client & price
const routeTariffs=(from,to,client)=>(state.tariffs||[]).filter(t=>t.active&&t.from_id===Number(from)&&t.to_id===Number(to)&&(!client||t.client_id===Number(client))).sort((a,b)=>String(b.price_date).localeCompare(String(a.price_date)));
function priceSection(draft){return `<div class="span-2 section-title">Client & price</div><div class="span-2" id="tariff-box"></div><input type="hidden" name="tariff_id" value="${esc(draft.tariff_id||'')}">
  <div class="span-2">${`<div class="inline-actions picker-with-button">${locationPicker('Client · who pays (optional)','client_id',draft.client_id,{empty:'Not set',placeholder:'Search client…',newLabel:'client'})}<button type="button" class="btn small" data-action="quick-location" data-slot="client_id">＋ New</button></div>`}</div>
  ${selectField('Price calculated','rate_basis',`<option value="">No price</option>`+tariffBases.map(([v,l])=>`<option value="${v}" ${draft.rate_basis===v?'selected':''}>${esc(l)}</option>`).join(''))}${field('Price (€)','rate',draft.rate??'','number','min="0" max="100000" step="0.001"','Filled in from the tariff. You can change it for this order.')}
  <label class="checkbox span-2" id="save-tariff-row" hidden><input type="checkbox" name="save_tariff"><span>New route: save it with this price as a tariff for the client, so it is suggested next time</span></label>
  ${field('Agreed total (€, optional)','price_eur',draft.price_eur??'','number','min="0" max="1000000" step="0.01"','Only if the total is fixed by hand (for example hours). Replaces the calculation.')}<div class="field"><label>Price of this order</label><div id="price-preview" class="price-total">—</div></div>`;}
function formWeights(form){const via=[...form.querySelectorAll('[data-via]')].map(row=>({kind:row.dataset.kind,w:row.querySelector('[data-via-field="weight_kg"]')?.value}));
  return {loads:[form.elements.loading_weight_kg.value,...via.filter(v=>v.kind==='Loading').map(v=>v.w)],unloads:via.filter(v=>v.kind==='Unloading').map(v=>v.w),final:form.elements.unloading_weight_kg.value};}
function updatePricePreview(form){const box=$('#price-preview',form);if(!box)return;const e=form.elements;const row=$('#save-tariff-row',form);if(row)row.hidden=!(!e.tariff_id.value&&e.client_id.value&&e.loading_id.value&&e.unloading_id.value&&e.rate_basis.value&&e.rate.value!==''&&!routeTariffs(e.loading_id.value,e.unloading_id.value,e.client_id.value).length);if(e.price_eur.value!==''){box.textContent=euro(e.price_eur.value)+' · agreed total';return;}const w=formWeights(form),amount=priceFromWeights(e.rate_basis.value,e.rate.value,w.loads,w.unloads,w.final);
  box.textContent=amount!=null?euro(amount)+minimumNote(e.rate_basis.value,billedKg(e.rate_basis.value,w.loads,w.unloads,w.final)):e.rate_basis.value==='hour'?'Per hour: enter the agreed total when known':e.rate_basis.value?'Enter the price and weight':'—';}
function applyTariff(form,t){const e=form.elements;e.tariff_id.value=t.id;setSearchSelectValue(form,'client_id',t.client_id);e.rate_basis.value=t.basis;e.rate.value=t.rate;for(const key of Object.keys(REF_KINDS))if(e[key]&&t[key])e[key].value=t[key];syncTariffBox(form,false);}
function syncTariffBox(form,auto=true){const box=$('#tariff-box',form);if(!box)return;const e=form.elements,from=e.loading_id.value,to=e.unloading_id.value;
  if(!from||!to){box.innerHTML='';updatePricePreview(form);return;}
  const all=routeTariffs(from,to),forClient=e.client_id.value?all.filter(t=>t.client_id===Number(e.client_id.value)):all,current=all.find(t=>String(t.id)===e.tariff_id.value);
  // The route changed: the old tariff's price no longer applies.
  if(e.tariff_id.value&&!current){e.tariff_id.value='';e.rate.value='';e.rate_basis.value='';}
  // New order (nothing chosen yet): one tariff for this route is applied by itself.
  if(auto&&!e.tariff_id.value&&e.rate.value===''&&forClient.length===1){applyTariff(form,forClient[0]);return;}
  box.innerHTML=!all.length?notice(`No tariff for this route yet. Enter the price below, or <button type="button" class="link-button" data-action="new-tariff-route">add a tariff for this route</button>.`):
    `<div class="tariff-choices">${all.map(t=>`<button type="button" class="geo-option ${String(t.id)===e.tariff_id.value?'chosen':''}" data-action="use-tariff" data-id="${t.id}"><strong>${String(t.id)===e.tariff_id.value?'✓ Tariff used':'Use this tariff →'} ${esc(companyName(t.client_id))}</strong><span>${esc(rateText(t.basis,t.rate))}</span><small>${t.price_date?'Price from '+esc(t.price_date):''}${t.km?' · '+km(t.km):''}</small></button>`).join('')}</div>`;
  updatePricePreview(form);}

// ---------------------------------------------------------------- Empty km and €/km
// Thresholds for the colour of €/km on all km (loaded + empty). Change them in Settings & backup.
const EUR_KM_DEFAULT={good:1.2,low:0.9};
function eurKmLimits(){const s=state.settings||{};return {good:Number(s.eur_km_good)||EUR_KM_DEFAULT.good,low:Number(s.eur_km_low)||EUR_KM_DEFAULT.low};}
function eurKmClass(value){const l=eurKmLimits();return value==null?'':value>=l.good?'good':value>=l.low?'ok':'bad';}
const eurKm=value=>value==null?'—':value.toLocaleString('es-ES',{minimumFractionDigits:2,maximumFractionDigits:2})+' €/km';
// Loaded km, empty km before the order and the price per km of an order (or of a preview: route + amount).
function orderKm(route,amount){const loaded=Number(route?.distance_km)||0,empty=route?.empty&&route.empty.km!=null?Number(route.empty.km):null,total=loaded+(empty||0);
  return {loaded,empty,total,emptyShare:empty!=null&&total?empty/total:null,perKm:amount!=null&&total?amount/total:null,perLoadedKm:amount!=null&&loaded?amount/loaded:null};}
function kmEconomicsHtml(route,amount){const e=route?.empty,k=orderKm(route,amount);if(!e&&amount==null)return '';
  const from=e?(e.km==null?`Empty km from ${esc(e.from)}: the location has no coordinates.`:`<strong>${km(e.km)}</strong> empty from ${esc(e.from_company||e.from)}${e.after?` (after ${esc(e.after)})`:''}${e.source==='estimate'?' · estimate':''}`):'Empty km unknown: the tractor has no previous order or reported position.';
  return `<div class="km-economics"><div><span>Loaded</span><strong>${km(k.loaded)}</strong></div><div><span>Empty before</span><strong>${k.empty==null?'—':km(k.empty)}</strong>${k.emptyShare!=null?`<small>${Math.round(k.emptyShare*100)}% of the km</small>`:''}</div><div><span>€/km all km</span><strong class="eur-km ${eurKmClass(k.perKm)}">${eurKm(k.perKm)}</strong></div><div><span>€/km loaded</span><strong>${eurKm(k.perLoadedKm)}</strong></div><p>${from}</p></div>`;}
// Price of the order being edited, as shown in the form (agreed total, else rate × weights).
function formAmount(form){const e=form.elements;if(e.price_eur?.value!=='')return Number(e.price_eur.value);const w=formWeights(form);return priceFromWeights(e.rate_basis?.value,e.rate?.value,w.loads,w.unloads,w.final);}
// Empty km before an order: saved when the order was created; older orders are estimated from the tractor's previous
// part (straight line × 1.25 from where it ended to the loading point).
function pointKm(a,b){if(!a||!b||a.lat==null||b.lat==null)return null;const r=Math.PI/180,dlat=(b.lat-a.lat)*r,dlon=(b.lon-a.lon)*r,h=Math.sin(dlat/2)**2+Math.cos(a.lat*r)*Math.cos(b.lat*r)*Math.sin(dlon/2)**2;return 6371*2*Math.asin(Math.min(1,Math.sqrt(h)));}
function orderEmptyKm(o){const saved=o.route_details?.empty;if(saved&&saved.km!=null)return Number(saved.km);const truck=o.truck_id,start=Date.parse(o.pickup_at);let best=null;
  for(const x of state.orders){if(x.id===o.id||x.status==='Cancelled')continue;for(const p of orderParts(x))if(p.truck_id===truck&&Date.parse(p.end)<=start+60000&&(!best||Date.parse(p.end)>Date.parse(best.p.end)))best={x,p};}
  const from=best?getLocation(orderStops(best.x).find(s=>s.seq===best.p.last)?.location_id):getLocation(state.trucks.find(t=>t.id===truck)?.location_id),air=pointKm(from,getLocation(orderStops(o)[0]?.location_id||o.loading_id));return air==null?null:Math.round(air*1.25*10)/10;}
