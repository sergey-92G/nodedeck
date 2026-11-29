import {AppInput} from './FormFields';
import React,{useState} from 'react';
import {Search,ChevronRight,FolderOpen,Server,Link2} from 'lucide-react';

export function CredentialApps({apps,groups,selected,onChange,disabled=false}){
 const [mode,setMode]=useState('ip'),[query,setQuery]=useState('');
 const visible=apps.filter(a=>`${a.title||a.name} ${a.host} ${a.url}`.toLowerCase().includes(query.trim().toLowerCase()));
 const buckets=mode==='ip'
  ? [...new Set(visible.map(a=>a.host))].sort((a,b)=>String(a).localeCompare(String(b),undefined,{numeric:true})).map(host=>({id:host,name:host||'Без IP',apps:visible.filter(a=>a.host===host)}))
  : [...groups.map(g=>({id:g.id,name:g.parent_id?`${groups.find(p=>p.id===g.parent_id)?.name||''} / ${g.name}`:g.name,apps:visible.filter(a=>g.service_ids.includes(a.id))})),{id:'none',name:'Без группы',apps:visible.filter(a=>!groups.some(g=>g.service_ids.includes(a.id)))}].filter(g=>g.apps.length);
 const toggle=id=>onChange(selected.includes(id)?selected.filter(x=>x!==id):[...selected,id]);
 return <details className="credential-apps" open><summary><ChevronRight size={16}/><Link2 size={16}/>Связанные приложения<span className="count-badge">{selected.length}</span></summary>
  <div className="credential-app-tools"><div className="view-switch">{[['ip','Авто по IP'],['groups','Мои группы']].map(([value,label])=><button type="button" key={value} className={mode===value?'selected':''} aria-pressed={mode===value} onClick={()=>setMode(value)}>{label}</button>)}</div><label className="search"><Search size={16}/><AppInput placeholder="Название или IP" aria-label="Поиск связанных приложений" value={query} onChange={e=>setQuery(e.target.value)}/></label></div>
  <div className="credential-app-groups" key={mode}>{buckets.map(group=><details key={group.id} open={query.trim()?true:undefined}><summary><ChevronRight size={14}/><span className="credential-group-icon">{mode==='ip'?<Server size={16}/>:<FolderOpen size={16}/>}</span><strong>{group.name}</strong><span className="credential-group-count">{group.apps.filter(a=>selected.includes(a.id)).length} / {group.apps.length}</span></summary><div>{group.apps.map(a=><label className={`manual-group-item${selected.includes(a.id)?' is-selected':''}`} key={a.id}><AppInput type="checkbox" disabled={disabled} checked={selected.includes(a.id)} onChange={()=>toggle(a.id)}/><span><strong>{a.title||a.name}</strong><small>{a.url||`${a.host}:${a.port}`}</small></span></label>)}</div></details>)}{!visible.length&&<p className="muted">Приложения не найдены</p>}</div>
 </details>
}
