'use strict';
// Workshop jobs (workshop.py): the mechanics write the hours and the work on each tractor or trailer (in Romanian,
// service account); the office confirms who pays each job: our cost, or charged to an autónomo (hours × rate) and
// taken off that driver's pay in Billing › Pay. Nothing is charged before the office confirms it.
let wsMonth='',wsMechanic='',wsQuery='',wsTab='review';
const WS=()=>state.workshop||{jobs:[],mechanics:[],vehicles:[]};
const wsHours=h=>Number(h||0).toLocaleString(L('en-GB','ro-RO'),{maximumFractionDigits:2})+' h';
const wsMechanicName=id=>WS().mechanics.find(m=>m.id===id)?.name||'?';
const wsVehicle=j=>WS().vehicles.find(v=>v.kind===j.vehicle_kind&&v.id===(j.vehicle_kind==='truck'?j.truck_id:j.trailer_id));
const wsKind=k=>k==='truck'?L('Tractor','Camion'):L('Trailer','Remorcă');
const wsLocked=j=>!!j.settlement_id;
const wsPending=()=>WS().jobs.filter(j=>!j.charge);
function updateWorkshopCount(){const el=$('#nav-workshop');if(!el||!state)return;const n=isService()?0:wsPending().length;el.hidden=!n;el.textContent=n;el.className='soon';el.title=`${n} workshop job${n===1?'':'s'} to confirm`;}
// Autónomos who can be charged: drivers whose carrier is not MalcomTrans.
const wsAutonomos=()=>(state.drivers||[]).filter(d=>d.active&&!/^\s*malcom\s*trans\s*$/i.test(d.carrier||'MalcomTrans'));
function wsFiltered(review){const q=searchNorm(wsQuery);return WS().jobs.filter(j=>(review?!j.charge:(!wsMonth||j.day.slice(0,7)===wsMonth))&&(!wsMechanic||String(j.mechanic_id)===wsMechanic)
  &&(!q||q.split(' ').every(w=>searchNorm([j.plate,j.work,wsMechanicName(j.mechanic_id),isService()?'':(state.drivers||[]).find(d=>d.id===j.driver_id)?.name].filter(Boolean).join(' ')).includes(w))));}
function wsStatus(j){if(isService())return j.charge?`<span class="badge">${L('Confirmed','Confirmat de birou')}</span>`:`<span class="badge amber">${L('Waiting for the office','Așteaptă biroul')}</span>`;
  if(!j.charge)return '<span class="badge amber">To confirm</span>';
  if(j.charge==='ours')return '<span class="badge gray">Our cost</span>';
  const d=(state.drivers||[]).find(x=>x.id===j.driver_id);return `<span class="badge">−${euro(j.amount)} · ${esc(d?.name||'?')}</span><small>${wsHours(j.hours)} × ${euro(j.rate)} · pay ${esc(monthLabel(j.pay_month))}${wsLocked(j)?' · in a closed pay month':''}</small>`;}
function wsRow(j){const v=wsVehicle(j),editable=!wsLocked(j)&&(!isService()||!j.charge);
  return `<tr class="${j.charge?'':'ws-pending'}"><td>${fmtDate(j.day)}</td><td><strong>${esc(j.plate)}</strong><small>${wsKind(j.vehicle_kind)}${v?.driver?' · '+esc(v.driver):''}${!isService()&&j.vehicle_kind==='truck'&&v&&!v.own?' · autónomo':''}</small></td>
  <td>${esc(wsMechanicName(j.mechanic_id))}</td><td class="num"><strong>${wsHours(j.hours)}</strong></td><td class="ws-work">${esc(j.work)}</td><td>${wsStatus(j)}</td>
  <td class="clients-actions">${editable?`<button class="btn small" data-ws="edit" data-id="${j.id}">${L('Edit','Modifică')}</button>`:''}${!isService()&&!wsLocked(j)?`<button class="btn small ${j.charge?'':'primary'}" data-ws="review" data-id="${j.id}">${j.charge?'Change who pays':'Confirm'}</button>`:''}</td></tr>`;}
function wsHoursTable(list){const by=new Map();for(const j of list)by.set(j.mechanic_id,(by.get(j.mechanic_id)||0)+Number(j.hours));if(!by.size)return '';
  return `<section class="panel padded ws-hours"><h3>${L('Hours per mechanic','Ore pe mecanic')}${wsMonth?' · '+esc(monthLabel(wsMonth)):''}</h3><div class="ws-hours-grid">${[...by].sort((a,b)=>wsMechanicName(a[0]).localeCompare(wsMechanicName(b[0]))).map(([id,h])=>`<div><span>${esc(wsMechanicName(id))}</span><strong>${wsHours(h)}</strong></div>`).join('')}<div class="ws-total"><span>${L('Total','Total')}</span><strong>${wsHours([...by.values()].reduce((a,b)=>a+b,0))}</strong></div></div></section>`;}
