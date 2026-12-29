'use strict';
// Billing: delivered trips waiting for an invoice (Pending), grouped by client + half month (1–15, 16–end), with the weight
// typed by hand and the price from the order's rate; the invoices made (Done); who issues them (Issuers).
let billingData=null,billingError='',billingTab='pending',billingMonth='',billingQuery='',billingInvClient='',collectClient='',collectState='open';
// Trips the office unticked (left for a later invoice). Trips with data missing cannot be ticked.
const billSkip=new Set(),billEditing=new Set();
const billReady=l=>!l.missing.length;
// Search (Pending): every typed word must be in the client, tractor, trip number, loading or unloading of the trip,
// e.g. "ferimet castellbisbal". Trips the search hides are not on the invoice (only the shown ones can be ticked).
const billWords=()=>searchNorm(billingQuery).split(' ').filter(Boolean);
function billLineMatch(g,l){const words=billWords();if(!words.length)return true;
  const terms=searchNorm([g.client,g.plates.join(' '),g.loading,l.number,l.from,l.to,(l.routes||[]).join(' '),l.vehicles||l.plate,l.edits?.from,l.edits?.to,l.reference,l.unload_reference].filter(Boolean).join(' '));
  return words.every(w=>terms.includes(w));}
const billVisible=g=>g.lines.filter(l=>billLineMatch(g,l));
const billPicked=g=>billVisible(g).filter(l=>billReady(l)&&!billSkip.has(l.order_id));
// Half up on the cents, the same as _money in billing.py, so the preview = the invoice.
const billMoney=v=>Math.round((v+1e-9)*100)/100;
const billBase=g=>billMoney(billPicked(g).reduce((n,l)=>n+(l.amount||0),0));
const BILL_BASIS={loading_t:'€/t loaded',unloading_t:'€/t unloaded',trip:'€/trip',hour:'€/hour'};
const billingPendingCount=()=>state?.orders?.filter(o=>o.status==='Completed'&&!o.invoice_id).length||0;
function updateBillingCount(){const el=$('#nav-billing');if(!el||!state)return;const n=billingPendingCount();el.hidden=!n;el.textContent=n;el.title=`${n} delivered trips to invoice`;}
async function loadBilling(){billingError='';try{billingData=await api('/api/billing',{});}catch(error){billingError=error.message;}if(view==='billing')render();}
const monthLabel=m=>m?new Date(m+'-15T12:00:00Z').toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'}):'';
const issuerOf=id=>billingData?.issuers.find(i=>i.id===id);
function billingView(){const head=heading('Billing','Delivered trips are Pending until their invoice is made, then Done. One invoice per client every half month (1–15, 16–end).');
  if(billingError)return head+`<div class="form-error">${esc(billingError)}</div>`;if(!billingData)return head+'<section class="panel loading">Loading billing…</section>';
  const pending=billingData.pending,trips=pending.reduce((n,g)=>n+g.lines.length,0),live=billingData.invoices.filter(i=>i.status!=='Cancelled');
  const tab=(k,label,n)=>`<button type="button" class="${billingTab===k?'selected':''}" data-bill="tab" data-tab="${k}">${label}${n!=null?` <b>${n}</b>`:''}</button>`;
  return head+`<div class="view-toggle bill-tabs">${tab('pending','⏳ Pending',trips)}${tab('done','✓ Done · invoices',live.length)}${tab('collect','💰 Payments',live.filter(i=>i.pay_state!=='Charged').length+billingData.expenses.filter(e=>e.pay_state!=='Paid').length)}${tab('penalties','⚖ Penalizaciones',(billingData.penalties||[]).reduce((n,g)=>n+g.lines.length,0))}${tab('pay','💶 Driver pay')}${tab('issuers','🏷 Issuers',billingData.issuers.length)}<button type="button" class="bill-manual" data-bill="manual">＋ Manual invoice</button><button type="button" class="bill-manual" data-bill="carrier-inv" title="Gastos we charge an autónomo: taller, multas, AdBlue, peajes…">＋ Autónomo invoice</button></div>`
    +(billingTab==='done'?invoicesPanel():billingTab==='collect'?paymentsPanel():billingTab==='issuers'?issuersPanel():billingTab==='pay'?payPanel():billingTab==='penalties'?penaltiesPanel():pendingPanel());}
function pendingPanel(){const months=[...new Set(billingData.pending.map(g=>g.month))].sort().reverse(),q=billingQuery.trim().toLowerCase();
  const shown=billingData.pending.filter(g=>(!billingMonth||g.month===billingMonth)&&(!q||billVisible(g).length));
  return `<section class="panel bill-filters"><div class="field"><label for="bill-month">Month</label><select id="bill-month" data-bill-filter="month"><option value="">All months</option>${months.map(m=>`<option value="${m}" ${m===billingMonth?'selected':''}>${monthLabel(m)}</option>`).join('')}</select></div>
  <div class="field wide"><label for="bill-q">Client, tractor, loading or unloading</label><input id="bill-q" data-bill-filter="q" type="search" value="${esc(billingQuery)}" placeholder="e.g. Ferimet Castellbisbal" autocomplete="off"></div></section>
  ${shown.map(groupCard).join('')||`<section class="panel padded"><p class="subtitle">${billingData.pending.length?'Nothing in this filter.':'No delivered trips waiting for an invoice.'}</p></section>`}`;}
function groupCard(g){const issuer=issuerOf(g.issuer_id),picked=billPicked(g),lines=billVisible(g),hidden=g.lines.length-lines.length,ready=lines.filter(billReady),left=lines.length-ready.length;
  const need=!g.client_id?'Choose the client on the orders first.':!picked.length?'Tick the trips to put on the invoice.':'';
  const info=left?`${left} trip${left>1?'s':''} not complete (${g.lines.some(l=>l.wait)?'⏳ waiting for another route, ':''}weight or price missing): left for a later invoice until completed.`:'';
  return `<section class="panel bill-group" data-group="${esc(g.key)}"><div class="bill-group-head"><div><h3>${esc(g.client||'No client')} · ${esc(g.period_label)}${g.loading?` · <span class="bill-loading">↗ ${esc(g.loading)}</span>`:''}</h3>
  <small><strong>${picked.length} of ${lines.length}</strong> trip${lines.length>1?'s':''} ticked${hidden?` · <span class="bill-wait">search shows ${lines.length} of ${g.lines.length}: the other ${hidden} stay for a later invoice</span>`:''} · <span class="plate">${esc(g.plates.join(', '))}</span> · issued by ${esc(issuer?.name||'?')}${issuer&&!issuer.own?' (on its behalf)':''}</small>${g.client_id?`<div class="bill-client-opts"><label class="bill-split"><input type="checkbox" data-bill-split="${g.client_id}" ${g.by_loading?'checked':''}> One invoice per loading point for ${esc(g.client)}</label></div>`:''}</div>
  <div class="bill-group-total"><strong data-group-base>${euro(billBase(g))}</strong><small>ticked trips, before taxes</small></div>
  <button class="btn primary" data-bill="invoice" data-key="${esc(g.key)}" ${g.client_id&&picked.length?'':'disabled'} title="${esc(need||'Make the invoice of the ticked trips')}">Create invoice</button></div>
  ${need?`<p class="bill-need">${esc(need)}</p>`:''}${info?`<p class="bill-info">${esc(info)}</p>`:''}
  <div class="table-wrap"><table class="bill-table"><thead><tr><th class="bill-pick"><input type="checkbox" data-bill-all="${esc(g.key)}" aria-label="Tick all trips" ${ready.length&&picked.length===ready.length?'checked':''} ${ready.length?'':'disabled'}></th><th>Date</th><th>Trip</th><th>Material</th><th class="num">Km</th><th class="num">Weight kg</th><th class="num">Rate</th><th class="num">Total €</th><th class="bill-idx" title="Indexación on this trip">Index.</th></tr></thead>
  <tbody>${lines.map(l=>billLine(l)+(l.split?`<tr class="split-row"><td></td><td colspan="8">${splitHtml(l.split)}</td></tr>`:'')+(billEditing.has(l.order_id)?billEditRow(l):'')).join('')}</tbody></table></div></section>`;}
