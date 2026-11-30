'use strict';
// Billing › Driver pay: per driver, the trips of a month with the amount each one counts for, by pay type
// (company driver: a % of the invoiced amount; autónomo internacional: the net route prices; autónomo local: less
// a % and a fixed monthly trailer amount). A trip over the month end is split by %, and closing a month records it.
let payData=null,payError='',payMonth='',payLoading=false;
const PAY_RULE={employee:p=>`${p.pct}% of the invoiced amount`,autonomo_int:()=>'Route prices are already net (16% retained on each route)',autonomo_local:p=>`Invoiced less ${p.pct}% and ${euro(p.monthly_fixed)} trailer per month`};
async function loadPay(){if(payLoading)return;payLoading=true;payError='';if(!payMonth)payMonth=dayOf(state.now).slice(0,7);try{payData=await api('/api/pay',{month:payMonth});}catch(error){payError=error.message;}finally{payLoading=false;}if(view==='billing'&&billingTab==='pay')render();}
const payDay=v=>v?formatDate(v).replace(/ · \d\d:\d\d$/,''):'';
function payPanel(){if(payError)return `<div class="form-error">${esc(payError)}</div>`;if(!payMonth)payMonth=dayOf(state.now).slice(0,7);if(!payData||payData.month!==payMonth){loadPay();return '<section class="panel loading">Loading driver pay…</section>';}
  const open=payData.drivers,done=payData.settlements;
  return `<section class="panel bill-filters"><div class="field"><label for="pay-month">Month</label><input id="pay-month" type="month" data-pay="month" value="${payMonth}"></div>
  <p class="subtitle pay-help">Trips of the month by driver. A trip that ends next month counts here with the % of its days in this month by default; change the % and the rest stays pending for next month. <b>Close the month</b> to record it.</p></section>
  ${open.map(payCard).join('')||`<section class="panel padded"><p class="subtitle">No driver has trips pending in ${monthLabel(payMonth)}.</p></section>`}
  ${done.length?`<h3 class="pay-title">Closed · ${monthLabel(payMonth)}</h3><section class="panel"><div class="table-wrap"><table class="bill-table"><thead><tr><th>Driver</th><th>Type</th><th class="num">Trips</th><th class="num">Counted</th><th class="num">Deducted</th><th class="num">To pay</th><th>Closed</th><th></th></tr></thead><tbody>
  ${done.map(s=>`<tr class="${s.status==='Cancelled'?'cancelled':''}"><td><strong>${esc(s.name)}</strong><details class="pay-lines"><summary>${s.lines.length} trip${s.lines.length===1?'':'s'}</summary>${s.lines.map(l=>`<small>${esc(l.number)} · ${esc(l.plate)} · ${esc(l.from)} → ${esc(l.to)} · ${l.pct}% · ${euro(l.counted)}</small>`).join('')}</details></td><td>${esc(payData.types[s.pay_type]||s.pay_type)}</td><td class="num">${s.lines.length}</td><td class="num">${euro(s.counted)}</td><td class="num">${s.deducted?'−'+euro(s.deducted):''}</td><td class="num"><strong>${euro(s.pay)}</strong></td><td>${formatDate(s.closed_at)}${s.closed_by?` <small>${esc(s.closed_by)}</small>`:''}${s.status==='Cancelled'?` <span class="badge">Cancelled</span>`:''}</td><td class="bill-actions">${s.status==='Closed'?`<button class="btn small" data-pay="cancel" data-id="${s.id}">Undo</button>`:''}</td></tr>`).join('')}</tbody></table></div></section>`:''}`;}
