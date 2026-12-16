'use strict';
// The charts of Analytics › Result per truck. Plain SVG (no inline styles: the page's security policy blocks them);
// every value drawn is also in the tables under them.
const CHART_W=560,chartSigned=v=>(v>0?'+':'')+euro(v),chartShort=v=>Math.abs(v)>=10000?`${Math.round(v/1000)}k`:Math.round(v).toLocaleString('es-ES');
const chartTip=(title,rows)=>`data-tip="${esc([title,...rows].join('\n'))}" tabindex="0" role="img" aria-label="${esc([title,...rows].join(', '))}"`;
// A bar with its data end rounded and the baseline square. Horizontal: from x0 to x1 (either side).
function barAcross(x0,x1,y,h,cls){const w=Math.abs(x1-x0),r=Math.min(4,w,h/2),s=x1<x0?-1:1;return w<.5?'':`<path class="${cls}" d="M${x0} ${y}H${x1-s*r}Q${x1} ${y} ${x1} ${y+r}V${y+h-r}Q${x1} ${y+h} ${x1-s*r} ${y+h}H${x0}Z"/>`;}
function barUp(x,w,y0,y1,cls){const h=y0-y1,r=Math.min(4,h,w/2);return h<.5?'':`<path class="${cls}" d="M${x} ${y0}V${y1+r}Q${x} ${y1} ${x+r} ${y1}H${x+w-r}Q${x+w} ${y1} ${x+w} ${y1+r}V${y0}Z"/>`;}
function chartStep(max,parts=4){const raw=max/parts||1,p=10**Math.floor(Math.log10(raw));return [1,2,2.5,5,10].map(k=>k*p).find(v=>v>=raw);}
const chartLegend=items=>`<div class="chart-legend">${items.map(([cls,text])=>`<span><svg width="10" height="10" aria-hidden="true"><rect width="10" height="10" rx="2" class="${cls}"/></svg>${text}</span>`).join('')}</div>`;
const chartCard=(title,note,body,legend='')=>`<section class="panel chart-card"><h3>${title}</h3><p>${note}</p>${legend}${body}</section>`;
const chartSvg=(height,label,body)=>`<svg class="chart" viewBox="0 0 ${CHART_W} ${height}" role="group" aria-label="${esc(label)}">${body}</svg>`;

function chartMonths(months){const top=20,base=190,left=44,max=Math.max(1,...months.flatMap(m=>[m.income,m.cost])),step=chartStep(max),high=Math.ceil(max/step)*step,y=v=>base-(base-top)*v/high,slot=(CHART_W-left)/months.length,w=Math.min(24,slot/4);
  const grid=[];for(let v=0;v<=high+step/2;v+=step)grid.push(`<line class="${v?'chart-grid':'chart-base'}" x1="${left}" x2="${CHART_W}" y1="${y(v)}" y2="${y(v)}"/><text class="chart-tick" x="${left-6}" y="${y(v)+4}" text-anchor="end">${chartShort(v)}</text>`);
  return chartSvg(246,'Income and costs by month',grid.join('')+months.map((m,n)=>{const mid=left+slot*(n+.5),result=m.income-m.cost;return `<g class="chart-mark" ${chartTip(monthLabel(m.month),[`Income ${euro(m.income)}`,`Costs ${euro(m.cost)}`,`Result ${chartSigned(result)}`,...(m.fuel?[]:['No fuel entered yet'])])}><rect class="chart-hit" x="${mid-slot/2}" y="${top-10}" width="${slot}" height="226"/>${barUp(mid-w-1,w,base,y(m.income),'c-income')}${barUp(mid+1,w,base,y(m.cost),'c-cost')}<text class="chart-label" x="${mid}" y="208" text-anchor="middle">${esc(monthLabel(m.month))}</text><text class="chart-value" x="${mid}" y="225" text-anchor="middle">${chartSigned(Math.round(result)).replace(',00','')}</text>${m.fuel?'':`<text class="chart-tick" x="${mid}" y="240" text-anchor="middle">without fuel</text>`}</g>`;}).join(''));}