// The trip as the invoice prints it: the order's data, or what the office changed for the invoice.
const billOriginal=l=>{const [tractor,trailer]=String(l.vehicles||l.plate||'').split(' / ');return {day:dayOf(l.day),number:l.number,from:l.from,to:l.to,reference:l.reference||'',unload_reference:l.unload_reference||'',tractor:tractor||'',trailer:trailer||''};};
const billShown=l=>({...billOriginal(l),...(l.edits||{})});
// The client block a trip is invoiced in: every company already used as a client, the trip's client first selected.
function billClientField(l){const ids=new Set([...state.orders.map(o=>o.client_id),...(state.tariffs||[]).map(t=>t.client_id)].filter(Boolean));if(l.client_id)ids.add(l.client_id);
  const clients=[...ids].map(id=>getLocation(id)).filter(Boolean).sort((a,b)=>a.company.localeCompare(b.company));
  return `<label class="inv-edit-f bill-client-f"><span>Client · invoice block</span><select data-bill-client="${esc((l.order_ids||[l.order_id]).join(','))}" data-current="${l.client_id||''}">${l.client_id?'':'<option value="">Choose the client</option>'}${clients.map(c=>`<option value="${c.id}" ${c.id===l.client_id?'selected':''}>${esc(c.company)}${c.city?' · '+esc(c.city):''}</option>`).join('')}</select><small>Changes the client of the order: the trip moves to that client's block.</small></label>`;}
const BILL_EDIT_FIELDS=[['day','Date','type="date"'],['number','Trip / OC','maxlength="40"'],['from','From','maxlength="200"'],['to','To','maxlength="200"'],['reference','Loading ref.','maxlength="80"'],['unload_reference','Unloading ref.','maxlength="80"'],['tractor','Tractor','maxlength="80"'],['trailer','Trailer','maxlength="80"']];
function billEditRow(l){const v=billShown(l);
  return `<tr class="bill-edit-row" data-edit-for="${l.order_id}"><td colspan="9"><div class="bill-edit-grid">${BILL_EDIT_FIELDS.map(([k,label,attrs])=>`<label class="inv-edit-f"><span>${label}</span><input data-bill-edit="${k}" value="${esc(v[k]??'')}" ${attrs}></label>`).join('')}</div>
  ${billClientField(l)}<small class="subtitle">Printed on the invoice only: the order keeps its data. ${Object.keys(l.edits||{}).length?`<button type="button" class="link-button" data-bill="edit-reset" data-id="${l.order_id}">Back to the order's data</button>`:''}</small></td></tr>`;}
function billLine(l){const input=(f,value,attrs='')=>`<input data-bill-field="${f}" value="${value==null?'':esc(value)}" ${attrs}>`;
  const v=billShown(l),edited=Object.keys(l.edits||{}).length,veh=[v.tractor,v.trailer].filter(Boolean).join(' / ');
  return `<tr data-line="${l.order_id}" class="${l.missing.length?'missing':''} ${billReady(l)&&billSkip.has(l.order_id)?'unpicked':''}"><td class="bill-pick"><input type="checkbox" data-bill-pick="${l.order_id}" aria-label="Put ${esc(l.number)} on the invoice" ${billReady(l)&&!billSkip.has(l.order_id)?'checked':''} ${billReady(l)?'':'disabled title="Complete the weight or price first"'}></td><td>${formatDay(v.day)}<small class="plate">${esc(veh)}</small></td>
  <td><button class="link-button" data-action="order-detail" data-id="${l.order_id}">${esc(v.number)}</button> <button type="button" class="btn small bill-edit-btn ${edited?'on':''}" data-bill="edit" data-id="${l.order_id}" title="Change what the invoice prints for this trip">✎${edited?' edited':''}</button>${l.oc?`<small>${(l.routes||[]).map(esc).join(' + ')}</small>`:''}<small>${esc(v.from)} → ${esc(v.to)}</small>${l.wait?`<small class="bill-wait">⏳ ${esc(l.wait)}</small>`:''}${v.reference?`<small>Ref. ${esc(v.reference)}</small>`:''}${l.notes?`<small class="bill-notes">📝 ${esc(l.notes)}</small>`:''}</td>
  <td>${input('material',l.material,'maxlength="120" class="bill-material"')}</td>
  <td class="num">${input('km',l.km,'type="number" min="0" max="15000" step="1" class="bill-num"')}${(l.parts||[]).map(p=>`<small title="${esc(p.driver)}">${esc(p.plate)}: ${Math.round(p.km)} km</small>`).join('')}</td>
  <td class="num">${input('weight_kg',l.weight_kg,`type="number" min="1" max="60000" step="1" class="bill-num ${l.missing.includes('weight')?'need':''}" placeholder="${l.missing.includes('weight')?'kg':'optional'}"`)}</td>
  <td class="num">${l.basis==='hour'?'<small>per hour</small>':input('rate',l.rate,'type="number" min="0" step="0.001" class="bill-num"')}<small>${esc(BILL_BASIS[l.basis]||'no rate')}</small></td>
  <td class="num">${input('amount',l.amount_manual,`type="number" min="0" step="0.01" class="bill-num ${l.amount==null?'need':''}" placeholder="${l.amount==null?'€':esc(Number(l.amount).toFixed(2))}"`)}<small>${l.amount_manual!=null?'typed':l.amount!=null?'from rate':'enter a total'}</small></td>
  <td class="bill-idx"><input type="checkbox" data-bill-indexed="${l.order_id}" aria-label="Indexación on ${esc(v.number)}" ${l.indexed!==false?'checked':''}></td></tr>`;}
// A trip driven by several tractors: what part of the client's price each driver gets (Driver pay, Result per truck).
// Never on the invoice. Typing one part moves the rest to the others, so they always add up to the price.
const splitText=(v,s)=>`${Number(v).toLocaleString('es-ES',{minimumFractionDigits:2,maximumFractionDigits:s.digits})} ${s.unit}`;
function splitHtml(s){const inputs=s.parts.map((p,n)=>`<label class="split-part"><span><strong>${esc(p.plate)}</strong> ${esc(p.driver)} · ${Math.round(p.km)} km</span><span class="split-value"><input data-split-value="${n}" type="number" min="0" max="${s.total??''}" step="${s.digits===3?'0.001':'0.01'}" value="${p.value==null?'':Number(p.value).toFixed(s.digits===3?3:2)}" ${s.total==null?'disabled':''} aria-label="Part of ${esc(p.plate)} in ${s.unit}"> ${s.unit}</span></label>`).join('');
  return `<div class="split-box" data-split="${s.order_id}" data-split-data="${esc(JSON.stringify(s))}"><div class="split-title"><strong>Split between drivers</strong><small>${s.total==null?'Enter the price first.':`of ${splitText(s.total,s)} · not on the invoice`}</small></div>${inputs}<div class="split-state">${s.by_hand?'<span class="badge green">set by hand</span> <button type="button" class="link-button" data-split-reset>Back to km</button>':'<small>by km</small>'}</div></div>`;}
function splitValues(s,n,typed){const k=10**s.digits,total=Math.round(s.total*k),values=s.parts.map(p=>Math.round(p.value*k));values[n]=Math.min(Math.max(Math.round(typed*k)||0,0),total);
  // The last of the other parts takes the difference; below 0 € the one before it gives the rest.
  let left=total-values.reduce((a,b)=>a+b,0);for(let i=values.length-1;i>=0&&left;i--){if(i===n)continue;const next=Math.max(0,values[i]+left);left-=next-values[i];values[i]=next;}
  return s.parts.map((p,i)=>({order_id:p.order_id,first:p.first,value:values[i]/k}));}
async function saveSplit(box,data){const id=Number(box.dataset.split);
  try{const result=await api('/api/trip-split-save',{order_id:id,...data});toast(result.message);payData=null;
    for(const g of billingData?.pending||[])for(const l of g.lines)if((l.order_ids||[l.order_id]).includes(id)&&l.split)l.split=result.split;
    if(box.closest('#modal')){box.outerHTML=splitHtml(result.split);if(view==='billing'&&billingTab==='pay')await loadPay();}else box.outerHTML=splitHtml(result.split);}
  catch(error){box.outerHTML=splitHtml(JSON.parse(box.dataset.splitData));toast(error.message,true);}}
async function openSplit(id){const {split}=await api('/api/trip-split',{order_id:id});showModal(`Split ${split.number}`,`<p class="subtitle">What part of the client's price each driver gets. Their % or deduction is applied to it as always. The invoice does not change.</p>${splitHtml(split)}<div class="form-actions"><button type="button" class="btn" data-action="close">Close</button></div>`,'DRIVER PAY');}
document.addEventListener('change',event=>{const input=event.target;if(input.dataset?.splitValue===undefined)return;const box=input.closest('[data-split]'),s=JSON.parse(box.dataset.splitData);
  if(input.value===''){box.outerHTML=splitHtml(s);return;}saveSplit(box,{values:splitValues(s,Number(input.dataset.splitValue),Number(input.value))});});
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-split-reset],[data-split-open]');if(!el)return;
  if(el.dataset.splitOpen)openSplit(Number(el.dataset.splitOpen)).catch(error=>toast(error.message,true));else saveSplit(el.closest('[data-split]'),{reset:true});});
// Save a trip's indexación or printed texts; its group card is drawn again.
async function billSave(id,data){const result=await api('/api/billing-line',{order_id:id,...data});
  for(const g of billingData.pending){const index=g.lines.findIndex(l=>l.order_id===id);if(index<0)continue;g.lines[index]=result.line;}billRerender(id);}
