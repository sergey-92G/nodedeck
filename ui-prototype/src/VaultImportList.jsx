import {AppInput} from './FormFields';
import React,{useState} from 'react';
import {Search} from 'lucide-react';
import {CredentialApps} from './CredentialApps';

const statuses={matched:'Найдены приложения',unmatched:'Без привязки',invalid:'Некорректная запись',conflict:'Конфликт',duplicate:'Уже существует'};
const blocked=row=>['invalid','conflict','duplicate'].includes(row.status);
export function VaultImportList({rows,selected,setSelected,apps,groups,busy}){
 const [query,setQuery]=useState('');
 const visible=rows.filter(r=>[r.name,r.username,r.url,statuses[r.status]].filter(Boolean).join(' ').toLowerCase().includes(query.trim().toLowerCase()));
 const choose=(row,checked)=>setSelected(current=>{const next={...current};if(checked)next[row.index]=row.service_ids;else delete next[row.index];return next});
 return <div className="vault-import"><label className="search"><Search size={17}/><AppInput aria-label="Поиск в импорте CSV" placeholder="Сайт, логин или статус" value={query} onChange={e=>setQuery(e.target.value)}/></label><div className="membership-tools"><span>Найдено: {visible.length} · Выбрано: {Object.keys(selected).length}</span><button className="subtle-button" disabled={busy} onClick={()=>setSelected(current=>({...current,...Object.fromEntries(visible.filter(r=>!blocked(r)).map(r=>[r.index,current[r.index]||r.service_ids]))}))}>Выбрать найденные</button><button className="subtle-button" disabled={busy} onClick={()=>setSelected(current=>{const next={...current};visible.forEach(r=>delete next[r.index]);return next})}>Снять выбор</button></div><div className="vault-import-rows">{visible.map(r=><div className={`vault-import-row ${blocked(r)?'is-blocked':''}`} key={r.index}><label className="vault-import-choice"><AppInput type="checkbox" disabled={busy||blocked(r)} checked={r.index in selected} onChange={e=>choose(r,e.target.checked)}/><span className="vault-import-identity"><strong title={r.url||r.name}>{r.name}</strong><small title={r.username}>{r.username||'Без логина'}</small></span><span className={`vault-import-status status-${r.status}`}>{statuses[r.status]}</span></label>{r.index in selected&&<details className="vault-import-links"><summary>Приложения · {selected[r.index].length}</summary><CredentialApps apps={apps} groups={groups} selected={selected[r.index]} disabled={busy} onChange={ids=>setSelected(current=>({...current,[r.index]:ids}))}/></details>}</div>)}{!visible.length&&<p className="vault-import-empty">Ничего не найдено</p>}</div></div>;
}
