// Rebuild only when collection data changes, not for each rendered card.
export function firstGroupByService(groups) {
 const result=new Map();
 for(const group of groups)for(const id of group.service_ids)if(!result.has(id))result.set(id,group);
 return result;
}

export function credentialIndex(rows,apps) {
 const appIds=new Set(apps.map(app=>app.id)),byService=new Map(),unlinked=[];
 for(const row of rows){
  let linked=false;
  for(const id of new Set(row.service_ids)){
   if(!appIds.has(id))continue;
   linked=true;
   if(!byService.has(id))byService.set(id,[]);
   byService.get(id).push(row);
  }
  if(!linked)unlinked.push(row);
 }
 return {byService,unlinked,linkedApps:apps.filter(app=>byService.has(app.id))};
}
export function groupCardIndex(apps, groups) {
 const memberships=new Map(), byGroup=new Map(groups.map(g=>[g.id,[]])), byHost=new Map(), ungrouped=[];
 for(const group of groups)for(const id of new Set(group.service_ids)){
  if(!memberships.has(id))memberships.set(id,[]);
  memberships.get(id).push(group.id);
 }
 for(const app of apps){
  if(!byHost.has(app.host))byHost.set(app.host,[]);
  byHost.get(app.host).push(app);
  const ids=memberships.get(app.id);
  if(ids)for(const id of ids)byGroup.get(id).push(app);
  else ungrouped.push(app);
 }
 return {byGroup,byHost,ungrouped};
}