function workshopView(){if(!wsMonth)wsMonth=dayOf(state.now).slice(0,7);const review=!isService()&&wsTab==='review',list=wsFiltered(review);
  const months=[...new Set([dayOf(state.now).slice(0,7),...WS().jobs.map(j=>j.day.slice(0,7))])].sort().reverse();
  const head=`<div class="heading"><div><div class="eyebrow">MALCOMTRANS / ${isService()?'SERVICE':'OPERATIONS'}</div><h1>${L('Workshop','Lucrări atelier')}</h1><p class="subtitle">${L('The hours the mechanics work on each tractor or trailer. Confirm who pays each job: our cost, or charged to an autónomo and taken off their pay in Billing › Pay.','Scrie aici fiecare lucrare: data, camionul sau remorca, mecanicul, orele și ce s-a reparat sau schimbat. Biroul o vede imediat.')}</p></div><div class="actions"><button class="btn primary" data-ws="new">＋ ${L('New job','Lucrare nouă')}</button></div></div>`;
  const tabs=isService()?'':`<div class="view-toggle ws-tabs"><button type="button" class="${wsTab==='review'?'selected':''}" data-ws="tab" data-tab="review">To confirm <b>${wsPending().length}</b></button><button type="button" class="${wsTab==='all'?'selected':''}" data-ws="tab" data-tab="all">All jobs</button><button type="button" class="${wsTab==='setup'?'selected':''}" data-ws="tab" data-tab="setup">Mechanics & rate</button></div>`;
  if(!isService()&&wsTab==='setup')return head+tabs+wsSetup();
  const filters=`<section class="panel padded ws-filters">${review?'':`<div class="field"><label for="ws-month">${L('Month','Luna')}</label><select id="ws-month">${months.map(m=>`<option value="${m}" ${m===wsMonth?'selected':''}>${esc(monthLabel(m))}</option>`).join('')}<option value="" ${wsMonth?'':'selected'}>${L('All months','Toate lunile')}</option></select></div>`}
    <div class="field"><label for="ws-mechanic">${L('Mechanic','Mecanic')}</label><select id="ws-mechanic"><option value="">${L('Everyone','Toți')}</option>${WS().mechanics.map(m=>`<option value="${m.id}" ${String(m.id)===wsMechanic?'selected':''}>${esc(m.name)}</option>`).join('')}</select></div>
    <div class="field"><label for="ws-q">${L('Search','Caută')}</label><input id="ws-q" type="search" value="${esc(wsQuery)}" placeholder="${L('Plate, work, mechanic or driver','Matriculă, lucrare sau mecanic')}" autocomplete="off"></div></section>`;
  const table=list.length?`<section class="panel"><div class="table-wrap"><table class="clients-table ws-table"><thead><tr><th>${L('Day','Data')}</th><th>${L('Vehicle','Vehicul')}</th><th>${L('Mechanic','Mecanic')}</th><th class="num">${L('Hours','Ore')}</th><th>${L('Work done','Ce s-a făcut')}</th><th>${L('Who pays','Status')}</th><th></th></tr></thead><tbody>${list.map(wsRow).join('')}</tbody></table></div></section>`
    :`<section class="panel padded"><p class="subtitle">${review?'Nothing to confirm.':L('No job in this month.','Nicio lucrare în luna aceasta.')}</p></section>`;
  const noMechanics=!WS().mechanics.some(m=>m.active!==0)?notice(L('Add the mechanics first in “Mechanics & rate”.','Biroul trebuie să adauge întâi mecanicii.'),true):'';
  return head+tabs+noMechanics+filters+(review?'':wsHoursTable(list))+table;}
function wsSetup(){const ws=WS();return `<section class="panel padded ws-setup"><h3>Workshop rate</h3><p class="subtitle">€ per hour charged to an autónomo for a job on their tractor. Each confirmed job keeps the rate it was confirmed with.</p>
  <div class="inline-actions"><label class="field"><span>€ / hour</span><input id="ws-rate" type="number" min="0.01" max="1000" step="0.01" value="${ws.rate??''}" placeholder="e.g. 45"></label><button class="btn primary" data-ws="rate">Save rate</button></div></section>
  <section class="panel padded ws-setup"><h3>Mechanics</h3><p class="subtitle">The workshop chooses one of these on every job. Untick to hide someone who no longer works here (their jobs stay).</p>
  <div class="ws-mechanics">${ws.mechanics.map(m=>`<div class="ws-mech"><strong>${esc(m.name)}</strong><label class="checkbox"><input type="checkbox" data-ws-mech-active="${m.id}" data-name="${esc(m.name)}" ${m.active?'checked':''}><span>Active</span></label></div>`).join('')||'<p class="subtitle">No mechanic yet.</p>'}</div>
  <div class="inline-actions"><input id="ws-new-mechanic" maxlength="100" placeholder="Name of the mechanic"><button class="btn" data-ws="add-mechanic">＋ Add mechanic</button></div></section>`;}
