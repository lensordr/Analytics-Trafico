'use strict';
// Shared state, formatting helpers, form fields, API calls, refresh and page routing.
const $ = (s, root=document) => root.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state, view='dispatch', selectedDay='', period=1, toastTimer, filterTimer;
let upcomingData=null;
const filters={plate:'',loading:'',unloading:'',operation:'',status:''};
const names={dispatch:'Planning',trailerboard:'Trailers',clientboard:'Clients and prices',billing:'Billing',requests:'Client requests',clients:'Clients',datacheck:'Data to complete',planner:'Daily planning',map:'Map',analytics:'Analytics',trailers:'Trailers',trucks:'Tractors',maintenance:'Maintenance',workshop:'Workshop',drivers:'Drivers & carriers',locations:'Saved locations',materials:'Materials',tariffs:'Tariffs',carriers:'Carriers',itv:'ITV',settings:'Settings & backup'};
// Default time at a loading or unloading point (hours); trailer swaps default to 0.5 h.
const DEFAULT_HANDLING_HOURS=2;
const localParts = value => value ? String(value).slice(0,16) : '';
const dayOf = value => value ? String(value).slice(0,10) : '';
const addDays=(day,n)=>new Date(Date.parse(day+'T12:00:00Z')+n*86400000).toISOString().slice(0,10);
const formatDay=(day,full=false)=>new Intl.DateTimeFormat('en-GB',{weekday:full?'long':'short',day:'numeric',month:full?'long':'short',timeZone:'UTC'}).format(new Date(day+'T12:00:00Z'));
const formatTime=value=>value?new Intl.DateTimeFormat('en-GB',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Madrid'}).format(new Date(value)):'—';
const formatDate=value=>value?formatDay(dayOf(value))+' · '+formatTime(value):'—';
// A stop or order planned only by day (the app set its hour): the hour is never shown.
const planDate=(value,dayOnly)=>value&&dayOnly?formatDay(dayOf(value)):formatDate(value);
const stopDate=s=>planDate(s.planned_at,s.day_only);
const lastStopDayOnly=o=>!!o.stops?.at(-1)?.day_only;
const hours=value=>Number(value).toLocaleString('en-GB',{maximumFractionDigits:1})+' h';
const km=value=>value==null?'Unknown':Number(value).toLocaleString('en-GB',{maximumFractionDigits:1})+' km';
const getLocation=id=>state.locations.find(x=>x.id===Number(id));
const placeLabel=p=>p?`${p.city} · ${p.company} · ${p.postal_code}, ${p.country}`:'Unknown location';
const locationHtml=id=>{const p=getLocation(id);return p?`<div class="place"><strong>${esc(p.city)} <span class="muted">${esc(p.postal_code)}</span></strong><small>${esc(p.company)} · ${esc(p.country)}</small></div>`:'—';};
const badge=(value,kind='')=>`<span class="badge ${kind}">${esc(value)}</span>`;
const errorBox='<div class="form-error" role="alert"></div>';
const options=(items,value,label,empty='Choose…')=>`<option value="">${esc(empty)}</option>`+items.map(item=>`<option value="${item.id}" ${Number(value)===item.id?'selected':''}>${esc(label(item))}</option>`).join('');
const field=(label,name,value='',type='text',attrs='',hint='')=>`<div class="field"><label for="f-${name}">${esc(label)}</label><input id="f-${name}" name="${name}" type="${type}" value="${esc(value)}" ${attrs}>${hint?`<small>${hint}</small>`:''}</div>`;
const selectField=(label,name,body)=>`<div class="field"><label for="f-${name}">${label}</label><select id="f-${name}" name="${name}">${body}</select></div>`;
const notice=(message,warning=false)=>`<div class="notice ${warning?'warning':''}">${message}</div>`;
const locationKinds=[['Client','Client · gives loads'],['Warehouse','Warehouse / depot · gives loads'],['Other','Other · may give loads'],['Unloading only','Unloading only'],['Parking','Parking / truck stop']];
// Default loading time for a truck's next order: the chosen time, or later if the truck is still busy then.
const truckFreeFrom=(truckId,wanted)=>{const latest=state.orders.filter(o=>o.truck_id===truckId&&o.status!=='Cancelled').map(o=>o.available_at).sort((a,b)=>Date.parse(b)-Date.parse(a))[0];return latest&&Date.parse(latest)>new Date(wanted).getTime()?localParts(latest):wanted;};
const contactResults=['Had a load','No load now','No answer','Call back later'];
const kindLabel=kind=>(locationKinds.find(([value])=>value===(kind||'Client'))||[,kind])[1].split(' · ')[0];
const telHref=phone=>'tel:'+String(phone).replace(/[^\d+]/g,'');
const contactLines=p=>{const parts=[p.contact_name?esc(p.contact_name):'',p.phone?`<a href="${esc(telHref(p.phone))}">☎ ${esc(p.phone)}</a>`:'',p.email?`<a href="mailto:${esc(p.email)}">✉ ${esc(p.email)}</a>`:''].filter(Boolean);return (parts.length?`<p class="contact-line">${parts.join(' · ')}</p>`:'')+(p.notes?`<p class="contact-notes">${esc(p.notes)}</p>`:'');};
const lastContactLine=c=>c?`<p class="last-contact ${c.result==='Had a load'?'good':''}">Last contact ${formatDate(c.at)} · <strong>${esc(c.result)}</strong>${c.note?' · '+esc(c.note):''}</p>`:'';
const empty=(title,message,action='',label='')=>`<div class="empty"><div class="empty-symbol">▦</div><h3>${title}</h3><div>${message}</div>${action?`<button class="btn primary" data-action="${action}">${label}</button>`:''}</div>`;

function toast(message,error=false){const el=$('#toast');el.textContent=message;el.className=error?'error':'';el.style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.style.display='none',6500);}
async function api(path,data){const response=await fetch(path,{method:data?'POST':'GET',headers:data?{'Content-Type':'application/json','X-CSRF-Token':state.token}:{},body:data?JSON.stringify(data):undefined});if(response.status===401){location.href='/login';throw new Error('Please sign in again.');}const result=await response.json();if(!response.ok){const error=new Error(result.error||'Request failed');error.status=response.status;throw error;}return result;}
// The app state, asked again only when it changed (the server answers 304 otherwise). Returns true when new data came.
let stateTag='';
// The open page and the Billing filters stay after a refresh of this tab (sessionStorage: a new tab starts clean).
const PAGE_KEY='mtPage';
function savePage(){try{sessionStorage.setItem(PAGE_KEY,JSON.stringify({view,billingTab,billingMonth,billingQuery}));}catch(error){}}
function restorePage(){try{const p=JSON.parse(sessionStorage.getItem(PAGE_KEY)||'null');if(!p)return;if(names[p.view])view=p.view;
  if(typeof p.billingTab==='string')billingTab=p.billingTab;if(typeof p.billingMonth==='string')billingMonth=p.billingMonth;if(typeof p.billingQuery==='string')billingQuery=p.billingQuery;}catch(error){}}