function chartResult(trucks){const row=26,left=112,list=[...trucks].sort((a,b)=>b.result_all-a.result_all),max=Math.max(0,...list.map(t=>t.result_all)),min=Math.min(0,...list.map(t=>t.result_all)),from=left+(min<0?82:4),to=CHART_W-84,x=v=>from+(to-from)*(v-min)/((max-min)||1),height=list.length*row+6;
  return chartSvg(height,'Result per tractor',list.map((t,n)=>{const y=n*row+4,v=t.result_all,end=x(v);return `<g class="chart-mark" ${chartTip(t.plate,[`Result ${chartSigned(v)}`,`Income ${euro(t.income+t.to_invoice)}`,`Costs ${euro(t.cost)}`])}><rect class="chart-hit" x="0" y="${n*row}" width="${CHART_W}" height="${row}"/><text class="chart-label" x="0" y="${y+13}">${esc(t.plate.slice(0,15))}</text>${barAcross(x(0),end,y,18,v<0?'c-loss':'c-gain')}<text class="chart-value" x="${v<0?end-6:end+6}" y="${y+13}" text-anchor="${v<0?'end':'start'}">${euro(v)}</text></g>`;}).join('')+`<line class="chart-base" x1="${x(0)}" x2="${x(0)}" y1="0" y2="${height}"/>`);}

function chartCosts(trucks,names){const sums={};for(const t of trucks)for(const [k,v] of Object.entries(t.costs))sums[k]=(sums[k]||0)+v;
  const list=Object.entries(sums).filter(([,v])=>Math.abs(v)>=.005).sort((a,b)=>b[1]-a[1]),total=list.reduce((s,[,v])=>s+v,0),max=Math.max(1,...list.map(([,v])=>v)),row=30,left=136,to=CHART_W-84;
  if(!list.length)return '<p class="muted">No costs this month yet.</p>';
  return chartSvg(list.length*row+4,'Costs by type',list.map(([k,v],n)=>{const y=n*row+5,end=left+(to-left)*Math.max(0,v)/max;return `<g class="chart-mark" ${chartTip(names[k]||k,[euro(v),`${Math.round(v/total*100)} % of the costs`])}><rect class="chart-hit" x="0" y="${n*row}" width="${CHART_W}" height="${row}"/><text class="chart-label" x="0" y="${y+14}">${esc(names[k]||k)}</text>${barAcross(left,end,y,20,'c-cost')}<text class="chart-value" x="${end+6}" y="${y+14}">${euro(v)}</text></g>`;}).join('')+`<line class="chart-base" x1="${left}" x2="${left}" y1="0" y2="${list.length*row+4}"/>`);}

function chartKm(trucks){const list=trucks.filter(t=>t.km>0).map(t=>({...t,in:(t.income+t.to_invoice)/t.km,out:t.cost/t.km})).sort((a,b)=>(b.in-b.out)-(a.in-a.out)),max=Math.max(.01,...list.flatMap(t=>[t.in,t.out])),row=34,left=112,to=CHART_W-70,x=v=>left+(to-left)*Math.max(0,v)/max;
  if(!list.length)return '<p class="muted">No km this month yet.</p>';
  return chartSvg(list.length*row+4,'Income and cost per km',list.map((t,n)=>{const y=n*row+5;return `<g class="chart-mark" ${chartTip(t.plate,[`Income ${euro(t.in)} per km`,`Cost ${euro(t.out)} per km`,`Left ${chartSigned(t.in-t.out)} per km`,km(Math.round(t.km))])}><rect class="chart-hit" x="0" y="${n*row}" width="${CHART_W}" height="${row}"/><text class="chart-label" x="0" y="${y+16}">${esc(t.plate.slice(0,15))}</text>${barAcross(left,x(t.in),y,11,'c-income')}${barAcross(left,x(t.out),y+13,11,'c-cost')}<text class="chart-value" x="${x(t.in)+6}" y="${y+10}">${euro(t.in)}</text><text class="chart-value" x="${x(t.out)+6}" y="${y+23}">${euro(t.out)}</text></g>`;}).join('')+`<line class="chart-base" x1="${left}" x2="${left}" y1="0" y2="${list.length*row+4}"/>`);}