function wsJobForm(id=null){const ws=WS(),j=ws.jobs.find(x=>x.id===Number(id))||{day:dayOf(state.now),hours:''};
  const entries=ws.vehicles.map(v=>({id:v.kind+':'+v.id,label:v.plate,hint:[wsKind(v.kind),v.driver,v.kind==='truck'&&!v.own&&!isService()?'autónomo':''].filter(Boolean).join(' · ')}));
  const vehicle=j.vehicle_kind?j.vehicle_kind+':'+(j.vehicle_kind==='truck'?j.truck_id:j.trailer_id):'';
  const mechanics=ws.mechanics.filter(m=>m.active||m.id===j.mechanic_id);
  showModal(j.id?L('Workshop job','Lucrare atelier'):L('New workshop job','Lucrare nouă'),`<form id="workshop-form">${errorBox}<input type="hidden" name="id" value="${j.id||''}"><div class="form-grid">
  ${field(L('Day','Data'),'day',j.day,'date','required')}${searchSelectField(L('Tractor or trailer','Camion sau remorcă'),'vehicle',entries,vehicle,{empty:L('Choose the plate','Alege matricula'),placeholder:L('Search a plate…','Caută matricula…')})}
  <div class="field"><label for="f-ws-mechanic">${L('Mechanic','Mecanic')}</label><select id="f-ws-mechanic" name="mechanic_id" required><option value="">${L('Choose','Alege')}</option>${mechanics.map(m=>`<option value="${m.id}" ${m.id===j.mechanic_id?'selected':''}>${esc(m.name)}</option>`).join('')}</select></div>
  ${field(L('Hours worked','Ore lucrate'),'hours',j.hours,'number','required min="0.25" max="24" step="0.25" inputmode="decimal"',L('Quarter hours: 0.25 = 15 min.','Sferturi de oră: 0,25 = 15 min.'))}
  <div class="field span-2"><label for="f-ws-work">${L('What was repaired or changed (parts)','Ce s-a reparat sau schimbat (piese)')}</label><textarea id="f-ws-work" name="work" required maxlength="2000" rows="4">${esc(j.work||'')}</textarea></div></div>
  <div class="form-actions">${j.id&&!wsLocked(j)&&(!isService()||!j.charge)?`<button type="button" class="btn danger" data-ws="delete" data-id="${j.id}">${L('Delete','Șterge')}</button>`:''}<button type="button" class="btn" data-action="close">${L('Cancel','Renunță')}</button><button class="btn primary" type="submit">${L('Save','Salvează')}</button></div></form>`,L('WORKSHOP','ATELIER'));}
async function saveWorkshopJob(form){const data=formObject(form),[kind,vid]=String(data.vehicle||'').split(':');
  if(!kind||!vid)throw new Error(L('Choose the tractor or the trailer.','Alege camionul sau remorca.'));
  const result=await api('/api/workshop-job',{id:data.id?Number(data.id):null,day:data.day,vehicle_kind:kind,vehicle_id:Number(vid),mechanic_id:Number(data.mechanic_id)||null,hours:data.hours,work:data.work,lang:L('en','ro')});
  $('#modal').close();await refresh();toast(result.message);}
