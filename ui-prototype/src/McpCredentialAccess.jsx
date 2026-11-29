import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {AppInput} from './FormFields';
import {SettingCaption} from './SettingHelp';

const accessBlockers = {
 server_disabled:'MCP выключен',
 client_inactive:'токен отозван или истёк',
 not_selected:'запись не выбрана',
 record_disabled:'в записи выключено «Доступно по MCP»',
 scope_missing:'у ключа нет права',
};
function accessStatus(blockers){
  if(!Array.isArray(blockers))return 'нет данных';
 return blockers.length ? blockers.map(reason=>accessBlockers[reason]).join(', ') : 'доступно';
}

export function McpCredentialAccess({notify,clientId,onSelect,selectionOnly=false,onBusy,onDirty}){
 const [counts,setCounts]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[selected,setSelected]=useState([]),[search,setSearch]=useState('');
 const pending=useRef(false);
 const dirty=!!counts&&JSON.stringify([...selected].sort((a,b)=>a-b))!==JSON.stringify([...counts.credential_ids].sort((a,b)=>a-b));
 useEffect(()=>{onBusy?.(busy);return()=>onBusy?.(false)},[busy,onBusy]);
 useEffect(()=>{onDirty?.(dirty);return()=>onDirty?.(false)},[dirty,onDirty]);
 const path=`/mcp/clients/${clientId}/credential-access`;
 async function load(){const value=await api(path);setCounts(value);setSelected(value.credential_ids)}
 useEffect(()=>{load().catch(e=>setError(e.message))},[clientId]);
 async function change(body){
  if(pending.current)return;
  pending.current=true;setBusy(true);setError('');
  try{const value=await api(path,'PUT',body);setCounts(value);setSelected(value.credential_ids);notify('Доступ к записям хранилища сохранён только для этого ключа')}
  catch(e){setError(e.message)}finally{pending.current=false;setBusy(false)}
 }
 const cards=(counts?.credentials||[]).filter(c=>`${c.name} ${c.id}`.toLowerCase().includes(search.trim().toLowerCase()));
 return <section className="config-field" aria-label="Доступ к записям хранилища по MCP">
  <SettingCaption label="Доступ к записям хранилища по MCP" help="Меняет доступ только для этого ключа. Изменения действуют со следующего запроса, токен не меняется. Права на операции задаются отдельно."/>
  <p role="status">{counts?`Выбрано записей: ${counts.enabled} из ${counts.total}`:'Загрузка…'}</p>
  {typeof counts?.effective_metadata==='number'&&<p>Доступны метаданные: {counts.effective_metadata} · Доступны секреты: {counts.effective_secrets}</p>}
  <small>Для доступа действуют флаг записи, выбор записей и права этого ключа. Привязка к карточке не обязательна.</small>
  {error&&<p className="error-banner" role="alert">{error}</p>}{error&&!counts&&<button type="button" className="secondary-button" onClick={()=>load().then(()=>setError('')).catch(e=>setError(e.message))}>Повторить загрузку</button>}
  {selectionOnly?<>
   <label className="search">Поиск записей<AppInput type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Название или ID записи"/></label>
   <p>Выбрано в форме: {selected.length}{dirty&&' · Доступ показан по сохранённым настройкам'}</p>
   <div className="mcp-actions"><button className="secondary-button" disabled={busy||!counts} onClick={()=>setSelected(old=>[...new Set([...old,...cards.map(c=>c.id)])])}>Выбрать найденные</button><button className="secondary-button" disabled={busy||!counts} onClick={()=>setSelected(old=>old.filter(id=>!cards.some(c=>c.id===id)))}>Снять выбор найденных</button></div>
   <div className="mcp-card-picker">{cards.map(card=><label className="config-field boolean-field" key={card.id}><span>{card.name}<small>№{card.id} · {card.mcp_enabled?'Доступно по MCP':'Закрыто общим переключателем'}</small><small>Метаданные: {accessStatus(card.metadata_blocked_by)}</small><small>Секрет: {accessStatus(card.secret_blocked_by)}</small></span><AppInput type="checkbox" aria-label={card.name} checked={selected.includes(card.id)} disabled={busy} onChange={e=>setSelected(old=>e.target.checked?[...old,card.id]:old.filter(id=>id!==card.id))}/></label>)}</div>
   {counts&&!cards.length&&<p>Записи не найдены.</p>}
   <div className="mcp-actions"><button className="primary-button" disabled={busy||!counts||!dirty} onClick={()=>change({credential_ids:selected})}>Сохранить выбранные записи</button></div>
  </>:<div className="mcp-actions">
   <button type="button" className="secondary-button" disabled={busy||!counts} onClick={onSelect}>Выбрать записи</button>
   <button type="button" className="primary-button" disabled={busy||!counts||counts.total===0} onClick={()=>change({enabled:true})}>Выбрать все записи</button>
   <button type="button" className="secondary-button" disabled={busy||!counts} onClick={()=>change({enabled:false})}>Снять выбор со всех записей</button>
  </div>}
 </section>
}