function billRerender(id){const g=billingData.pending.find(x=>x.lines.some(l=>l.order_id===id));const card=g&&document.querySelector(`.bill-group[data-group="${CSS.escape(g.key)}"]`);if(card)card.outerHTML=groupCard(g);}
// A changed field saves the whole trip row; the group's total and button follow.
async function saveBillLine(row){const data={order_id:Number(row.dataset.line)};for(const input of row.querySelectorAll('[data-bill-field]'))data[input.dataset.billField]=input.value;
  const result=await api('/api/billing-line',data);for(const g of billingData.pending){const index=g.lines.findIndex(l=>l.order_id===data.order_id);if(index<0)continue;
    g.lines[index]=result.line;g.base=billMoney(g.lines.reduce((n,l)=>n+(l.amount||0),0));g.ready=!!g.client_id&&!g.lines.some(l=>l.missing.length);
    const card=row.closest('.bill-group');if(card)card.outerHTML=groupCard(g);}}
const ibanText=v=>String(v||'').replace(/\s+/g,'').toUpperCase().replace(/(.{4})/g,'$1 ').trim();
const vatOptions=selected=>Object.entries(billingData.vat_types).map(([k,v])=>`<option value="${k}" ${k===selected?'selected':''}>${esc(v.label)}</option>`).join('');
function openInvoice(key){const g=billingData.pending.find(x=>x.key===key);if(!g)return;const issuer=issuerOf(g.issuer_id),today=dayOf(state.now);
  showModal('New invoice',`<form id="invoice-form" data-key="${esc(key)}">${errorBox}
  <p class="subtitle"><strong>${esc(g.client)}</strong> · ${esc(g.period_label)} · ${esc(g.plates.join(', '))} · ${billPicked(g).length} trip${billPicked(g).length>1?'s':''} ticked<br>Issued by <strong>${esc(issuer.name)}</strong>${issuer.own?'':` · by ${esc(billingData.issuers.find(i=>i.own)?.name||'MalcomTrans')} on its behalf`} · series ${esc(issuer.series)}</p>
  ${!issuer.nif?notice(`Add the NIF of ${esc(issuer.name)} in Billing › Issuers before making the invoice.`,true):''}
  <div class="form-grid"><div class="field"><label for="inv-date">Invoice date</label><input id="inv-date" name="issue_date" type="date" required value="${today}"></div>
  ${issuer.accounts?.length?`<div class="field span-2"><label for="inv-iban">Bank account for the payment</label><select id="inv-iban" name="iban">${issuer.accounts.map(a=>`<option value="${esc(a.iban)}" ${a.iban===(g.client_bank_iban||issuer.accounts[0].iban)?'selected':''}>${esc(a.bank||'Bank')} · ${esc(ibanText(a.iban))}</option>`).join('')}</select><small>${g.client_bank_iban?'As on the last invoice of this client.':'Remembered for this client.'}</small></div>`:notice(`Add the bank accounts of ${esc(issuer.name)} in Billing › Issuers to print the IBAN.`,true)}
  <div class="field"><label for="inv-due">Payment date (optional)</label><input id="inv-due" name="due_date" type="date"></div>
  <div class="field span-2"><label for="inv-iva">IVA</label><select id="inv-iva" name="vat_type">${vatOptions(g.vat_type)}</select>${g.vat_type_set?'<small>As on the last invoice of this client.</small>':'<small class="bill-need">Guessed from the NIF: check it. Remembered for this client.</small>'}<small id="inv-vat-note"></small></div>
  <div class="field"><label for="inv-index">Indexación % <small>(on the trips ticked “Index.”: ${billPicked(g).filter(l=>l.indexed!==false).length} of ${billPicked(g).length})</small></label><input id="inv-index" name="index_pct" type="number" min="-50" max="100" step="0.01" value="${Number(g.client_index_pct||0)}"><small>${g.client_index_pct!=null?'As on the last invoice of this client.':'0 = none. Remembered for this client.'}</small></div>
  <div class="field"><label for="inv-irpf">IRPF retention %</label><input id="inv-irpf" name="irpf_pct" type="number" min="0" max="30" step="0.01" value="${issuer.irpf_pct}"></div>
  <div class="field span-2"><label for="inv-notes">Note on the invoice (optional)</label><input id="inv-notes" name="notes" maxlength="500" placeholder="Anything else to print on the invoice"></div></div>
  <div class="bill-totals" id="inv-totals"></div>
  <div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Create invoice</button></div></form>`,'BILLING');invoiceTotals();}
// The trips' total the indexación applies to: the trips ticked for it.
function invoiceIndexed(form,g){return billMoney(billPicked(g).filter(l=>l.indexed!==false).reduce((n,l)=>n+(l.amount||0),0));}
function invoiceTotals(){const form=$('#invoice-form');if(!form)return;const vatNote=$('#inv-vat-note');if(vatNote){const v=billingData.vat_types[form.elements.vat_type.value];vatNote.textContent=v.note?'Printed on the invoice: '+v.note:'No mention needed.';}const g=billingData.pending.find(x=>x.key===form.dataset.key),trips=billBase(g),pct=Number(form.elements.index_pct.value||0),indexed=invoiceIndexed(form,g),index=billMoney(indexed*pct/100),base=billMoney(trips+index),vat=billingData.vat_types[form.elements.vat_type.value],iva=billMoney(base*vat.pct/100),irpf=billMoney(base*Number(form.elements.irpf_pct.value||0)/100);
  $('#inv-totals').innerHTML=`${index?`<div><span>Trips</span><strong>${euro(trips)}</strong></div><div><span>Indexación ${pct}% on ${euro(indexed)}</span><strong>${euro(index)}</strong></div>`:''}<div><span>Base</span><strong>${euro(base)}</strong></div><div><span>IVA ${vat.pct}%</span><strong>${euro(iva)}</strong></div>${irpf?`<div><span>IRPF</span><strong>−${euro(irpf)}</strong></div>`:''}<div class="grand"><span>Total</span><strong>${euro(billMoney(base+iva-irpf))}</strong></div>`;}
function invoicesPanel(){const words=searchNorm(billingInvClient).split(' ').filter(Boolean);const rows=billingData.invoices.filter(i=>{const hay=searchNorm(i.client||'');return words.every(w=>hay.includes(w));});
  return `<section class="panel bill-filters"><div class="field wide"><label for="bill-inv-client">Client</label><input id="bill-inv-client" data-bill-filter="inv-client" type="search" value="${esc(billingInvClient)}" placeholder="Type a client, e.g. Ferimet" autocomplete="off"></div>${billingInvClient?`<div class="field"><label>Invoices</label><strong>${rows.length} · ${euro(rows.filter(i=>i.status!=='Cancelled').reduce((s,i)=>s+(i.total||0),0))}</strong></div>`:''}</section><section class="panel"><div class="table-wrap"><table class="bill-table"><thead><tr><th>Invoice</th><th>Date</th><th>Client</th><th>Tractors</th><th>Period</th><th class="num">Base</th><th class="num">IVA</th><th class="num">IRPF</th><th class="num">Total</th><th></th></tr></thead><tbody>
  ${rows.map(i=>`<tr class="${i.status==='Cancelled'?'cancelled':''}"><td><strong>${esc(i.number)}</strong>${i.status==='Cancelled'?' <span class="badge">Cancelled</span>':' <span class="badge green">Done</span>'}${rectifyLinks(i)}<small>${esc(issuerOf(i.issuer_id)?.name||'')}</small></td><td>${formatDay(i.issue_date)}</td><td>${esc(i.client)}${i.carrier_id?' <span class="badge">Autónomo</span>':''}</td><td>${esc(i.plate)}</td><td>${i.period?esc(i.period_label||i.period):monthLabel(i.month)}</td>
  <td class="num">${euro(i.base)}</td><td class="num">${euro(i.iva)}</td><td class="num">${i.irpf?'−'+euro(i.irpf):'—'}</td><td class="num"><strong>${euro(i.total)}</strong></td>
  <td class="bill-actions"><a class="btn small" href="/api/invoice.pdf?id=${i.id}" target="_blank" rel="noopener">PDF</a>${i.status==='Cancelled'||i.rectifies_id?'':`<button class="btn small" data-rectify="${i.id}" title="Factura rectificativa: less or more than this invoice">± Rectify</button>`}<button class="btn small" data-bill="cancel" data-id="${i.id}">Cancel</button></td></tr>`).join('')||'<tr><td colspan="10" class="muted">'+(billingInvClient?'No invoices for this client.':'No invoices yet.')+'</td></tr>'}
  </tbody></table></div></section>`;}
