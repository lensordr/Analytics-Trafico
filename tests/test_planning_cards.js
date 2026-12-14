// Run with: node tests/test_planning_cards.js
// Daily planning ⚠ on an overlapping card, and the order form's trailer/driver proposal at the chosen pickup time.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const root=path.join(__dirname,'../static'),context=vm.createContext({console,document:{addEventListener(){}}});
for(const name of [...fs.readFileSync(path.join(root,'index.html'),'utf8').matchAll(/src="\/js\/([a-z-]+\.js)"/g)].map(m=>m[1]).filter(n=>n!=='events.js'))vm.runInContext(fs.readFileSync(path.join(root,'js',name),'utf8'),context);
const value=expression=>JSON.parse(vm.runInContext(`JSON.stringify(${expression})`,context));
const order=(id,number,trailer_id,driver_id,pickup,end,extra={})=>({id,number,truck_id:1,driver_id,trailer_id,trailer:'',status:'Completed',pickup_at:pickup,available_at:end,stops:[],...extra});
vm.runInContext(`state=${JSON.stringify({trucks:[{id:1,plate:'1812MKN',trailer_id:30,driver_id:7}],trailers:[{id:10,plate:'R9025BDR'},{id:20,plate:'E0309F'},{id:30,plate:'X2'}],
  drivers:[],locations:[],overlaps:{5:['16225','16226']},orders:[
  order(1,'16200',10,7,'2030-03-04T08:00:00+01:00','2030-03-04T12:00:00+01:00'),
  order(2,'16201',20,8,'2030-03-05T08:00:00+01:00','2030-03-05T12:00:00+01:00')]})};`,context);

// 3. A card whose order overlaps another one shows ⚠ with the other orders in its tooltip; the others show nothing.
assert.match(value('ptOverlap({id:5})'),/⚠/);
assert.match(value('ptOverlap({id:5})'),/Overlaps with 16225, 16226/);
assert.equal(value('ptOverlap({id:6})'),'');

// 8. The tractor's trailer and driver at the chosen pickup: those of its latest trip before then, not today's.
assert.deepEqual(value(`truckAt(state.trucks[0],'2030-03-04T15:00')`),{trailer_id:10,driver_id:7});
assert.deepEqual(value(`truckAt(state.trucks[0],'2030-03-06T09:00')`),{trailer_id:20,driver_id:8});
// No trip before it, or no time chosen yet: its current trailer and driver.
assert.deepEqual(value(`truckAt(state.trucks[0],'2030-03-01T09:00')`),{trailer_id:30,driver_id:7});
assert.deepEqual(value(`truckAt(state.trucks[0],'')`),{trailer_id:30,driver_id:7});
console.log('Planning card checks passed: overlap ⚠ with tooltip, trailer/driver proposed at the pickup time.');
