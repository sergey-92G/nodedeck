import {credentialIndex,groupCardIndex} from './collectionIndexes.mjs';
import React,{useId,useState,useMemo} from 'react';
import {ChevronDown,ChevronRight,FolderOpen,Server,KeyRound} from 'lucide-react';
import {AvailabilityLed,groupAvailability} from './Availability';

export function VaultBoard({rows,apps,groups,service,renderApp,renderCredential,view='grid'}){
 const [mode,setMode]=useState('ip'),[collapsed,setCollapsed]=useState({});
 const boardId=useId();
 const {byService,linkedApps,unlinked}=useMemo(()=>credentialIndex(rows,apps),[rows,apps]);
 const cardIndex=useMemo(()=>groupCardIndex(linkedApps,groups),[linkedApps,groups]);
 if(service)return <div className="vault-credentials">{rows.map(r=>renderCredential(r))}</div>;
 const flat=mode==='ip'
  ? [...cardIndex.byHost.keys()].sort((a,b)=>String(a).localeCompare(String(b),undefined,{numeric:true})).map(host=>({id:host,name:host||'Без IP',apps:cardIndex.byHost.get(host)}))
  : [...groups.map(g=>({id:g.id,parent:g.parent_id,name:g.name,apps:cardIndex.byGroup.get(g.id)})),{id:'ungrouped',name:'Без группы',apps:cardIndex.ungrouped}];
 function branch(group,ancestors=[]){
  const children=flat.filter(child=>child.parent===group.id&&!ancestors.includes(child.id)).map(child=>branch(child,[...ancestors,group.id])).filter(child=>child.members.length);
  return {...group,children,members:[...new Map([...group.apps,...children.flatMap(child=>child.members)].map(app=>[app.id,app])).values()]};
 }
 const sections=flat.filter(group=>!group.parent||!flat.some(parent=>parent.id===group.parent)).map(group=>branch(group)).filter(group=>group.members.length);
 if(unlinked.length)sections.push({id:'unlinked',name:'Без приложения',apps:[],records:unlinked,children:[]});
 const key=g=>`${mode}-${g.id}`;
 const collect=items=>items.flatMap(g=>[key(g),...collect(g.children||[])]);
 const keys=collect(sections);
 const allClosed=keys.length>0&&keys.every(k=>collapsed[k]);
 function renderSection(section,nested=false){
  const sectionKey=key(section),closed=!!collapsed[sectionKey],members=section.members||[];
  return <section aria-label={`Группа ${section.name}`} className={`server-group ${closed?'is-collapsed':'is-expanded'}${nested?' subgroup':''}`} key={sectionKey}><header className="server-group-header"><button className="host-group-toggle" aria-expanded={!closed} aria-controls={`${boardId}-${sectionKey}`} onClick={()=>setCollapsed(value=>({...value,[sectionKey]:!closed}))}>{closed?<ChevronRight size={18}/>:<ChevronDown size={18}/>}<span className="server-symbol">{section.records?<KeyRound size={20}/>:mode==='manual'?<FolderOpen size={20}/>:<Server size={20}/>}</span><span className="group-name"><strong>{section.name}</strong></span><span className="count-badge">{section.records?.length??members.length}</span></button>{members.length>0&&<div className="group-tools"><AvailabilityLed value={groupAvailability(members)} label={section.name}/></div>}</header>{!closed&&<div className="server-group-body" id={`${boardId}-${sectionKey}`}>{section.records?<div className={`app-grid ${view==='list'?'list-view':''}`}>{section.records.map(r=>renderCredential(r,true))}</div>:<>{section.apps.length>0&&<div className={`app-grid ${view==='list'?'list-view':''}`}>{section.apps.map((app,index)=><div className="vault-app" key={app.id}>{renderApp(app,index)}<div className="vault-credentials">{(byService.get(app.id)||[]).map(r=>renderCredential(r))}</div></div>)}</div>}{section.children?.length>0&&<div className="group-collection">{section.children.map(child=>renderSection(child,true))}</div>}</>}</div>}</section>;
 }
 return <><div className="vault-view-switch view-switch" aria-label="Группировка хранилища">{[['ip','Авто по IP'],['manual','Мои группы']].map(([value,label])=><button key={value} className={mode===value?'selected':''} aria-pressed={mode===value} onClick={()=>setMode(value)}>{label}</button>)}</div><div className="group-board vault-board"><div className="board-actions"><span>Группы · {sections.length}</span><button className="subtle-button" onClick={()=>setCollapsed(value=>({...value,...Object.fromEntries(keys.map(k=>[k,!allClosed]))}))}>{allClosed?'Развернуть всё':'Свернуть всё'}</button></div><div className="group-collection">{sections.map(section=>renderSection(section))}</div></div></>;
}