// Factura rectificativa: the difference (− or +) of an invoice already made, in its own series and linked to it.
const signedEuro=v=>(v>0?'+':'')+euro(v);
function rectifyLinks(i){return (i.rectifies?`<small class="rectify-link">± rectifies ${esc(i.rectifies)}</small>`:'')+(i.rectified_by||[]).map(r=>`<small class="rectify-link">± <a href="/api/invoice.pdf?id=${r.id}" target="_blank" rel="noopener">${esc(r.number)}</a> ${signedEuro(r.total)}</small>`).join('');}
const rectifyLeft=i=>billMoney((i.rectified_by||[]).reduce((s,r)=>s+r.base,i.base));
const rectifyLine=(concept='',amount='')=>`<div class="rectify-line"><input data-r="concept" maxlength="200" value="${esc(concept)}" placeholder="Concept, e.g. Diferencia de peso OC 1234" aria-label="Concept"><input data-r="amount" type="number" min="0" max="1000000" step="0.01" value="${amount}" placeholder="€ without IVA" aria-label="Amount without IVA"><button type="button" class="link-button" data-rectify-remove aria-label="Remove line">✕</button></div>`;
function openRectify(id){const i=billingData.invoices.find(x=>x.id===Number(id));if(!i)return;const left=rectifyLeft(i);
  showModal(`Rectify ${i.number}`,`<form id="rectify-form" data-id="${i.id}">${errorBox}
  <p class="subtitle"><strong>${esc(i.client)}</strong> · ${collectDay(i.issue_date)} · base ${euro(i.base)} · total ${euro(i.total)}${i.rectified_by.length?` · base after its rectificativas ${euro(left)}`:''}. ${esc(i.number)} stays as it is; the rectificativa carries only the difference, in series R${esc(i.series)}.</p>
  <div class="rectify-kind" role="radiogroup" aria-label="Direction"><label><input type="radio" name="kind" value="minus" checked> − Less (in the client's favour)</label><label><input type="radio" name="kind" value="plus"> + More (the client pays more)</label></div>
  <div class="form-grid"><div class="field span-2"><label for="rec-reason">Reason · printed on the invoice</label><input id="rec-reason" name="reason" maxlength="200" required list="rec-reasons" autocomplete="off"><datalist id="rec-reasons"><option value="Error en el peso"><option value="Error en el precio"><option value="Descuento acordado"><option value="Penalización"><option value="Anulación de la factura"></datalist></div>
  <div class="span-2"><div class="section-title">Lines · amounts without IVA</div><div id="rec-lines">${rectifyLine()}</div><button type="button" class="btn small" data-rectify-add>＋ Line</button> <button type="button" class="btn small" data-rectify-all ${left>0?'':'disabled'}>Take off the whole invoice</button></div>
  <div class="field"><label for="rec-date">Invoice date</label><input id="rec-date" name="issue_date" type="date" required min="${dayOf(i.issue_date)}" value="${dayOf(state.now)}"></div>
  <div class="field"><label for="rec-due">Payment date (optional)</label><input id="rec-due" name="due_date" type="date"></div>
  <div class="field span-2"><label for="rec-notes">Note on the invoice (optional)</label><input id="rec-notes" name="notes" maxlength="300"></div></div>
  <div class="bill-totals" id="rec-totals"></div>
  <div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Create rectificativa</button></div></form>`,'BILLING');rectifyTotals();}
const rectifyRows=form=>[...form.querySelectorAll('.rectify-line')].map(r=>({concept:r.querySelector('[data-r=concept]').value,amount:r.querySelector('[data-r=amount]').value}));
function rectifyTotals(){const form=$('#rectify-form');if(!form)return;const i=billingData.invoices.find(x=>x.id===Number(form.dataset.id)),sign=form.elements.kind.value==='minus'?-1:1;
  const base=billMoney(rectifyRows(form).reduce((s,l)=>s+billMoney(Number(l.amount||0)),0)),iva=billMoney(base*i.iva_pct/100),irpf=billMoney(base*i.irpf_pct/100),total=billMoney(base+iva-irpf);
  $('#rec-totals').innerHTML=`<div><span>Base</span><strong>${euro(sign*base)}</strong></div><div><span>IVA ${i.iva_pct}%</span><strong>${euro(sign*iva)}</strong></div>${irpf?`<div><span>IRPF</span><strong>${euro(-sign*irpf)}</strong></div>`:''}<div class="grand"><span>Total</span><strong>${euro(sign*total)}</strong></div>`;}
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-rectify],[data-rectify-add],[data-rectify-remove],[data-rectify-all]');if(!el)return;
  if(el.dataset.rectify){openRectify(el.dataset.rectify);return;}const form=el.closest('#rectify-form'),lines=$('#rec-lines');
  if(el.dataset.rectifyAdd!==undefined)lines.insertAdjacentHTML('beforeend',rectifyLine());
  else if(el.dataset.rectifyRemove!==undefined){el.closest('.rectify-line').remove();if(!lines.children.length)lines.innerHTML=rectifyLine();}
  else{const i=billingData.invoices.find(x=>x.id===Number(form.dataset.id));form.elements.kind.value='minus';lines.innerHTML=rectifyLine('Anulación de la factura '+i.number,rectifyLeft(i));if(!form.elements.reason.value)form.elements.reason.value='Anulación de la factura';}
  rectifyTotals();});
for(const type of ['input','change'])document.addEventListener(type,event=>{if(event.target.closest?.('#rectify-form'))rectifyTotals();});
document.addEventListener('submit',async event=>{const form=event.target;if(form.getAttribute?.('id')!=='rectify-form')return;event.preventDefault();if(form._busy)return;form._busy=true;const button=$('[type=submit]',form);button.disabled=true;
  try{const result=await api('/api/invoice-rectify',{...formObject(form),invoice_id:Number(form.dataset.id),lines:rectifyRows(form)});
    $('#modal').close();await refresh();await loadBilling();toast(result.message);window.open('/api/invoice.pdf?id='+result.id,'_blank','noopener');}
  catch(error){showError(form,error);}finally{form._busy=false;button.disabled=false;}});
// To collect: the money of the invoices made. Pending until the payment date, then Expired (red); Charged by hand.
const COLLECT_STATES=['Pending','Charged','Expired'];
const collectDay=d=>d?d.slice(8,10)+'/'+d.slice(5,7)+'/'+d.slice(0,4):'';
function collectPanel(){const words=searchNorm(collectClient).split(' ').filter(Boolean);
  const all=billingData.invoices.filter(i=>{const hay=searchNorm((i.client||'')+' '+i.number);return i.status!=='Cancelled'&&words.every(w=>hay.includes(w));});
  const of=k=>k==='open'?all.filter(i=>i.pay_state!=='Charged'):all.filter(i=>i.pay_state===k),sum=list=>list.reduce((s,i)=>s+(i.total||0),0);
  const card=(k,label)=>{const list=of(k);return `<button type="button" class="collect-card ${k.toLowerCase()} ${collectState===k?'on':''}" data-collect="${k}" aria-pressed="${collectState===k}"><span>${label}</span><strong>${euro(sum(list))}</strong><small>${list.length} invoice${list.length===1?'':'s'}</small></button>`;};
  const rows=of(collectState).sort((a,b)=>collectState==='Charged'?String(b.charged_on||'').localeCompare(String(a.charged_on||''))||b.id-a.id:a.pay_due.localeCompare(b.pay_due)||a.id-b.id);
  const today=dayOf(state.now),late=i=>Math.round((Date.parse(today)-Date.parse(i.pay_due))/864e5);
  const hint=i=>i.pay_state==='Charged'?`charged ${collectDay(i.charged_on)}${i.pay_by?' · '+esc(i.pay_by):''}`:[late(i)>0?`${late(i)} day${late(i)===1?'':'s'} late`:'',i.pay_by_hand?'set by hand':''].filter(Boolean).join(' · ');
  return `<div class="collect-cards">${card('open','To collect')}${card('Pending','Pending')}${card('Expired','Expired')}${card('Charged','Charged')}</div>
  <section class="panel bill-filters"><div class="field wide"><label for="collect-client">Client or invoice</label><input id="collect-client" data-bill-filter="collect-client" type="search" value="${esc(collectClient)}" placeholder="Type a client, e.g. Ferimet" autocomplete="off"></div></section>
  <section class="panel"><div class="table-wrap"><table class="bill-table collect-table"><thead><tr><th>Invoice</th><th>Date</th><th>Client</th><th>Payment date</th><th class="num">Total</th><th>Status</th><th></th></tr></thead><tbody>
  ${rows.map(i=>`<tr class="collect-${i.pay_state.toLowerCase()}"><td><strong>${esc(i.number)}</strong>${rectifyLinks(i)}</td><td>${collectDay(i.issue_date)}</td><td>${esc(i.client)}${i.carrier_id?' <span class="badge">Autónomo</span>':''}</td>
  <td><input type="date" data-collect-due="${i.id}" value="${i.pay_due}" min="${dayOf(i.issue_date)}" aria-label="Payment date of ${esc(i.number)}">${i.pay_due_estimated?'<small title="The invoice has no payment date: 30 days are counted from its date">30 days · no date on the invoice</small>':''}</td>
  <td class="num"><strong>${euro(i.total)}</strong></td><td><select class="collect-state ${i.pay_state.toLowerCase()}" data-collect-state="${i.id}" aria-label="Status of ${esc(i.number)}">${COLLECT_STATES.map(s=>`<option ${s===i.pay_state?'selected':''}>${s}</option>`).join('')}</select><small>${hint(i)}</small></td>
  <td class="bill-actions"><a class="btn small" href="/api/invoice.pdf?id=${i.id}" target="_blank" rel="noopener">PDF</a></td></tr>`).join('')||'<tr><td colspan="7" class="muted">No invoices here.</td></tr>'}
  </tbody></table></div></section><p class="subtitle">Amounts with IVA. After the payment date a Pending invoice turns Expired by itself. Changing the date or the status here does not change the invoice.</p>`;}
