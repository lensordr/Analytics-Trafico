// Run with: node tests/test_tariff_requests.js
// Order form and client requests: an inactive tariff stays on an edited order; a request applies a tariff only when clear.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const root=path.join(__dirname,'../static'),context=vm.createContext({console,document:{addEventListener(){}}});
for(const name of [...fs.readFileSync(path.join(root,'index.html'),'utf8').matchAll(/src="\/js\/([a-z-]+\.js)"/g)].map(m=>m[1]).filter(n=>n!=='events.js'))vm.runInContext(fs.readFileSync(path.join(root,'js',name),'utf8'),context);
const value=expression=>JSON.parse(vm.runInContext(`JSON.stringify(${expression})`,context));
vm.runInContext(`state={tariffs:[{id:1,client_id:9,from_id:1,to_id:2,via:'',basis:'trip',rate:400,active:0}],locations:[],orders:[]};
var box={innerHTML:''};
function fakeForm(values){const elements={};for(const [k,v] of Object.entries(values))elements[k]={value:v};
  return {elements,querySelector:s=>s==='#tariff-box'?box:null,querySelectorAll:()=>[]};}`,context);

// 4. Edit of a planned order whose tariff was made inactive: tariff, rate and basis stay.
vm.runInContext(`form=fakeForm({tariff_id:'1',rate:'400',rate_basis:'trip',client_id:'9',loading_id:'1',unloading_id:'2'});syncTariffBox(form);`,context);
assert.deepEqual(value('[form.elements.tariff_id.value,form.elements.rate.value,form.elements.rate_basis.value]'),['1','400','trip']);
// ... but a changed route or client clears them.
vm.runInContext(`form.elements.unloading_id.value='3';syncTariffBox(form);`,context);
assert.deepEqual(value('[form.elements.tariff_id.value,form.elements.rate.value,form.elements.rate_basis.value]'),['','','']);
vm.runInContext(`form=fakeForm({tariff_id:'1',rate:'400',rate_basis:'trip',client_id:'8',loading_id:'1',unloading_id:'2'});syncTariffBox(form);`,context);
assert.equal(value('form.elements.tariff_id.value'),'');

// 5. A request applies a tariff only without stops between and only when exactly one active tariff fits.
const request='{client_id:9,from_id:1,to_id:2}';
vm.runInContext(`state.tariffs=[{id:2,client_id:9,from_id:1,to_id:2,via:'',basis:'trip',rate:400,active:1}]`,context);
assert.equal(value(`requestAutoTariff(${request})?.id`),2);
vm.runInContext(`state.tariffs.push({id:3,client_id:9,from_id:1,to_id:2,via:'',basis:'loading_t',rate:20,active:1})`,context);
assert.equal(value(`requestAutoTariff(${request})`),null);
vm.runInContext(`state.tariffs=[{id:4,client_id:9,from_id:1,to_id:2,via:'[{"kind":"Loading","location_id":5}]',basis:'trip',rate:550,active:1}]`,context);
assert.equal(value(`requestAutoTariff(${request})`),null);
assert.equal(value(`requestAutoTariff({...${request},tariff_id:4})`),null);
console.log('Tariff form/request checks passed: inactive tariff kept on edit, cleared on route/client change, request tariff only when clear.');