function payCard(g){const type=(k,label)=>`<option value="${k}" ${g.pay_type===k?'selected':''}>${label}</option>`;
  return `<section class="panel bill-group" data-pay-driver="${g.driver_id}"><div class="bill-group-head"><div><h3>${esc(g.name)}</h3>
  <div class="pay-profile"><select data-pay-field="pay_type" aria-label="Pay type">${Object.entries(payData.types).map(([k,v])=>type(k,v)).join('')}</select>
  <label>%<input data-pay-field="pct" type="number" min="0" max="100" step="0.1" value="${g.pct}"></label><label>Fixed / month €<input data-pay-field="monthly_fixed" type="number" min="0" step="1" value="${g.monthly_fixed}"></label>
  <button class="btn small" data-pay="profile" data-id="${g.driver_id}">${g.saved?'Save':'Confirm'}</button></div><small>${esc(PAY_RULE[g.pay_type]?.(g)||'')}${g.saved?'':' · guessed from the carrier: confirm it'}</small></div>
  <div class="bill-group-total"><small>Counted ${euro(g.counted)}${g.deducted?` · −${euro(g.deducted)}`:''}</small><strong>${g.estimated.length?'≈ ':''}${euro(g.pay)}</strong><small>to pay${g.estimated.length?' · estimated':''}</small></div></div>
  ${g.missing.length?`<p class="bill-need">No price yet: ${esc(g.missing.join(', '))} (enter it in Pending).</p>`:''}${g.estimated.length?`<p class="bill-need">≈ Estimated at 24 t until the weight is entered in Pending: ${esc(g.estimated.join(', '))}.</p>`:''}
  <div class="table-wrap"><table class="bill-table"><thead><tr><th>Trip</th><th>Dates</th><th>Route</th><th class="num">Km</th><th class="num">Trip amount</th><th class="num">% this month</th><th class="num">Counted</th></tr></thead><tbody>
  ${g.lines.map(l=>`<tr><td><strong>${esc(l.number)}</strong><small>${esc(l.plate)}${l.status!=='Completed'?' · '+esc(l.status):''}</small></td><td>${payDay(l.start)}<small>→ ${payDay(l.end)}</small></td><td>${esc(l.from)}<small>→ ${esc(l.to)}</small></td><td class="num">${Math.round(l.km)}</td>
  <td class="num">${l.amount==null?'<span class="bill-need">no price</span>':(l.estimated?'≈ ':'')+euro(l.amount)}${l.estimated?'<small>24 t estimate · no weight</small>':''}${l.share<1?`<small>${Math.round(l.share*100)}% of the trip (km)</small>`:''}</td>
  <td class="num"><input class="bill-num${l.chosen?' chosen':''}" data-pay-pct data-order="${l.order_id}" data-first="${l.first}" type="number" min="0" max="${l.pending_pct}" step="1" value="${l.pct}" aria-label="% of ${esc(l.number)} in this month"><small>${l.paid_pct?`${l.paid_pct}% paid before · `:''}${l.chosen?`default ${l.default_pct}%`:l.pending_pct<100||l.default_pct<100?`${l.pending_pct}% pending`:''}</small></td>
  <td class="num">${l.counted==null?'':euro(l.counted)}</td></tr>`).join('')}</tbody></table></div>
  <div class="form-actions"><button class="btn primary" data-pay="close" data-id="${g.driver_id}" ${g.missing.length||g.estimated.length?'disabled':''}>Close ${monthLabel(payMonth)} for ${esc(g.name)} · ${euro(g.pay)}</button></div></section>`;}
document.addEventListener('change',async event=>{const el=event.target;
  try{if(el.dataset?.pay==='month'){payMonth=el.value||payMonth;payData=null;render();return;}
    if(el.matches?.('[data-pay-pct]')){await api('/api/pay-pct',{month:payMonth,order_id:Number(el.dataset.order),first:Number(el.dataset.first),pct:el.value});await loadPay();}}
  catch(error){toast(error.message,true);await loadPay();}});
document.addEventListener('click',async event=>{const el=event.target.closest?.('[data-pay]');if(!el||el.tagName==='INPUT')return;const what=el.dataset.pay;
  try{if(what==='profile'){const card=el.closest('[data-pay-driver]'),value=n=>card.querySelector(`[data-pay-field="${n}"]`).value;
      const result=await api('/api/pay-profile',{driver_id:Number(el.dataset.id),pay_type:value('pay_type'),pct:value('pct'),monthly_fixed:value('monthly_fixed')});toast(result.message);await loadPay();}
    else if(what==='close'){const g=payData.drivers.find(x=>x.driver_id===Number(el.dataset.id));if(!g||!window.confirm(`Close ${monthLabel(payMonth)} for ${g.name}: ${euro(g.pay)} to pay (${g.lines.filter(l=>l.pct>0).length} trips)?`))return;
      el.disabled=true;const result=await api('/api/pay-close',{month:payMonth,driver_id:g.driver_id});toast(result.message);await loadPay();}
    else if(what==='cancel'){if(!window.confirm('Undo this closed month? Its trips become pending again.'))return;const result=await api('/api/pay-cancel',{id:Number(el.dataset.id)});toast(result.message);await loadPay();}}
  catch(error){el.disabled=false;toast(error.message,true);}});