async function saveCollection(id,body){try{const result=await api('/api/invoice-collection',{id:Number(id),...body});toast(result.message);}catch(error){toast(error.message,true);}await loadBilling();}
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-collect]');if(el){collectState=el.dataset.collect;render();}});
function issuersPanel(){return `<section class="panel padded"><p class="subtitle">MalcomTrans issues every invoice. For the trucks of an autónomo working through MalcomTrans, the invoice is made in the autónomo's name (its NIF, series, IVA and IRPF), "en nombre y por cuenta de". Trips of carriers without their own issuer are invoiced by MalcomTrans.</p>
  <div class="actions"><button class="btn primary" data-bill="issuer">＋ Add autónomo / issuer</button></div></section>
  <section class="panel"><div class="table-wrap"><table class="bill-table"><thead><tr><th>Issuer</th><th>Carrier on the orders</th><th>NIF</th><th>Series</th><th class="num">IVA</th><th class="num">IRPF</th><th></th></tr></thead><tbody>
  ${billingData.issuers.map(i=>`<tr><td><strong>${esc(i.name)}</strong>${i.own?' <span class="badge green">Own company</span>':''}<small>${esc([i.address,i.postal_code,i.city].filter(Boolean).join(', '))}</small></td><td>${i.own?'<small>all other carriers</small>':esc(i.carrier)}</td><td>${esc(i.nif)||'<span class="bill-need">missing</span>'}</td><td>${esc(i.series)}</td><td class="num">${i.iva_pct}%</td><td class="num">${i.irpf_pct}%</td><td><button class="btn small" data-bill="issuer" data-id="${i.id}">Edit</button></td></tr>`).join('')}
  </tbody></table></div></section>`;}
function openIssuer(id){const i=billingData.issuers.find(x=>x.id===Number(id))||{country:'España',iva_pct:21,irpf_pct:1},carriers=[...new Set(state.drivers.map(d=>d.carrier).filter(c=>c&&c!=='MalcomTrans'))].sort();
  const f=(label,name,value,attrs='')=>`<div class="field"><label for="iss-${name}">${label}</label><input id="iss-${name}" name="${name}" value="${esc(value??'')}" ${attrs}></div>`;
  showModal(i.id?'Edit issuer':'New autónomo / issuer',`<form id="issuer-form">${errorBox}<input type="hidden" name="id" value="${i.id||''}"><div class="form-grid">
  ${i.own?'<input type="hidden" name="carrier" value="MalcomTrans">':`<div class="field"><label for="iss-carrier">Carrier on the orders</label><input id="iss-carrier" name="carrier" list="iss-carriers" required value="${esc(i.carrier||'')}"><datalist id="iss-carriers">${carriers.map(c=>`<option value="${esc(c)}">`).join('')}</datalist><small>As written on the drivers (Drivers & carriers).</small></div>`}
  ${f('Name on the invoice','name',i.name,'required maxlength="200"')}${f('NIF / CIF','nif',i.nif,'required maxlength="30"')}${f('Address','address',i.address,'maxlength="200"')}${f('Postal code','postal_code',i.postal_code,'maxlength="12"')}${f('City','city',i.city,'maxlength="120"')}${f('Country','country',i.country,'maxlength="60"')}
  ${f('Invoice series','series',i.series,'required maxlength="12" placeholder="e.g. V"')}${f('Next invoice number','next_number',i.next_number||1,'type="number" min="1" max="999999" step="1"')}<small class="span-2">Next invoice: <strong>${esc(i.next_invoice||'')}</strong> (series-number-year). Only a number not issued yet this year is used.</small>${f('IVA %','iva_pct',i.iva_pct,'type="number" min="0" max="30" step="0.01"')}${f('IRPF retention %','irpf_pct',i.irpf_pct,'type="number" min="0" max="30" step="0.01"')}
  <div class="span-2 section-title">Bank accounts · chosen on each invoice</div>
  <div class="span-2 bank-rows">${[...(i.accounts||[]),{},{}].map((a,n)=>`<div class="bank-row"><input name="acc_bank_${n}" value="${esc(a.bank||'')}" placeholder="Bank (e.g. BBVA)" maxlength="60" aria-label="Bank"><input name="acc_iban_${n}" value="${esc(ibanText(a.iban||''))}" placeholder="IBAN" maxlength="42" aria-label="IBAN"><input name="acc_bic_${n}" value="${esc(a.bic||'')}" placeholder="BIC" maxlength="11" aria-label="BIC"></div>`).join('')}<small>Leave the IBAN empty to remove an account.</small></div>
  <div class="span-2">${f('Footer · contact line','contact',i.contact,'maxlength="200" placeholder="phone · email · web"')}</div><div class="span-2">${f('Footer · registry / legal line','registry',i.registry,'maxlength="300"')}</div>
  </div><div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Save</button></div></form>`,'BILLING');}
document.addEventListener('click',async event=>{const el=event.target.closest?.('[data-bill]');if(!el)return;const what=el.dataset.bill;
  try{if(what==='tab'){billingTab=el.dataset.tab;render();}else if(what==='invoice')openInvoice(el.dataset.key);else if(what==='issuer')openIssuer(el.dataset.id);else if(what==='manual')openManualInvoice();else if(what==='carrier-inv')openCarrierInvoice();
    else if(what==='cancel'){const i=billingData.invoices.find(x=>x.id===Number(el.dataset.id));
      showModal(`Cancel invoice ${i.number}`,`<div class="bill-cancel">${errorBox}<p>${esc(i.client)} · ${euro(i.total)}.</p><p>${i.rectifies_id?`The rectificativa of <strong>${esc(i.rectifies)}</strong> is <strong>deleted</strong> and its number is free. ${esc(i.rectifies)} stays as it is.`:`The invoice is <strong>deleted</strong>, its trips go back to <strong>Pending</strong> to correct them, and <strong>${esc(i.number)}</strong> is free: the next invoice takes it.`}</p>
      <div class="form-actions"><button type="button" class="btn" data-action="close">Keep the invoice</button><button class="btn danger" data-bill="cancel-go" data-id="${i.id}">Delete ${esc(i.number)}</button></div></div>`,'BILLING');}
    else if(what==='edit'){const id=Number(el.dataset.id);billEditing.has(id)?billEditing.delete(id):billEditing.add(id);billRerender(id);}
    else if(what==='edit-reset'){const id=Number(el.dataset.id);await billSave(id,{edits:{}});toast('Back to the order\'s data.');}
    else if(what==='cancel-go'){el.disabled=true;const result=await api('/api/invoice-cancel',{id:Number(el.dataset.id)});$('#modal').close();await refresh();await loadBilling();toast(result.message);}}catch(error){const box=what==='cancel-go'&&$('#modal .bill-cancel .form-error');if(box)box.textContent=error.message;else toast(error.message,true);el.disabled=false;}});
