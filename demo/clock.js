'use strict';
// Test version only: the page's clock runs with the server's (5 January 2027), and a bar says this is not the real app.
(()=>{const offset=Number(document.currentScript.dataset.offset)||0,Real=Date;
  class Shifted extends Real{constructor(...a){if(a.length)super(...a);else super(Real.now()+offset);}static now(){return Real.now()+offset;}}
  window.Date=Shifted;
  addEventListener('DOMContentLoaded',()=>{const bar=document.createElement('div');bar.className='demo-bar';
    bar.innerHTML='<span><b>Test version</b> · nothing here reaches the real app</span><button type="button">Start over with fresh test data</button>';
    bar.querySelector('button').onclick=async()=>{if(!confirm('Delete everything you tried here and start again?'))return;const r=await fetch('/demo/reset',{method:'POST',headers:{'X-CSRF-Token':state.token,'Content-Type':'application/json'},body:'{}'});if(r.ok)location.reload();else alert('Could not start over.');};
    document.body.append(bar);});})();
