'use strict';
// Billing › Payments: To collect (the invoices we made, billing.js) and To pay (gastos: the invoices we receive).
let paySub='collect',expenseQuery='',expenseCategory='',expenseState='open';
const EXPENSE_STATES=['Pending','Paid','Expired'];
// The same firm whatever the writing, as carrier_key in carriers.py: no accents, punctuation or legal form at the end.
const LEGAL_FORMS=new Set(['coop','s','sa','sau','sccl','scoop','sl','sll','slu','srl']);
function expenseKey(s){const words=searchNorm(String(s||'').replace(/\./g,'')).split(/[^a-z0-9]+/).filter(Boolean);while(words.length>1&&LEGAL_FORMS.has(words[words.length-1]))words.pop();return words.join('');}
function paymentsPanel(){const sum=list=>list.reduce((s,x)=>s+(x.total||0),0);
  const collect=sum(billingData.invoices.filter(i=>i.status!=='Cancelled'&&i.pay_state!=='Charged')),pay=sum(billingData.expenses.filter(e=>e.pay_state!=='Paid')),left=billMoney(collect-pay);
  const sub=(k,label)=>`<button type="button" class="${paySub===k?'selected':''}" data-pay-sub="${k}">${label}</button>`;
  return `<section class="panel pay-balance"><span>To collect<strong>${euro(collect)}</strong></span><span>To pay<strong>${euro(pay)}</strong></span><span>Difference<strong class="${left<0?'minus':'plus'}">${euro(left)}</strong></span></section>
  <div class="pay-subtabs"><div class="view-toggle">${sub('collect','↙ To collect')}${sub('topay','↗ To pay')}</div>${paySub==='topay'?'<button type="button" class="btn primary" data-expense="new">＋ Add invoice</button>':''}</div>${paySub==='topay'?expensesPanel():collectPanel()}`;}