document.addEventListener('change',async event=>{const input=event.target;if(input.dataset?.billFilter==='collect-client')return;if(input.dataset?.billFilter){if(input.dataset.billFilter==='month')billingMonth=input.value;render();return;}
  if(input.dataset?.collectState){await saveCollection(input.dataset.collectState,{state:input.value});return;}
  if(input.dataset?.collectDue){clearTimeout(input._save);input._save=setTimeout(()=>saveCollection(input.dataset.collectDue,{due:input.value}),1200);return;} // typed digit by digit: saved when it stops
  if(input.dataset?.billPick||input.dataset?.billAll){const card=input.closest('.bill-group'),g=billingData.pending.find(x=>x.key===card?.dataset.group);if(!g)return;
    const ids=input.dataset.billAll?billVisible(g).filter(billReady).map(l=>l.order_id):[Number(input.dataset.billPick)];
    for(const id of ids)input.checked?billSkip.delete(id):billSkip.add(id);card.outerHTML=groupCard(g);return;}
  if(input.dataset?.billIndexed){try{await billSave(Number(input.dataset.billIndexed),{indexed:input.checked});}catch(error){input.checked=!input.checked;toast(error.message,true);}return;}
  if(input.dataset?.billEdit){const row=input.closest('[data-edit-for]'),id=Number(row.dataset.editFor),l=billingData.pending.flatMap(g=>g.lines).find(x=>x.order_id===id);if(!l)return;
    const original=billOriginal(l),edits={};for(const i of row.querySelectorAll('[data-bill-edit]'))if(i.value!==String(original[i.dataset.billEdit]??''))edits[i.dataset.billEdit]=i.value;
    try{await billSave(id,{edits});}catch(error){toast(error.message,true);}return;}
  if(input.dataset?.billClient!==undefined){const to=getLocation(Number(input.value)),ids=input.dataset.billClient.split(',').map(Number);
    if(!to||!window.confirm(`Move this trip to ${to.company}? It changes the client of the order and the trip goes to that client's invoice block.`)){input.value=input.dataset.current;return;}
    try{const result=await api('/api/billing-move-client',{order_ids:ids,client_id:to.id});toast(result.message);await refresh();await loadBilling();}catch(error){input.value=input.dataset.current;toast(error.message,true);}return;}
  if(input.dataset?.billSplit){try{const result=await api('/api/billing-client',{client_id:Number(input.dataset.billSplit),invoice_by_loading:input.checked});toast(result.message);await loadBilling();}catch(error){input.checked=!input.checked;toast(error.message,true);}return;}
  if(!input.dataset?.billField)return;try{await saveBillLine(input.closest('[data-line]'));}catch(error){toast(error.message,true);}});
document.addEventListener('input',event=>{const input=event.target;if(input.dataset?.billFilter==='collect-client'){collectClient=input.value;render();const el=$('#collect-client');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}return;}if(input.dataset?.billFilter==='inv-client'){billingInvClient=input.value;render();const el=$('#bill-inv-client');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}return;}if(input.dataset?.billFilter==='q'){billingQuery=input.value;render();const el=$('#bill-q');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}return;}
  if(input.closest?.('#invoice-form'))invoiceTotals();});
document.addEventListener('submit',async event=>{const form=event.target;const formId=form.getAttribute?.('id');if(!['invoice-form','issuer-form','manual-invoice-form','carrier-invoice-form'].includes(formId))return;event.preventDefault();
  if(form._busy)return;form._busy=true;const button=$('[type=submit]',form);
  try{if(button)button.disabled=true;if(formId==='manual-invoice-form')await saveManualInvoice(form);else if(formId==='carrier-invoice-form')await saveCarrierInvoice(form);else if(formId==='invoice-form'){const g=billingData.pending.find(x=>x.key===form.dataset.key),data=formObject(form);const index_ids=billPicked(g).filter(l=>l.indexed!==false).map(l=>l.order_id);
      const result=await api('/api/invoice-create',{...data,index_ids,order_ids:billPicked(g).flatMap(l=>l.order_ids||[l.order_id])});
      $('#modal').close();await refresh();await loadBilling();toast(result.message);window.open('/api/invoice.pdf?id='+result.id,'_blank','noopener');}
    else{const data=formObject(form);if(data.id)data.id=Number(data.id);else delete data.id;const result=await api('/api/billing-issuer',data);$('#modal').close();await loadBilling();toast(result.message);}}
  catch(error){showError(form,error);}finally{form._busy=false;if(button)button.disabled=false;}});

// ---------------------------------------------------------------- Manual invoice: lines typed by hand, no trip in the app
const MAN_BASES=[['trip','€ per trip'],['loading_t','€ per tonne']];
let manLineSeq=0;
function manAccounts(issuer){return issuer?.accounts?.length?`<label for="man-iban">Bank account for the payment</label><select id="man-iban" name="iban">${issuer.accounts.map(a=>`<option value="${esc(a.iban)}">${esc(a.bank||'Bank')} · ${esc(ibanText(a.iban))}</option>`).join('')}</select>`:notice(`Add the bank accounts of ${esc(issuer?.name||'the issuer')} in Billing › Issuers to print the IBAN.`,true);}
function manLine(v={}){const n=manLineSeq++,f=(label,key,attrs='')=>`<div class="field"><label>${label}</label><input data-m="${key}" value="${esc(v[key]??'')}" ${attrs}></div>`;
  return `<div class="man-line" data-mline="${n}"><div class="man-line-head"><strong>Line</strong><button type="button" class="link-button" data-bill="man-remove">✕ Remove</button></div><div class="man-grid">
  ${f('Date','day','type="date" required')}${f('Trip / OC (optional)','number','maxlength="40"')}
  <div class="span-2 man-places">${locationPicker('Loading (optional)','from_id_'+n,v.from_id||'',{placeholder:'Search loading place…'})}${locationPicker('Unloading (optional)','to_id_'+n,v.to_id||'',{placeholder:'Search unloading place…'})}</div>
  ${f('Tractor','tractor','list="man-trucks" maxlength="80" autocomplete="off"')}${f('Trailer','trailer','list="man-trailers" maxlength="80" autocomplete="off"')}
  ${f('Loading ref. (optional)','reference','maxlength="80"')}${f('Unloading ref. (optional)','unload_reference','maxlength="80"')}
  ${f('Concept / material (needed without a route)','material','maxlength="200" placeholder="e.g. Transporte de chatarra"')}<div class="field"><label>Price calculated</label><select data-m="basis">${MAN_BASES.map(([k,l])=>`<option value="${k}" ${v.basis===k?'selected':''}>${l}</option>`).join('')}</select></div>
  ${f('Weight (kg)','weight_kg','type="number" min="0" max="100000" step="1"')}${f('Price (€)','rate','type="number" min="0" max="100000" step="0.01" required')}
  <div class="field"><label>Amount</label><div class="price-total" data-m-amount>—</div></div></div></div>`;}
function manLineAmount(row){const g=k=>row.querySelector(`[data-m="${k}"]`)?.value,rate=Number(g('rate')||0);
  if(!(rate>0))return null;if(g('basis')==='loading_t'){const kg=Number(g('weight_kg')||0);return kg>0?billMoney(kg/1000*rate):null;}return billMoney(rate);}
function manLines(form){return [...form.querySelectorAll('[data-mline]')].map(row=>{const n=row.dataset.mline,line={from_id:Number(form.elements['from_id_'+n]?.value)||null,to_id:Number(form.elements['to_id_'+n]?.value)||null};
  for(const input of row.querySelectorAll('[data-m]'))line[input.dataset.m]=input.value;return line;});}
function openManualInvoice(){const own=billingData.issuers.find(i=>i.own)||billingData.issuers[0],today=dayOf(state.now);manLineSeq=0;
  showModal('Manual invoice',`<form id="manual-invoice-form">${errorBox}
  <p class="subtitle">Lines typed by hand, for trips that are not in the app or extra services. No trip is created: Daily planning, Analytics and Driver pay do not change. The invoice takes the next number of the issuer's series.</p>
  <datalist id="man-trucks">${state.trucks.filter(t=>!t.archived_at).map(t=>`<option value="${esc(t.plate.replace(/\s*\(.*?\)/g,''))}">`).join('')}</datalist><datalist id="man-trailers">${state.trailers.filter(t=>!t.archived_at).map(t=>`<option value="${esc(t.plate)}">`).join('')}</datalist>
  <div class="form-grid"><div class="span-2">${locationPicker('Client · who pays','client_id','',{placeholder:'Search client…'})}</div>
  <div class="field"><label for="man-issuer">Issued by</label><select id="man-issuer" name="issuer_id">${billingData.issuers.map(i=>`<option value="${i.id}" ${i.id===own.id?'selected':''}>${esc(i.name||i.carrier)} · series ${esc(i.series)}</option>`).join('')}</select></div>
  <div class="field"><label for="man-date">Invoice date</label><input id="man-date" name="issue_date" type="date" required value="${today}"></div>
  <div class="field span-2" id="man-iban-box">${manAccounts(own)}</div>
  <div class="field"><label for="man-due">Payment date (optional)</label><input id="man-due" name="due_date" type="date"></div>
  <div class="field"><label for="man-iva">IVA</label><select id="man-iva" name="vat_type">${vatOptions('')}</select><small id="man-vat-note"></small></div>
  <div class="field"><label for="man-irpf">IRPF retention %</label><input id="man-irpf" name="irpf_pct" type="number" min="0" max="30" step="0.01" value="${own.irpf_pct}"></div>
  <div class="field span-2"><label for="man-notes">Note on the invoice (optional)</label><input id="man-notes" name="notes" maxlength="500"></div></div>
  <div class="section-title">Lines</div><div id="man-lines">${manLine({day:today})}</div><button type="button" class="btn small" data-bill="man-add">＋ Add line</button>
  <div class="bill-totals" id="man-totals"></div>
  <div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Create invoice</button></div></form>`,'BILLING');manTotals();}
