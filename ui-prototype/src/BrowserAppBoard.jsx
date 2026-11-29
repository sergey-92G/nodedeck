import React,{useId,useState} from 'react';
import {ChevronDown,ChevronRight,FolderOpen,Server} from 'lucide-react';
import {AvailabilityLed,groupAvailability} from './Availability';

export function BrowserAppBoard({apps,groups,renderCard}){
 const [mode,setMode]=useState('ip'),[collapsed,setCollapsed]=useState({});
 const boardId=useId();
 const flat=mode==='ip'
  ? [...new Set(apps.map(app=>app.host))].sort((a,b)=>String(a).localeCompare(String(b),undefined,{numeric:true})).map(host=>({id:host,name:host||'Без IP',apps:apps.filter(app=>app.host===host)}))
  : [...groups.map(group=>({id:group.id,parent:group.parent_id,name:group.name,apps:apps.filter(app=>group.service_ids.includes(app.id))})),{id:'ungrouped',name:'Без группы',apps:apps.filter(app=>!groups.some(group=>group.service_ids.includes(app.id)))}];
 function branch(group,ancestors=[]){
  const children=flat.filter(child=>child.parent===group.id&&!ancestors.includes(child.id)).map(child=>branch(child,[...ancestors,group.id])).filter(child=>child.members.length);
  return {...group,children,members:[...new Map([...group.apps,...children.flatMap(child=>child.members)].map(app=>[app.id,app])).values()]};
 }
 const sections=flat.filter(group=>!group.parent||!flat.some(parent=>parent.id===group.parent)).map(group=>branch(group)).filter(group=>group.members.length);
 const key=group=>`${mode}-${group.id}`;
 const collect=items=>items.flatMap(group=>[key(group),...collect(group.children)]);
 const sectionKeys=collect(sections),allClosed=sectionKeys.length>0&&sectionKeys.every(id=>collapsed[id]);
 function renderSection(group,nested=false){
  const id=key(group),closed=!!collapsed[id];
  return <section key={id} className={`server-group${nested?' subgroup':''}`} aria-label={`Группа ${group.name}`}>
   <header className="server-group-header"><button className="host-group-toggle" aria-expanded={!closed} aria-controls={`${boardId}-${id}`} onClick={()=>setCollapsed(value=>({...value,[id]:!closed}))}>
    {closed?<ChevronRight size={18}/>:<ChevronDown size={18}/>}<span className="server-symbol">{mode==='manual'?<FolderOpen size={20}/>:<Server size={20}/>}</span><span className="group-name"><strong>{group.name}</strong></span><span className="count-badge">{group.members.length}</span>
   </button><div className="group-tools"><AvailabilityLed value={groupAvailability(group.members)} label={group.name}/></div></header>
   {!closed&&<div className="server-group-body" id={`${boardId}-${id}`}>{group.apps.length>0&&<div className="app-grid">{group.apps.map(renderCard)}</div>}{group.children.map(child=>renderSection(child,true))}</div>}
  </section>;
 }
 return <><div className="vault-view-switch view-switch" aria-label="Группировка приложений">{[['ip','Авто по IP'],['manual','Мои группы']].map(([value,label])=><button key={value} className={mode===value?'selected':''} aria-pressed={mode===value} onClick={()=>setMode(value)}>{label}</button>)}</div>
  <div className="group-board browser-app-board"><div className="board-actions"><span>Группы · {sections.length}</span><button className="subtle-button" disabled={!sections.length} onClick={()=>setCollapsed(value=>({...value,...Object.fromEntries(sectionKeys.map(id=>[id,!allClosed]))}))}>{allClosed?'Развернуть всё':'Свернуть всё'}</button></div>{sections.map(group=>renderSection(group))}{!apps.length&&<div className="empty"><h3>Ничего не найдено</h3></div>}</div></>;
}
