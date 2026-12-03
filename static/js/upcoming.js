'use strict';
// Shared helpers: week start, dispatch clock (Europe/Madrid), loaded trailers waiting, a load's final trailer.
function weekStart(day){const weekday=new Date(day+'T12:00:00Z').getUTCDay();return addDays(day,-((weekday+6)%7));}
// Dispatch-clock (Europe/Madrid) helpers.
function dispatchParts(ms){return Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Madrid',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date(ms)).filter(p=>p.type!=='literal').map(p=>[p.type,p.value]));}
function dispatchMidnight(day){const desired=Date.parse(day+'T00:00:00Z');let instant=desired;for(let i=0;i<3;i++){const p=dispatchParts(instant);const wall=Date.UTC(+p.year,+p.month-1,+p.day,+p.hour,+p.minute);instant+=desired-wall;}return instant;}
function dispatchStamp(ms){const p=dispatchParts(ms),wall=Date.UTC(+p.year,+p.month-1,+p.day,+p.hour,+p.minute),offset=Math.round((wall-ms)/60000),pad=n=>String(n).padStart(2,'0');return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}${offset<0?'-':'+'}${pad(Math.floor(Math.abs(offset)/60))}:${pad(Math.abs(offset)%60)}`;}
// Loaded trailers that wait for a tractor: a tractor change with no tractor chosen yet, or a trailer left loaded at a swap.
function waitingTrailers(){const list=(upcomingData?.waiting||[]).map(w=>({...w,kind:'relay'}));
  for(const t of state.trailers||[]){if(!t.active||t.archived_at||!t.parked_location_id)continue;const cargo=parkedTrailerCargo(t.id);if(!cargo?.order)continue;
    const taken=state.orders.some(o=>o.status!=='Cancelled'&&o.trailer_id===t.id&&Date.parse(o.pickup_at)>=Date.parse(cargo.at));if(taken)continue;
    list.push({kind:'parked',trailer:t.plate,trailer_id:t.id,location:getLocation(t.parked_location_id),from:t.parked_at||cargo.at,left:true,unloading:getLocation(cargo.unloading?.location_id),number:cargo.order.number,order_id:cargo.order.id});}
  return list.sort((a,b)=>Date.parse(a.from)-Date.parse(b.from));}
const finalTrailerId=o=>{const swaps=orderStops(o).filter(s=>s.kind==='Trailer swap');return swaps.length?swaps[swaps.length-1].pick_trailer_id:o.trailer_id;};