// `trucks`: the tractors shown (our own, or the ones of the typed plate). `trend`: the last months (null: loading).
function fleetCharts(trucks,names,trend){if(!trucks.length)return '';const sum=f=>trucks.reduce((s,t)=>s+f(t),0),income=sum(t=>t.income+t.to_invoice),cost=sum(t=>t.cost),dist=sum(t=>t.km),ids=new Set(trucks.map(t=>t.truck_id)),both=chartLegend([['c-income','Income'],['c-cost','Costs']]);
  const tile=(label,value,note='')=>`<div class="panel chart-tile"><span>${label}</span><strong>${value}</strong><small>${note}</small></div>`;
  const all=fleetFind.trim()?null:trend?.filter(m=>m.month).map(m=>m.trucks.filter(t=>t.own||ids.has(t.truck_id)));
  const months=trend?.map((m,n)=>{const list=all?all[n]:m.trucks.filter(t=>ids.has(t.truck_id)),add=f=>list.reduce((s,t)=>s+f(t),0);return {month:m.month,income:add(t=>t.income),cost:add(t=>t.cost),fuel:add(t=>t.fuel)};});
  return `<div class="chart-tiles">${tile('Income',euro(income),'invoiced + to invoice')}${tile('Costs',euro(cost),'entered until now')}${tile('Result',fleetMoney(income-cost),income?`${Math.round((income-cost)/income*100)} % of the income`:'')}${tile('Income per km',dist?euro(income/dist):'—',dist?`cost per km ${euro(cost/dist)}`:'')}</div>
  <div class="chart-grid-2">${chartCard('Month by month','Income, costs and the result under each month.',months?chartMonths(months):'<p class="muted">Calculating the months…</p>',both)}
  ${chartCard('Where the money goes','Costs of these tractors in the month, by type.',chartCosts(trucks,names))}
  ${chartCard('Result per tractor','What is left of each tractor’s income after its costs.',chartResult(trucks))}
  ${chartCard('Each kilometre','Income and cost per loaded km, best margin first. Short local trips always earn more per km.',chartKm(trucks),both)}</div>`;}

let chartTipBox=null;
function chartTipShow(mark,x,y){if(!chartTipBox){chartTipBox=document.createElement('div');chartTipBox.className='chart-tip';document.body.append(chartTipBox);}
  const [title,...rows]=mark.dataset.tip.split('\n');chartTipBox.textContent='';for(const [tag,text] of [['small',title],...rows.map(r=>['div',r])]){const el=document.createElement(tag);el.textContent=text;chartTipBox.append(el);}
  chartTipBox.hidden=false;const box=chartTipBox.getBoundingClientRect();chartTipBox.style.left=Math.max(8,Math.min(x+14,innerWidth-box.width-8))+'px';chartTipBox.style.top=Math.max(8,Math.min(y+14,innerHeight-box.height-8))+'px';}
const chartTipHide=()=>{if(chartTipBox)chartTipBox.hidden=true;};
document.addEventListener('pointermove',event=>{const mark=event.target.closest?.('.chart-mark');if(mark)chartTipShow(mark,event.clientX,event.clientY);else chartTipHide();});
document.addEventListener('focusin',event=>{const mark=event.target.closest?.('.chart-mark');if(mark){const r=mark.getBoundingClientRect();chartTipShow(mark,r.left+r.width/2,r.top+r.height/2);}else chartTipHide();});
document.addEventListener('scroll',chartTipHide,true);