async function loadState(){const response=await fetch('/api/state',{headers:stateTag&&state?{'If-None-Match':stateTag}:{}});if(response.status===401){location.href='/login';throw new Error('Please sign in again.');}
  if(response.status===304){state.now=dispatchStamp(Date.now());return false;}const result=await response.json();if(!response.ok)throw new Error(result.error||'Request failed');stateTag=response.headers.get('ETag')||'';state=result;return true;}
async function refresh(){await loadState();const logout=$('#logout');if(logout){logout.hidden=!state.auth;logout.innerHTML='<span>⎋</span> Sign out'+(state.user?' · '+esc(state.user):'');}const avatar=$('.avatar');if(avatar&&state.user){avatar.title='Signed in as '+state.user;}if(!selectedDay)selectedDay=dayOf(state.now);$('#today-label').textContent=formatDay(dayOf(state.now),true);$('#nav-count').textContent=state.orders.filter(x=>x.status==='Planned'||x.status==='In transit').length;if(state.storage==='turso'){$('#storage-title').textContent='Cloud workspace';$('#storage-detail').textContent='Turso · Synced to the cloud';}applyRole();render();}
function navigate(next){if(isService()&&!SERVICE_VIEWS.includes(next))return;if(next!=='maintenance')kmEditing=false;view=next;render();$('#main').focus();if(next==='billing')loadBilling();}
function heading(title,subtitle,action='',label=''){return `<div class="heading"><div><div class="eyebrow">MALCOMTRANS / ${isService()?'SERVICE':'OPERATIONS'}</div><h1>${title}</h1><p class="subtitle">${subtitle}</p></div>${action?`<div class="actions"><button class="btn primary" data-action="${action}">＋ ${label}</button></div>`:''}</div>`;}
function render(){savePage();updateBillingCount();updateAlertCount();updateItvCount();updateServiceCount();updateWorkshopCount();updateDataCount();updateRequestCount();for(const el of document.querySelectorAll('.nav'))el.classList.toggle('active',el.dataset.view===view);$('#breadcrumb').textContent=names[view];document.body.classList.toggle('dk-page',['dispatch','trailerboard','clientboard'].includes(view));$('#main').innerHTML=view==='dispatch'?dispatchView():view==='trailerboard'?trailerBoardView():view==='clientboard'?clientBoardView():view==='billing'?billingView():view==='requests'?requestsView():view==='clients'?clientsView():view==='datacheck'?dataCheckView():view==='planner'?plannerView():view==='map'?mapView_():view==='settings'?settingsView():view==='analytics'?fleetTabs()+(fleetMode==='fuel'?fuelView():fleetMode?fleetView():analyticsView()):view==='itv'?itvView():view==='maintenance'?maintenanceView():view==='materials'?materialsView():view==='tariffs'?tariffsView():view==='carriers'?carriersView():view==='workshop'?workshopView():directoryView();if(state.safety_warnings?.length)$('#main').insertAdjacentHTML('afterbegin',notice(state.safety_warnings.map(esc).join('<br>'),true));if(view==='map')drawFleetMap();if(view==='planner')placeTimeline();if(view==='datacheck')geoProgress();}

function updateDataCount(){const el=$('#nav-data');if(!el||!state)return;const n=dataCheckCount();el.hidden=!n;el.textContent=n;el.className='soon';el.title=`${n} items to complete`;}
