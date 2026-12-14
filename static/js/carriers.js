'use strict';
// Carriers: who drives for us (autónomos, transport companies), with which tractors, and their company data.
// Each driver is linked to its carrier (drivers.carrier_id → state.carriers); old unlinked drivers go by their text.
let carrierQuery='',carrierOld=false;
const carrierKey=v=>String(v||'').trim().toLowerCase();
const isOwnCarrier=name=>/malcom/i.test(name||'');
// The firm shown for a driver: its linked carrier's name, else the text written on it.
const driverFirm=d=>(state.carriers||[]).find(c=>c.id===d.carrier_id)?.name||d.carrier||'MalcomTrans';
// A driver whose firm is neither MalcomTrans nor a saved carrier: pay, Excel and issuer go by a text nobody checks.
const firmUnlinked=d=>!d.carrier_id&&!isOwnCarrier(d.carrier||'MalcomTrans');
// Drivers form: the firm is picked from Carriers ("own" = MalcomTrans, no carrier row). An old unlinked text stays
// selectable as it is until a carrier is chosen.
function carrierPicker(d){const own=isOwnCarrier(d.carrier||'MalcomTrans'),value=d.carrier_id||(own?'own':'keep');
  const entries=[{id:'own',label:own&&d.carrier?d.carrier:'MalcomTrans',value:own&&d.carrier?d.carrier:'MalcomTrans',hint:'Own company'},
    ...(value==='keep'?[{id:'keep',label:d.carrier,value:d.carrier,hint:'⚠ Not in Carriers: choose the carrier'}]:[]),
    ...[...(state.carriers||[])].sort((a,b)=>a.name.localeCompare(b.name)).map(c=>({id:c.id,label:c.name,value:c.name,hint:[c.kind,c.legal_name&&c.legal_name!==c.name?c.legal_name:''].filter(Boolean).join(' · ')}))];
  return searchSelectField('Carrier / company','carrier_id',entries,value,{snapshotName:'carrier',required:true,empty:'Choose the carrier',placeholder:'Search a carrier…',noResults:'No matching carrier. Add its company data in Carriers first.'});}
function carrierList(){const map=new Map();const entry=name=>{const k=carrierKey(name);if(!k)return null;if(!map.has(k))map.set(k,{name:String(name).trim(),data:null,drivers:[],trucks:[]});return map.get(k);};
  for(const d of state.drivers||[]){const e=entry(driverFirm(d));e.drivers.push(d);}
  for(const c of state.carriers||[]){const e=entry(c.name);e.data=c;e.name=c.name;}
  for(const e of map.values()){const ids=new Set(e.drivers.filter(d=>d.active).map(d=>d.id));e.trucks=(state.trucks||[]).filter(t=>!t.archived_at&&ids.has(t.driver_id));e.active=ids.size>0;}
  return [...map.values()].sort((a,b)=>isOwnCarrier(b.name)-isOwnCarrier(a.name)||b.active-a.active||a.name.localeCompare(b.name));}
function carrierMissing(e){const c=e.data||{};return [['nif','NIF/CIF'],['email','email'],['phone','phone'],['address','address']].filter(([k])=>!c[k]).map(([,l])=>l);}
function carrierCard(e){const c=e.data||{},own=isOwnCarrier(e.name),missing=carrierMissing(e);
  const place=[c.address,[c.postal_code,c.city].filter(Boolean).join(' '),c.province&&c.province!==c.city?c.province:'',c.country].filter(Boolean).join(', ');
  const line=(label,value)=>value?`<div><span>${label}</span><strong>${value}</strong></div>`:'';
  const drivers=e.drivers.filter(d=>d.active),inactive=e.drivers.length-drivers.length;
  return `<article class="panel carrier-card ${e.active?'':'inactive'}"><div class="carrier-head"><div><h3>${esc(e.name)}</h3>${c.legal_name&&carrierKey(c.legal_name)!==carrierKey(e.name)?`<small>${esc(c.legal_name)}</small>`:''}</div>
    <div class="carrier-badges">${own?badge('Own company'):''}${c.kind?badge(c.kind,'gray'):''}${e.active?'':badge('No active driver','gray')}${missing.length&&!own?`<span class="badge amber" title="Missing: ${esc(missing.join(', '))}">Missing ${esc(missing.join(', '))}</span>`:''}</div></div>
    <div class="carrier-body"><div class="carrier-company">${line('NIF / CIF',esc(c.nif||''))}${line('Email',c.email?`<a href="mailto:${esc(c.email)}">${esc(c.email)}</a>`:'')}${line('Phone',esc(c.phone||''))}${line('Contact',esc(c.contact_name||''))}${line('Address',esc(place))}${line('IBAN',esc(c.iban?ibanGroups(c.iban):''))}${c.notes?`<p class="subtitle">${esc(c.notes)}</p>`:''}${e.data?'':'<p class="subtitle">No company data yet.</p>'}</div>
    <div class="carrier-fleet"><div><span>Drivers <b>${drivers.length}</b></span>${drivers.map(d=>`<div>${esc(d.name)}${d.phone?` <small>${esc(d.phone)}</small>`:''}</div>`).join('')||'<small>—</small>'}${inactive?`<small>+ ${inactive} inactive</small>`:''}</div>
    <div><span>Tractors <b>${e.trucks.length}</b></span>${e.trucks.map(t=>`<div>${esc(t.plate)}${t.trailer?` <small>${esc(t.trailer)}</small>`:''}</div>`).join('')||'<small>—</small>'}</div></div></div>
    <div class="actions"><button type="button" class="btn small" data-action="carrier-edit" data-name="${esc(e.name)}">${e.data?'Edit company data':'＋ Add company data'}</button></div></article>`;}