function expensesPanel(){const cats=billingData.expense_categories,words=searchNorm(expenseQuery).split(' ').filter(Boolean),today=dayOf(state.now),week=addDays(today,7);
  const all=billingData.expenses.filter(e=>{const hay=searchNorm([e.supplier,e.number,expenseFor(e),cats[e.category],e.notes].filter(Boolean).join(' '));return (!expenseCategory||e.category===expenseCategory)&&words.every(w=>hay.includes(w));});
  const of=k=>all.filter(e=>k==='open'?e.pay_state!=='Paid':k==='week'?e.pay_state==='Pending'&&e.pay_due<=week:e.pay_state===k),sum=list=>list.reduce((s,e)=>s+e.total,0);
  const card=(k,label)=>{const list=of(k);return `<button type="button" class="collect-card ${k.toLowerCase()} ${expenseState===k?'on':''}" data-expense-filter="${k}" aria-pressed="${expenseState===k}"><span>${label}</span><strong>${euro(sum(list))}</strong><small>${list.length} invoice${list.length===1?'':'s'}</small></button>`;};
  const rows=of(expenseState).sort((a,b)=>expenseState==='Paid'?String(b.paid_on||'').localeCompare(String(a.paid_on||''))||b.id-a.id:a.pay_due.localeCompare(b.pay_due)||a.id-b.id);
  const late=e=>Math.round((Date.parse(today)-Date.parse(e.pay_due))/864e5);
  const hint=e=>e.pay_state==='Paid'?`<small>paid on${e.pay_by?' · '+esc(e.pay_by):''}</small><input type="date" data-expense-paid="${e.id}" value="${esc(e.paid_on||'')}" aria-label="Day ${esc(e.supplier)} ${esc(e.number)} was paid">`:`<small>${[late(e)>0?`${late(e)} day${late(e)===1?'':'s'} late`:'',e.pay_by_hand?'set by hand':''].filter(Boolean).join(' · ')}</small>`;
  return `<div class="collect-cards">${card('open','To pay')}${card('week','Next 7 days')}${card('Expired','Expired')}${card('Paid','Paid')}</div>
  <section class="panel bill-filters"><div class="field wide"><label for="expense-q">Supplier, number or tractor</label><input id="expense-q" data-expense-q type="search" value="${esc(expenseQuery)}" placeholder="Type a supplier" autocomplete="off"></div>
  <div class="field"><label for="expense-cat">Category</label><select id="expense-cat" data-expense-cat><option value="">All</option>${Object.entries(cats).map(([k,l])=>`<option value="${k}" ${k===expenseCategory?'selected':''}>${esc(l)}</option>`).join('')}</select></div></section>
  <section class="panel"><div class="table-wrap"><table class="bill-table collect-table"><thead><tr><th>Supplier</th><th>Date</th><th>Category</th><th>Payment date</th><th class="num">Total</th><th>Status</th><th></th></tr></thead><tbody>
  ${rows.map(e=>`<tr class="collect-${e.pay_state.toLowerCase()}"><td><strong>${esc(e.supplier)}</strong><small>${esc(e.number||'no number')}</small>${e.notes?`<small>${esc(e.notes)}</small>`:''}</td><td>${collectDay(e.issue_date)}</td><td>${esc(cats[e.category]||e.category)}${expenseFor(e)?`<small>${esc(expenseFor(e))}</small>`:'<span class="badge amber">No plate</span>'}${e.period_from?`<small>${collectDay(e.period_from)} – ${collectDay(e.period_to)}</small>`:''}</td>
  <td><input type="date" data-expense-due="${e.id}" value="${e.pay_due}" min="${e.issue_date}" aria-label="Payment date of ${esc(e.supplier)} ${esc(e.number)}">${e.pay_due_estimated?'<small>30 days · no date typed</small>':''}</td>
  <td class="num"><strong>${euro(e.total)}</strong></td><td><select class="collect-state ${e.pay_state.toLowerCase()}" data-expense-state="${e.id}" aria-label="Status of ${esc(e.supplier)} ${esc(e.number)}">${EXPENSE_STATES.map(s=>`<option ${s===e.pay_state?'selected':''}>${s}</option>`).join('')}</select>${hint(e)}</td>
  <td class="bill-actions">${e.files.map((f,n)=>`<a class="btn small" href="/api/expense-file?id=${f.id}" target="_blank" rel="noopener" title="${esc(f.name)}">📎 ${f.kind==='pdf'?'PDF':'Photo'}${e.files.length>1?' '+(n+1):''}</a>`).join('')||'<span class="badge amber">No file</span>'}<button type="button" class="btn small" data-expense="edit" data-id="${e.id}">Edit</button></td></tr>`).join('')||`<tr><td colspan="7" class="muted">${billingData.expenses.length?'No invoices here.':'No invoices to pay yet. Add the first one with ＋ Add invoice.'}</td></tr>`}
  </tbody></table></div></section><p class="subtitle">Amounts with IVA. After the payment date a Pending invoice turns Expired by itself.</p>`;}

// Who the invoice is for: tractors, trailers or the company, each with its part of the cost without IVA.
const partWho=p=>p.truck_id?'truck-'+p.truck_id:p.trailer_id?'trailer-'+p.trailer_id:'company';
function partLabel(who){const [kind,id]=who.split('-');return kind==='company'?'Company':(kind==='truck'?state.trucks:state.trailers).find(x=>x.id===Number(id))?.plate||'?';}
const expenseFor=e=>e.parts.length?e.parts.map(p=>partLabel(partWho(p))).join(', '):e.plate||'';
let partSeq=0;
function partRow(who='',amount='',typed=false){const list=(items,kind,hint)=>items.filter(x=>!x.archived_at||who===kind+'-'+x.id).sort((a,b)=>a.plate.localeCompare(b.plate)).map(x=>({id:kind+'-'+x.id,label:x.plate,hint}));
  return `<div class="rectify-line exp-part" ${typed?'data-typed':''}><div class="plate-pick">${searchSelectField('Tractor, trailer or company','part_who_'+(++partSeq),[{id:'company',label:'Company (no plate)'},...list(state.trucks,'truck','Tractor'),...list(state.trailers,'trailer','Trailer')],who,{empty:'No plate chosen',placeholder:'Type the plate…',hiddenAttrs:'data-part="who"'})}</div><input data-part="amount" type="number" step="0.01" value="${amount}" aria-label="Part without IVA" placeholder="€ without IVA"><button type="button" class="link-button" data-part-remove aria-label="Remove line">✕</button></div>`;}
