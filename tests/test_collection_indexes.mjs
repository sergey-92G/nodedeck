import assert from 'node:assert/strict';
import {performance} from 'node:perf_hooks';
import {firstGroupByService,credentialIndex,groupCardIndex} from '../ui-prototype/src/collectionIndexes.mjs';

const apps=Array.from({length:2000},(_,i)=>({id:i+1,host:`192.0.2.${i%100}`}));
const rows=apps.map(a=>({id:a.id,service_ids:[a.id]}));
rows.push({id:3001,service_ids:[]},{id:3002,service_ids:[9999]},{id:3003,service_ids:[1,1,2]});
const groups=Array.from({length:100},(_,i)=>({id:i,service_ids:apps.slice(i*20,i*20+20).map(a=>a.id)}));
groups.push({id:100,service_ids:[1]});
function before(){
 const linkedApps=apps.filter(a=>rows.some(r=>r.service_ids.includes(a.id)));
 const unlinked=rows.filter(r=>!apps.some(a=>r.service_ids.includes(a.id)));
 const byService=new Map(linkedApps.map(a=>[a.id,rows.filter(r=>r.service_ids.includes(a.id))]));
 const memberships=apps.map(a=>groups.find(g=>g.service_ids.includes(a.id)));
 return {linkedApps,unlinked,byService,memberships};
}
function after(){const index=credentialIndex(rows,apps),members=firstGroupByService(groups);return {...index,memberships:apps.map(a=>members.get(a.id))};}
assert.deepEqual(after(),before());
assert.deepEqual(credentialIndex(rows,[]).unlinked,rows);
assert.equal(firstGroupByService(groups).get(1).id,0);
const indexed=groupCardIndex(apps,groups);
for(const group of groups)assert.deepEqual(indexed.byGroup.get(group.id),apps.filter(a=>group.service_ids.includes(a.id)));
for(const host of indexed.byHost.keys())assert.deepEqual(indexed.byHost.get(host),apps.filter(a=>a.host===host));
assert.deepEqual(indexed.ungrouped,apps.filter(a=>!groups.some(g=>g.service_ids.includes(a.id))));
assert.deepEqual(groupCardIndex(apps,[]).ungrouped,apps);
assert.equal(groupCardIndex(apps,[{id:1,service_ids:[1,1]}]).byGroup.get(1).length,1);
assert.deepEqual(groupCardIndex([],groups).byGroup.get(0),[]);
function measure(fn){const samples=[];for(let i=0;i<12;i++){const start=performance.now();fn();if(i>1)samples.push(performance.now()-start);}return samples.sort((a,b)=>a-b)[Math.floor(samples.length/2)];}
console.log(JSON.stringify({cards:apps.length,credentials:rows.length,before_ms:measure(before),after_ms:measure(after)}));