// Office: who pays this job.
function wsReviewForm(id){const ws=WS(),j=ws.jobs.find(x=>x.id===Number(id));if(!j)return;const v=wsVehicle(j);
  const suggested=j.driver_id||(j.vehicle_kind==='truck'&&v&&!v.own?v.driver_id:null),charge=j.charge||(suggested?'driver':'ours');
  const drivers=wsAutonomos();
  showModal('Who pays this job',`<form id="ws-review-form" data-id="${j.id}">${errorBox}${notice(`<strong>${esc(j.plate)}</strong> · ${wsKind(j.vehicle_kind)}${v?.driver?' · '+esc(v.driver):''}${j.vehicle_kind==='truck'&&v?(v.own?' · our tractor':' · autónomo tractor'):''}<br>${fmtDate(j.day)} · ${esc(wsMechanicName(j.mechanic_id))} · <strong>${wsHours(j.hours)}</strong><br>${esc(j.work)}`)}
  <div class="ws-charge"><label class="checkbox"><input type="radio" name="charge" value="ours" ${charge==='ours'?'checked':''}><span>Our cost · not charged to anyone</span></label>
  <label class="checkbox"><input type="radio" name="charge" value="driver" ${charge==='driver'?'checked':''}><span>Charge to an autónomo · taken off their pay</span></label></div>
  <div class="form-grid ws-driver-fields"><div class="field"><label for="f-ws-driver">Autónomo</label><select id="f-ws-driver" name="driver_id"><option value="">Choose the driver</option>${drivers.map(d=>`<option value="${d.id}" ${d.id===suggested?'selected':''}>${esc(d.name)} · ${esc(d.carrier)}</option>`).join('')}</select></div>
  ${field('€ per hour','rate',j.rate??ws.rate??'','number','min="0.01" max="1000" step="0.01"',ws.rate?'':'Set the usual rate in “Mechanics & rate”.')}
  ${field('Pay month','pay_month',j.pay_month||j.day.slice(0,7),'month','','The month of Billing › Pay it is taken off.')}<div class="field"><label>Amount</label><p class="km-preview" id="ws-amount"></p></div></div>
  <div class="form-actions">${j.charge?'<button type="button" class="btn" data-ws="unreview">Back to “to confirm”</button>':''}<button type="button" class="btn" data-action="close">Cancel</button><button class="btn primary" type="submit">Confirm</button></div></form>`,'WORKSHOP');wsReviewSync();}
function wsReviewSync(){const form=$('#ws-review-form');if(!form)return;const j=WS().jobs.find(x=>x.id===Number(form.dataset.id)),driver=form.elements.charge.value==='driver';
  const box=$('.ws-driver-fields',form);box.hidden=!driver;for(const el of box.querySelectorAll('input,select'))el.required=driver;
  const rate=Number(form.elements.rate.value);$('#ws-amount',form).textContent=driver&&rate?`${wsHours(j.hours)} × ${euro(rate)} = ${euro(Math.round(j.hours*rate*100)/100)}`:'—';}
async function saveWorkshopReview(form){const data=formObject(form);
  const result=await api('/api/workshop-review',{id:Number(form.dataset.id),charge:data.charge,driver_id:data.charge==='driver'?Number(data.driver_id)||null:null,rate:data.rate,pay_month:data.pay_month});
  $('#modal').close();await refresh();if(typeof payData!=='undefined')payData=null;toast(result.message);}
document.addEventListener('click',async event=>{const el=event.target.closest?.('[data-ws]');if(!el||el.tagName==='SELECT'||el.tagName==='INPUT')return;const what=el.dataset.ws;
  try{if(what==='new')wsJobForm();else if(what==='edit')wsJobForm(el.dataset.id);else if(what==='review')wsReviewForm(el.dataset.id);
    else if(what==='tab'){wsTab=el.dataset.tab;render();}
    else if(what==='delete'){if(!window.confirm(L('Delete this job?','Ștergi această lucrare?')))return;const result=await api('/api/workshop-job-delete',{id:Number(el.dataset.id),lang:L('en','ro')});$('#modal').close();await refresh();toast(result.message);}
    else if(what==='unreview'){const form=el.closest('form');const result=await api('/api/workshop-review',{id:Number(form.dataset.id),charge:''});$('#modal').close();await refresh();payData=null;toast(result.message);}
    else if(what==='rate'){const result=await api('/api/workshop-rate',{rate:$('#ws-rate').value});await refresh();toast(result.message);}
    else if(what==='add-mechanic'){const name=$('#ws-new-mechanic').value.trim();if(!name)return;const result=await api('/api/workshop-mechanic',{name});await refresh();toast(result.message);}}
  catch(error){const form=el.closest('form');if(form)showError(form,error);else toast(error.message,true);}});
document.addEventListener('change',async event=>{const el=event.target;
  if(el.id==='ws-month'){wsMonth=el.value;render();return;}
  if(el.id==='ws-mechanic'){wsMechanic=el.value;render();return;}
  if(el.closest?.('#ws-review-form'))wsReviewSync();
  if(el.dataset?.wsMechActive){try{const result=await api('/api/workshop-mechanic',{id:Number(el.dataset.wsMechActive),name:el.dataset.name,active:el.checked});await refresh();toast(result.message);}catch(error){el.checked=!el.checked;toast(error.message,true);}}});
document.addEventListener('input',event=>{const el=event.target;if(el.closest?.('#ws-review-form'))wsReviewSync();if(el.id!=='ws-q')return;wsQuery=el.value;render();const q=$('#ws-q');if(q){q.focus();q.setSelectionRange(q.value.length,q.value.length);}});