function manTotals(){const form=$('#manual-invoice-form');if(!form)return;let base=0;
  for(const row of form.querySelectorAll('[data-mline]')){const a=manLineAmount(row);row.querySelector('[data-m-amount]').textContent=a==null?'—':euro(a);base+=a||0;}
  base=billMoney(base);const vat=billingData.vat_types[form.elements.vat_type.value],iva=billMoney(base*vat.pct/100),irpf=billMoney(base*Number(form.elements.irpf_pct.value||0)/100);
  $('#man-vat-note').textContent=vat.note?'Printed on the invoice: '+vat.note:'';
  $('#man-totals').innerHTML=`<div><span>Base</span><strong>${euro(base)}</strong></div><div><span>IVA ${vat.pct}%</span><strong>${euro(iva)}</strong></div>${irpf?`<div><span>IRPF</span><strong>−${euro(irpf)}</strong></div>`:''}<div class="grand"><span>Total</span><strong>${euro(billMoney(base+iva-irpf))}</strong></div>`;}
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-bill^="man-"]');if(!el)return;const form=$('#manual-invoice-form');if(!form)return;
  if(el.dataset.bill==='man-add'){const rows=form.querySelectorAll('[data-mline]'),last=rows[rows.length-1],keep={};
    if(last){for(const k of ['day','tractor','trailer','basis'])keep[k]=last.querySelector(`[data-m="${k}"]`).value;}
    $('#man-lines').insertAdjacentHTML('beforeend',manLine(keep));}
  if(el.dataset.bill==='man-remove'){if(form.querySelectorAll('[data-mline]').length>1)el.closest('[data-mline]').remove();else toast('An invoice needs at least one line.',true);}
  manTotals();});
document.addEventListener('input',event=>{if(event.target.closest?.('#manual-invoice-form'))manTotals();});
document.addEventListener('change',event=>{const input=event.target,form=input.closest?.('#manual-invoice-form');if(!form)return;
  if(input.name==='issuer_id'){const issuer=billingData.issuers.find(i=>i.id===Number(input.value));$('#man-iban-box').innerHTML=manAccounts(issuer);form.elements.irpf_pct.value=issuer?.irpf_pct??0;}
  if(input.name==='client_id'){const c=getLocation(Number(input.value));if(c?.vat_type&&billingData.vat_types[c.vat_type])form.elements.vat_type.value=c.vat_type;}
  manTotals();});
async function saveManualInvoice(form){const data=formObject(form);for(const key of Object.keys(data))if(/^(from|to)_id_\d+$/.test(key))delete data[key];
  data.issuer_id=Number(data.issuer_id);data.client_id=Number(data.client_id)||null;data.lines=manLines(form);
  if(!data.client_id)throw new Error('Choose the client.');
  const result=await api('/api/invoice-manual',data);$('#modal').close();billingTab='done';await loadBilling();toast(result.message);window.open('/api/invoice.pdf?id='+result.id,'_blank','noopener');}
// ---------------------------------------------------------------- Invoice to an autónomo: gastos we paid for them
// (taller, multas, AdBlue, peajes…). Typed lines, units × price; the autónomo's company data come from Carriers.
const CAR_CONCEPTS=['Taller','Multa','AdBlue','Peajes','Gasoil','Neumáticos','Alquiler remolque','Seguro'];
let carLineSeq=0;
function carLine(v={}){const n=carLineSeq++,f=(label,key,attrs='')=>`<div class="field"><label>${label}</label><input data-c="${key}" value="${esc(v[key]??'')}" ${attrs}></div>`;
  return `<div class="man-line" data-cline="${n}"><div class="man-line-head"><strong>Line</strong><button type="button" class="link-button" data-bill="car-remove">✕ Remove</button></div><div class="man-grid car-grid">
  ${f('Date','day','type="date" required')}${f('Concept','concept','list="car-concepts" maxlength="200" required placeholder="e.g. Taller · cambio de aceite"')}${f('Tractor (optional)','tractor','list="man-trucks" maxlength="80" autocomplete="off"')}
  ${f('Units','qty','type="number" min="0" max="100000" step="0.01" placeholder="1"')}${f('Price (€)','rate','type="number" min="0" max="100000" step="0.01" required')}
  <div class="field"><label>Amount</label><div class="price-total" data-c-amount>—</div></div>${f('Reference (optional)','reference','maxlength="80" placeholder="nº multa, ticket…"')}</div></div>`;}
function carLineAmount(row){const g=k=>row.querySelector(`[data-c="${k}"]`)?.value,rate=Number(g('rate')||0),qty=g('qty')===''?1:Number(g('qty'));return rate>0&&qty>0?billMoney(qty*rate):null;}
function openCarrierInvoice(){const own=billingData.issuers.find(i=>i.own)||billingData.issuers[0],today=dayOf(state.now);carLineSeq=0;
  const carriers=[...(state.carriers||[])].sort((a,b)=>(a.kind==='Autónomo'?0:1)-(b.kind==='Autónomo'?0:1)||a.name.localeCompare(b.name));
  if(!carriers.length){toast('Add the autónomo\'s company data first (Drivers & carriers › Carriers).',true);return;}
  showModal('Autónomo invoice',`<form id="carrier-invoice-form">${errorBox}
  <p class="subtitle">Gastos we charge an autónomo: taller, multas, AdBlue, peajes… The autónomo's name, NIF and address come from Drivers & carriers › Carriers. Driver pay does not change: do not put here what Driver pay already takes off (workshop jobs charged there).</p>
  <datalist id="man-trucks">${state.trucks.filter(t=>!t.archived_at).map(t=>`<option value="${esc(t.plate.replace(/\s*\(.*?\)/g,''))}">`).join('')}</datalist><datalist id="car-concepts">${CAR_CONCEPTS.map(c=>`<option value="${esc(c)}">`).join('')}</datalist>
  <div class="form-grid"><div class="field span-2"><label for="car-carrier">Autónomo · who pays</label><select id="car-carrier" name="carrier_id" required><option value="">Choose…</option>${carriers.map(c=>`<option value="${c.id}">${esc(c.name)}${c.legal_name&&c.legal_name!==c.name?' · '+esc(c.legal_name):''}${c.kind?' · '+esc(c.kind):''}${c.nif?'':' · ⚠ no NIF'}</option>`).join('')}</select></div>
  <div class="field"><label>Issued by</label><p><strong>${esc(own.name||own.carrier)}</strong> · series ${esc(own.series)}</p></div>
  <div class="field"><label for="car-date">Invoice date</label><input id="car-date" name="issue_date" type="date" required value="${today}"></div>
  <div class="field span-2" id="car-iban-box">${manAccounts(own)}</div>
  <div class="field"><label for="car-due">Payment date (optional)</label><input id="car-due" name="due_date" type="date"></div>
  <div class="field"><label for="car-iva">IVA</label><select id="car-iva" name="vat_type">${Object.entries(billingData.carrier_vat_types||{}).map(([k,v])=>`<option value="${k}" ${k==='es21'?'selected':''}>${esc(v.label)}</option>`).join('')}</select></div>
  <div class="field"><label for="car-irpf">IRPF retention %</label><input id="car-irpf" name="irpf_pct" type="number" min="0" max="30" step="0.01" value="0"></div>
  <div class="field span-2"><label for="car-notes">Note on the invoice (optional)</label><input id="car-notes" name="notes" maxlength="500"></div></div>
  <div class="section-title">Lines</div><div id="car-lines">${carLine({day:today})}</div><button type="button" class="btn small" data-bill="car-add">＋ Add line</button>
  <div class="bill-totals" id="car-totals"></div>
  <div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Create invoice</button></div></form>`,'BILLING');carTotals();}
function carTotals(){const form=$('#carrier-invoice-form');if(!form)return;let base=0;
  for(const row of form.querySelectorAll('[data-cline]')){const a=carLineAmount(row);row.querySelector('[data-c-amount]').textContent=a==null?'—':euro(a);base+=a||0;}
  base=billMoney(base);const vat=billingData.carrier_vat_types?.[form.elements.vat_type.value]||{pct:0},iva=billMoney(base*vat.pct/100),irpf=billMoney(base*Number(form.elements.irpf_pct.value||0)/100);
  $('#car-totals').innerHTML=`<div><span>Base</span><strong>${euro(base)}</strong></div><div><span>IVA ${vat.pct}%</span><strong>${euro(iva)}</strong></div>${irpf?`<div><span>IRPF</span><strong>−${euro(irpf)}</strong></div>`:''}<div class="grand"><span>Total</span><strong>${euro(billMoney(base+iva-irpf))}</strong></div>`;}
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-bill^="car-"]');if(!el||el.dataset.bill==='carrier-inv')return;const form=$('#carrier-invoice-form');if(!form)return;
  if(el.dataset.bill==='car-add'){const rows=form.querySelectorAll('[data-cline]'),last=rows[rows.length-1],keep={};
    if(last)for(const k of ['day','tractor'])keep[k]=last.querySelector(`[data-c="${k}"]`).value;
    $('#car-lines').insertAdjacentHTML('beforeend',carLine(keep));}
  if(el.dataset.bill==='car-remove'){if(form.querySelectorAll('[data-cline]').length>1)el.closest('[data-cline]').remove();else toast('An invoice needs at least one line.',true);}
  carTotals();});