const expenseCost=form=>{const n=k=>Number(form.elements[k].value||0);return billMoney(n('total')+n('irpf')-n('iva'));};
const partRows=form=>[...form.querySelectorAll('.exp-part')];
// Equal parts until an amount is typed by hand; the last cents go to the first lines, so the parts always add up.
function partsUpdate(form,equal=false){const rows=partRows(form),cost=expenseCost(form);if(equal)for(const r of rows)delete r.dataset.typed;
  if(rows.length&&!rows.some(r=>r.dataset.typed!==undefined)){const c=Math.round(cost*100),each=Math.trunc(c/rows.length),rest=Math.abs(c-each*rows.length);rows.forEach((r,n)=>{r.querySelector('[data-part=amount]').value=cost?((each+(n<rest?Math.sign(c):0))/100).toFixed(2):'';});}
  const left=billMoney(cost-rows.reduce((s,r)=>s+Number(r.querySelector('[data-part=amount]').value||0),0)),box=$('#exp-left');
  box.className=rows.length&&left?'exp-hint':'';box.textContent=`Cost without IVA: ${euro(cost)}`+(rows.length?left?` · ⚠ ${euro(left)} left to split`:' · ✓ all split':' · not split: it will not count for any tractor');}
function openExpense(id){const e=billingData.expenses.find(x=>x.id===Number(id))||{files:[]},cats=billingData.expense_categories;
  const suppliers=[...new Set(billingData.expenses.map(x=>x.supplier))].sort((a,b)=>a.localeCompare(b));
  const money=(label,name,attrs='')=>`<div class="field"><label for="exp-${name}">${label}</label><input id="exp-${name}" name="${name}" type="number" step="0.01" value="${e[name]??''}" ${attrs}></div>`;
  showModal(e.id?`${e.supplier} ${e.number}`:'Invoice to pay',`<form id="expense-form">${errorBox}<input type="hidden" name="id" value="${e.id||''}">
  <div class="file-drop"><strong>📎 Drop the PDF or the photo here, or click to choose it</strong><small id="exp-chosen">You can also paste a picture copied from WhatsApp (Ctrl+V).</small><input type="file" data-exp-files multiple accept="application/pdf,image/*" aria-label="PDF or photo of the invoice"></div>
  ${e.files.length?`<div class="expense-files">${e.files.map(f=>`<span><a href="/api/expense-file?id=${f.id}" target="_blank" rel="noopener">📎 ${esc(f.name)}</a> <button type="button" class="link-button" data-expense="file-delete" data-id="${f.id}">✕ Remove</button></span>`).join('')}</div>`:''}
  <div class="form-grid"><div class="field"><label for="exp-supplier">Supplier</label><input id="exp-supplier" name="supplier" maxlength="200" required list="exp-suppliers" autocomplete="off" value="${esc(e.supplier||'')}"><datalist id="exp-suppliers">${suppliers.map(s=>`<option value="${esc(s)}">`).join('')}</datalist><small id="exp-remembered"></small></div>
  <div class="field"><label for="exp-number">Invoice number</label><input id="exp-number" name="number" maxlength="60" autocomplete="off" value="${esc(e.number||'')}"></div>
  <div class="field"><label for="exp-date">Invoice date</label><input id="exp-date" name="issue_date" type="date" required value="${e.issue_date||''}"></div>
  <div class="field"><label for="exp-due">Payment date</label><input id="exp-due" name="due_date" type="date" value="${e.due_date||''}"><small>Empty: 30 days after the invoice date.</small></div>
  <div class="field"><label for="exp-category">Category</label><select id="exp-category" name="category" required>${e.id?'':'<option value="">Choose…</option>'}${Object.entries(cats).map(([k,l])=>`<option value="${k}" ${k===e.category?'selected':''}>${esc(l)}</option>`).join('')}</select></div>
  <div></div>
  ${money('Base (€, without IVA)','base')}<div class="field"><label for="exp-iva_pct">IVA %</label><input id="exp-iva_pct" name="iva_pct" type="number" min="0" max="30" step="0.01" value="${e.id?(e.iva_pct??''):21}"></div>
  ${money('IVA (€)','iva')}${money('IRPF retention (€, optional)','irpf')}${money('Total to pay (€)','total','required')}<div class="field"><label>Check</label><small id="exp-check"></small></div>
  <div class="span-2"><div class="section-title">Who is it for · cost without IVA</div><div id="exp-parts">${(e.parts?.length?e.parts:e.truck_id?[{truck_id:e.truck_id,amount:e.cost}]:e.id?[]:[null]).map(p=>p?partRow(partWho(p),p.amount,(e.parts?.length||0)>1):partRow()).join('')}</div>
  <button type="button" class="btn small" data-part-add>＋ Plate</button> <button type="button" class="btn small" data-part-equal>Split equally</button> <small id="exp-left"></small></div>
  <div class="field"><label for="exp-from">Covers from (insurance, leasing…)</label><input id="exp-from" name="period_from" type="date" value="${e.period_from||''}"><small>Empty: it counts in the month of the invoice. <button type="button" class="link-button" data-period-year>1 year from the invoice date</button></small></div>
  <div class="field"><label for="exp-to">Covers to</label><input id="exp-to" name="period_to" type="date" value="${e.period_to||''}"><small>The cost is shared over these days.</small></div>
  <div class="field span-2"><label for="exp-notes">Notes (optional)</label><input id="exp-notes" name="notes" maxlength="1000" value="${esc(e.notes||'')}"></div></div>
  <div class="form-actions">${e.id?`<button type="button" class="btn danger" data-expense="delete" data-id="${e.id}">Delete</button>`:''}<button type="button" class="btn" data-action="close">Cancel</button><button type="submit" class="btn primary">Save</button></div></form>`,'PAYMENTS · TO PAY');expenseCheck($('#expense-form'));}