const ibanGroups=v=>String(v||'').replace(/\s+/g,'').toUpperCase().replace(/(.{4})/g,'$1 ').trim();
function carriersView(){const all=carrierList(),q=searchNorm(carrierQuery);
  const match=e=>!q||q.split(' ').filter(Boolean).every(w=>searchNorm([e.name,e.data?.legal_name,e.data?.nif,e.data?.email,e.data?.phone,e.data?.city,...e.drivers.map(d=>d.name),...e.trucks.map(t=>t.plate)].filter(Boolean).join(' ')).includes(w));
  const shown=all.filter(match),active=shown.filter(e=>e.active),old=shown.filter(e=>!e.active);
  const missing=all.filter(e=>e.active&&!isOwnCarrier(e.name)&&!e.data?.nif).length;
  return heading('Carriers','Who drives for us: autónomos and transport companies, their drivers, tractors and company data.')+
  `<section class="panel padded carrier-tools"><div class="field"><label for="carrier-q">Search</label><input id="carrier-q" type="search" value="${esc(carrierQuery)}" placeholder="Carrier, NIF, email, driver or tractor" autocomplete="off"></div><p class="subtitle">${active.length} working with us now${missing?` · ${missing} without NIF/CIF`:''}. The list comes from the carrier written on each driver (Drivers & carriers).</p></section>
  <div class="carrier-grid">${active.map(carrierCard).join('')||empty('No carrier found','Change the search.')}</div>
  ${old.length?`<details class="panel padded carrier-old" ${carrierOld?'open':''}><summary>Not working with us now <b>${old.length}</b> · no active driver</summary><div class="carrier-grid">${old.map(carrierCard).join('')}</div></details>`:''}`;}
function openCarrier(name){const c=(state.carriers||[]).find(x=>carrierKey(x.name)===carrierKey(name))||{name,country:''};
  const kinds=['','Autónomo','Empresa'].map(k=>`<option value="${k}" ${c.kind===k?'selected':''}>${k||'Not set'}</option>`).join('');
  showModal(c.id?'Company data':'Add company data',`<form id="carrier-form">${errorBox}<input type="hidden" name="id" value="${c.id||''}"><input type="hidden" name="name" value="${esc(c.name)}">
  <p class="subtitle">Carrier <strong>${esc(c.name)}</strong> · the name written on its drivers (change it there).</p><div class="form-grid">
  ${selectField('Type','kind',kinds)}${field('Company / legal name','legal_name',c.legal_name||'','text','maxlength="200"')}${field('NIF / CIF','nif',c.nif||'','text','maxlength="30"')}${field('Email','email',c.email||'','email','maxlength="200"')}${field('Phone','phone',c.phone||'','text','maxlength="60"')}${field('Contact person','contact_name',c.contact_name||'','text','maxlength="200"')}
  <div class="span-2">${field('Address','address',c.address||'','text','maxlength="300"')}</div>${field('Postal code','postal_code',c.postal_code||'','text','maxlength="20"')}${field('City','city',c.city||'','text','maxlength="100"')}${field('Province / state','province',c.province||'','text','maxlength="100"')}${field('Country','country',c.country||'','text','maxlength="60"')}
  <div class="span-2">${field('IBAN (optional, to pay them)','iban',c.iban?ibanGroups(c.iban):'','text','maxlength="42"')}</div><div class="field span-2"><label for="f-carrier-notes">Notes (optional)</label><textarea id="f-carrier-notes" name="notes" maxlength="2000">${esc(c.notes||'')}</textarea></div></div>
  <div class="form-actions">${c.id?`<button type="button" class="btn danger" data-action="carrier-delete" data-id="${c.id}">Remove company data</button>`:''}<button type="button" class="btn" data-action="close">Cancel</button><button class="btn primary" type="submit">Save</button></div></form>`,'CARRIERS');}
document.addEventListener('input',event=>{if(event.target.id!=='carrier-q')return;carrierQuery=event.target.value;render();const el=$('#carrier-q');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}});
document.addEventListener('toggle',event=>{if(event.target.classList?.contains('carrier-old'))carrierOld=event.target.open;},true);