document.addEventListener('input',event=>{if(event.target.closest?.('#carrier-invoice-form'))carTotals();});
document.addEventListener('change',event=>{const input=event.target,form=input.closest?.('#carrier-invoice-form');if(!form)return;
  if(input.name==='issuer_id'){const issuer=billingData.issuers.find(i=>i.id===Number(input.value));$('#car-iban-box').innerHTML=manAccounts(issuer);}
  carTotals();});
async function saveCarrierInvoice(form){const data=formObject(form);delete data.issuer_id;data.carrier_id=Number(data.carrier_id)||null;
  data.lines=[...form.querySelectorAll('[data-cline]')].map(row=>{const line={};for(const input of row.querySelectorAll('[data-c]'))line[input.dataset.c]=input.value;return line;});
  if(!data.carrier_id)throw new Error('Choose the autónomo.');
  const result=await api('/api/invoice-carrier',data);$('#modal').close();billingTab='done';await loadBilling();toast(result.message);window.open('/api/invoice.pdf?id='+result.id,'_blank','noopener');}
// Penalizaciones: invoiced apart (own invoice per client), count × the client's price per penalización.
function penaltiesPanel(){const groups=billingData.penalties||[];
  return `<section class="panel padded"><p class="subtitle">Delivered trips with penalizaciones in their notes (e.g. “4 penalizaciones”) or typed here. They go on a separate invoice: count × the client's price per penalización. The trip's own invoice does not change.</p></section>`
  +(groups.map(penaltyCard).join('')||`<section class="panel padded"><p class="subtitle">No penalizaciones waiting for an invoice.</p></section>`);}
function penaltyCard(g){const issuer=issuerOf(g.issuer_id),need=!g.client_id?'Choose the client on the orders first.':!g.price?`Set the price per penalización of ${g.client} first.`:'';
  return `<section class="panel bill-group pen-group" data-pen-group="${esc(g.key)}"><div class="bill-group-head"><div><h3>${esc(g.client||'No client')} · Penalizaciones</h3>
  <small><strong>${g.count}</strong> penalizaci${g.count>1?'ones':'ón'} on ${g.lines.length} trip${g.lines.length>1?'s':''} · issued by ${esc(issuer?.name||'?')}</small>
  ${g.client_id?`<div class="bill-client-opts"><label class="pen-price">Price per penalización € <input type="number" min="0" step="0.01" data-pen-price="${g.client_id}" value="${g.price??''}" placeholder="e.g. 138.72" class="bill-num"></label></div>`:''}</div>
  <div class="bill-group-total"><strong>${euro(g.base)}</strong><small>before taxes</small></div>
  <button class="btn primary" data-bill="pen-invoice" data-key="${esc(g.key)}" ${need?'disabled':''} title="${esc(need||'Make the penalizaciones invoice')}">Create invoice</button></div>
  ${need?`<p class="bill-need">${esc(need)}</p>`:''}
  <div class="table-wrap"><table class="bill-table"><thead><tr><th>Date</th><th>Trip</th><th class="num">Penalizaciones</th><th class="num">Price</th><th class="num">Total €</th></tr></thead><tbody>
  ${g.lines.map(l=>`<tr><td>${formatDay(l.day)}<small class="plate">${esc(l.vehicles||l.plate||'')}</small></td>
  <td><button class="link-button" data-action="order-detail" data-id="${l.order_id}">${esc(l.number)}</button><small>${esc(l.from)} → ${esc(l.to)}</small>${l.notes?`<small class="bill-notes">📝 ${esc(l.notes)}</small>`:''}</td>
  <td class="num"><input type="number" min="0" max="999" step="1" class="bill-num" data-pen-count="${l.order_id}" value="${l.count}"><small>${l.count_typed?`typed · <button type="button" class="link-button" data-bill="pen-reset" data-id="${l.order_id}">notes say ${l.from_notes}</button>`:'from the notes'}</small></td>
  <td class="num">${l.price?euro(l.price):'—'}</td><td class="num">${l.amount!=null?euro(l.amount):'—'}</td></tr>`).join('')}</tbody></table></div></section>`;}
function openPenaltyInvoice(key){const g=(billingData.penalties||[]).find(x=>x.key===key);if(!g)return;const issuer=issuerOf(g.issuer_id),today=dayOf(state.now);
  showModal(`Penalizaciones · ${g.client}`,`<form id="penalty-invoice-form" data-key="${esc(key)}">${errorBox}
  <p class="subtitle">${g.count} penalizaci${g.count>1?'ones':'ón'} × ${euro(g.price)} on ${g.lines.length} trip${g.lines.length>1?'s':''}. Issued by ${esc(issuer?.name||'?')}, next number of its series.</p>
  <div class="form-grid"><div class="field"><label for="pen-date">Invoice date</label><input id="pen-date" name="issue_date" type="date" required value="${today}"></div>
  <div class="field"><label for="pen-due">Payment date (optional)</label><input id="pen-due" name="due_date" type="date"></div>
  <div class="field span-2">${manAccounts(issuer)}</div>
  <div class="field"><label for="pen-iva">IVA</label><select id="pen-iva" name="vat_type">${vatOptions(g.vat_type)}</select></div>
  <div class="field"><label for="pen-irpf">IRPF retention %</label><input id="pen-irpf" name="irpf_pct" type="number" min="0" max="30" step="0.01" value="${issuer?.irpf_pct??0}"></div>
  <div class="field span-2"><label for="pen-notes">Note on the invoice (optional)</label><input id="pen-notes" name="notes" maxlength="500"></div></div>
  <div class="bill-totals" id="pen-totals"></div>
  <div class="form-actions"><button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Create invoice</button></div></form>`,'BILLING');penTotals();}
function penTotals(){const form=$('#penalty-invoice-form');if(!form)return;const g=billingData.penalties.find(x=>x.key===form.dataset.key),base=g.base,vat=billingData.vat_types[form.elements.vat_type.value],
  iva=billMoney(base*vat.pct/100),irpf=billMoney(base*Number(form.elements.irpf_pct.value||0)/100);
  $('#pen-totals').innerHTML=`<div><span>Base</span><strong>${euro(base)}</strong></div><div><span>IVA ${vat.pct}%</span><strong>${euro(iva)}</strong></div>${irpf?`<div><span>IRPF</span><strong>−${euro(irpf)}</strong></div>`:''}<div class="grand"><span>Total</span><strong>${euro(billMoney(base+iva-irpf))}</strong></div>`;}
document.addEventListener('input',event=>{if(event.target.closest?.('#penalty-invoice-form'))penTotals();});
document.addEventListener('change',async event=>{const input=event.target;if(input.closest?.('#penalty-invoice-form')){penTotals();return;}
  try{if(input.dataset?.penPrice){const r=await api('/api/billing-client',{client_id:Number(input.dataset.penPrice),penalty_eur:input.value});await loadBilling();toast(r.message);}
    else if(input.dataset?.penCount){const r=await api('/api/billing-penalty',{order_id:Number(input.dataset.penCount),count:input.value});await loadBilling();toast(r.message);}}
  catch(error){toast(error.message,true);await loadBilling();}});
document.addEventListener('click',async event=>{const el=event.target.closest?.('[data-bill="pen-invoice"],[data-bill="pen-reset"]');if(!el)return;
  try{if(el.dataset.bill==='pen-invoice')openPenaltyInvoice(el.dataset.key);else{const r=await api('/api/billing-penalty',{order_id:Number(el.dataset.id),count:''});await loadBilling();toast(r.message);}}catch(error){toast(error.message,true);}});
document.addEventListener('submit',async event=>{const form=event.target;if(form.getAttribute?.('id')!=='penalty-invoice-form')return;event.preventDefault();if(form._busy)return;form._busy=true;const button=$('[type=submit]',form);
  try{if(button)button.disabled=true;const g=billingData.penalties.find(x=>x.key===form.dataset.key);
    const result=await api('/api/invoice-penalties',{...formObject(form),client_id:g.client_id,issuer_id:g.issuer_id,order_ids:g.lines.map(l=>l.order_id)});
    $('#modal').close();billingTab='done';await loadBilling();toast(result.message);window.open('/api/invoice.pdf?id='+result.id,'_blank','noopener');}
  catch(error){showError(form,error);}finally{form._busy=false;if(button)button.disabled=false;}});