// What the last invoice of the same supplier had: category, IVA % and days to pay.
function expenseRemember(form){if(form.elements.id.value)return;const key=expenseKey(form.elements.supplier.value),last=key&&billingData.expenses.find(e=>expenseKey(e.supplier)===key),box=$('#exp-remembered');
  if(!last){box.textContent='';form._supplier='';return;}
  if(form._supplier!==key){form._supplier=key;form.elements.category.value=last.category;if(last.iva_pct!=null)form.elements.iva_pct.value=last.iva_pct;box.textContent='Category, IVA % and days to pay as on the last invoice of this supplier.';expenseAmounts(form);}
  if(last.due_date&&form.elements.issue_date.value&&!form._dueTyped)form.elements.due_date.value=addDays(form.elements.issue_date.value,Math.round((Date.parse(last.due_date)-Date.parse(last.issue_date))/864e5));}
// Base → IVA and total; or only the total typed → base and IVA from it. Every amount can be corrected by hand.
function expenseAmounts(form,changed=''){const f=form.elements,v=n=>f[n].value===''?null:Number(f[n].value),set=(n,x)=>{f[n].value=x.toFixed(2);};
  if(changed==='total'){if(v('base')===null)form._fromTotal=true;}else if(['base','iva','irpf'].includes(changed))form._fromTotal=false;
  if(form._fromTotal){if(v('total')!==null&&v('iva_pct')!==null){const base=billMoney(v('total')/(1+v('iva_pct')/100));set('base',base);set('iva',v('total')-base);}}
  else if(changed!=='total'&&v('base')!==null){if(!['iva','irpf'].includes(changed)&&v('iva_pct')!==null)set('iva',billMoney(v('base')*v('iva_pct')/100));set('total',billMoney(v('base')+(v('iva')||0)-(v('irpf')||0)));}
  expenseCheck(form);}
function expenseCheck(form){partsUpdate(form);const f=form.elements,n=k=>Number(f[k].value||0),box=$('#exp-check');if(f.base.value===''||f.total.value===''){box.textContent='';return;}
  const want=billMoney(n('base')+n('iva')-n('irpf')),ok=Math.abs(want-n('total'))<0.015;box.className=ok?'':'exp-hint';box.textContent=ok?'✓ Base + IVA − IRPF = total':`⚠ Base + IVA − IRPF = ${euro(want)}, not ${euro(n('total'))}`;}
function expenseFiles(input){const names=[...input.files].map(f=>f.name);$('#exp-chosen').textContent=names.length?'✓ '+names.join(', '):'';}
// A photo is made a readable JPEG (longest side 2000 px); a PDF goes as it is.
async function expenseFileData(file){const read=()=>new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result);r.onerror=()=>no(new Error(`${file.name}: the file could not be read.`));r.readAsDataURL(file);});
  if(file.type==='application/pdf'||/\.pdf$/i.test(file.name)){if(file.size>3e6)throw new Error(`${file.name} is too big (maximum 3 MB).`);return 'data:application/pdf;base64,'+String(await read()).split(',')[1];}
  let img;try{img=await createImageBitmap(file,{imageOrientation:'from-image'});}catch(error){throw new Error(`${file.name}: attach a PDF or a photo (JPG, PNG).`);}
  const scale=Math.min(1,2000/Math.max(img.width,img.height)),canvas=document.createElement('canvas');canvas.width=Math.round(img.width*scale);canvas.height=Math.round(img.height*scale);
  const ctx=canvas.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);img.close();return canvas.toDataURL('image/jpeg',.75);}
async function saveExpense(form){const data=formObject(form),code=s=>String(s||'').toUpperCase().replace(/[^A-Z0-9]/g,'');if(!data.id)delete data.id;
  // A line without plate and the only one: not split yet.
  data.parts=partRows(form).map(r=>({who:r.querySelector('[data-part=who]').value,amount:r.querySelector('[data-part=amount]').value}));if(data.parts.length===1&&!data.parts[0].who)data.parts=[];
  // Read the files first: a wrong file stops the save, nothing is left half saved.
  const files=[];for(const file of form.querySelector('[data-exp-files]').files)files.push({name:file.name,file:await expenseFileData(file)});
  const same=billingData.expenses.find(e=>e.id!==Number(data.id)&&expenseKey(e.supplier)===expenseKey(data.supplier)&&(code(data.number)&&code(e.number)?code(e.number)===code(data.number):e.issue_date===data.issue_date&&e.total===Number(data.total)));
  if(same){if(!window.confirm(`This invoice looks already saved: ${same.supplier} ${same.number} · ${collectDay(same.issue_date)} · ${euro(same.total)} · ${same.pay_state}.\n\nSave it anyway?`))return;data.duplicate_ok=true;}
  const result=await api('/api/expense',data);let failed='';
  for(const file of files){try{await api('/api/expense-file',{id:result.id,...file});}catch(error){failed=`${file.name}: ${error.message}`;}}
  $('#modal').close();await loadBilling();if(failed)toast(`The invoice is saved, but not its file. ${failed} Add it again with Edit.`,true);else toast(result.message);}
async function expenseChange(id,body){try{const result=await api('/api/expense-status',{id:Number(id),...body});toast(result.message);}catch(error){toast(error.message,true);}await loadBilling();}

document.addEventListener('click',async event=>{const el=event.target.closest?.('[data-pay-sub],[data-expense-filter],[data-expense]');if(!el)return;
  if(el.dataset.paySub){paySub=el.dataset.paySub;render();return;}if(el.dataset.expenseFilter){expenseState=el.dataset.expenseFilter;render();return;}
  const what=el.dataset.expense,id=Number(el.dataset.id);
  try{if(what==='new')openExpense();else if(what==='edit')openExpense(id);
    else if(what==='delete'){const e=billingData.expenses.find(x=>x.id===id);if(!window.confirm(`Delete ${e.supplier} ${e.number} (${euro(e.total)}) and its files? This cannot be undone.`))return;const result=await api('/api/expense-delete',{id});$('#modal').close();await loadBilling();toast(result.message);}
    else if(what==='file-delete'){if(!window.confirm('Remove this file from the invoice? This cannot be undone.'))return;const result=await api('/api/expense-file-delete',{id});el.closest('span').remove();await loadBilling();toast(result.message);}}
  catch(error){toast(error.message,true);}});
document.addEventListener('input',event=>{const input=event.target;if(input.dataset?.expenseQ!==undefined){expenseQuery=input.value;render();const el=$('#expense-q');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}return;}
  const form=input.closest?.('#expense-form');if(!form)return;if(input.name==='due_date')form._dueTyped=true;if(['supplier','issue_date'].includes(input.name))expenseRemember(form);if(['base','iva_pct','iva','irpf','total'].includes(input.name))expenseAmounts(form,input.name);});
document.addEventListener('change',event=>{const input=event.target,d=input.dataset||{};if(d.expenseCat!==undefined){expenseCategory=input.value;render();return;}if(d.expFiles!==undefined){expenseFiles(input);return;}
  if(d.expenseState)expenseChange(d.expenseState,{state:input.value});
  // A date typed digit by digit: saved when it stops.
  else if(d.expenseDue||d.expensePaid){clearTimeout(input._save);input._save=setTimeout(()=>expenseChange(d.expenseDue||d.expensePaid,d.expenseDue?{due:input.value}:{paid_on:input.value}),1200);}});
document.addEventListener('click',event=>{const el=event.target.closest?.('[data-part-add],[data-part-equal],[data-part-remove],[data-period-year]');if(!el)return;const form=el.closest('#expense-form');if(!form)return;
  if(el.dataset.partAdd!==undefined){$('#exp-parts').insertAdjacentHTML('beforeend',partRow());$('#exp-parts').lastElementChild.querySelector('.search-select-input').focus();}else if(el.dataset.partRemove!==undefined)el.closest('.exp-part').remove();
  else if(el.dataset.periodYear!==undefined){const from=form.elements.issue_date.value;if(!from){toast('Type the invoice date first.',true);return;}const end=new Date(from+'T12:00:00Z');end.setUTCFullYear(end.getUTCFullYear()+1);form.elements.period_from.value=from;form.elements.period_to.value=addDays(end.toISOString().slice(0,10),-1);return;}
  partsUpdate(form,el.dataset.partEqual!==undefined);});
document.addEventListener('input',event=>{const input=event.target,form=input.closest?.('#expense-form');if(form&&input.dataset.part==='amount'){input.closest('.exp-part').dataset.typed='';partsUpdate(form);}});
document.addEventListener('paste',event=>{const form=$('#expense-form'),files=[...(event.clipboardData?.files||[])];if(!form||!files.length)return;event.preventDefault();const input=form.querySelector('[data-exp-files]'),all=new DataTransfer();for(const f of [...input.files,...files])all.items.add(f);input.files=all.files;expenseFiles(input);});
document.addEventListener('submit',async event=>{const form=event.target;if(form.getAttribute?.('id')!=='expense-form')return;event.preventDefault();if(form._busy)return;form._busy=true;const button=$('[type=submit]',form);button.disabled=true;
  try{await saveExpense(form);}catch(error){showError(form,error);}finally{form._busy=false;button.disabled=false;}});
