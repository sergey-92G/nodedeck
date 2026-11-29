import React,{useEffect,useRef,useState} from 'react';
import {api} from './api';
import {AppInput} from './FormFields';
import {SettingCaption} from './SettingHelp';

export function McpCardAccess({notify,clientId,onSelect,selectionOnly=false,onBusy,onDirty}){
 const [counts,setCounts]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[selected,setSelected]=useState([]),[search,setSearch]=useState('');
 const pending=useRef(false);
 const dirty=!!counts&&JSON.stringify([...selected].sort((a,b)=>a-b))!==JSON.stringify([...counts.service_ids].sort((a,b)=>a-b));
 useEffect(()=>{onBusy?.(busy);return()=>onBusy?.(false)},[busy,onBusy]);
 useEffect(()=>{onDirty?.(dirty);return()=>onDirty?.(false)},[dirty,onDirty]);
 const path=`/mcp/clients/${clientId}/card-access`;
 async function load(){const value=await api(path);setCounts(value);setSelected(value.service_ids)}
 useEffect(()=>{load().catch(e=>setError(e.message))},[clientId]);
 async function change(body){
  if(pending.current)return;
  pending.current=true;setBusy(true);setError('');
  try{const value=await api(path,'PUT',body);setCounts(value);setSelected(value.service_ids);notify('Доступ к карточкам сохранён только для этого ключа')}
  catch(e){setError(e.message)}finally{pending.current=false;setBusy(false)}
 }
 const cards=(counts?.cards||[]).filter(c=>`${c.name} ${c.host}:${c.port}`.toLowerCase().includes(search.trim().toLowerCase()));
 return <section className="config-field" aria-label="Доступ к карточкам по MCP">
  <SettingCaption label="Доступ к карточкам по MCP" help="Меняет доступ только для этого ключа. Изменения действуют со следующего запроса, токен не меняется. Права на операции задаются отдельно."/>
  <p role="status">{counts?`Доступно карточек: ${counts.enabled} из ${counts.total}`:'Загрузка…'}</p>
  <small>Новые карточки остаются закрытыми до разрешения. Доступ к записям хранилища и секретам настраивается отдельно.</small>
  {error&&<p className="error-banner" role="alert">{error}</p>}{error&&!counts&&<button type="button" className="secondary-button" onClick={()=>load().then(()=>setError('')).catch(e=>setError(e.message))}>Повторить загрузку</button>}
  {selectionOnly?<>
   <label className="search">Поиск карточек<AppInput type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Название или IP-адрес"/></label>
   <p>Выбрано: {selected.length}</p>
   <div className="mcp-actions"><button className="secondary-button" disabled={busy||!counts} onClick={()=>setSelected(old=>[...new Set([...old,...cards.map(c=>c.id)])])}>Выбрать найденные</button><button className="secondary-button" disabled={busy||!counts} onClick={()=>setSelected(old=>old.filter(id=>!cards.some(c=>c.id===id)))}>Снять выбор найденных</button></div>
   <div className="mcp-card-picker">{cards.map(card=><label className="config-field boolean-field" key={card.id}><span>{card.name}<small>{card.host}:{card.port}</small></span><AppInput type="checkbox" aria-label={card.name} checked={selected.includes(card.id)} disabled={busy} onChange={e=>setSelected(old=>e.target.checked?[...old,card.id]:old.filter(id=>id!==card.id))}/></label>)}</div>
   {counts&&!cards.length&&<p>Карточки не найдены.</p>}
   <div className="mcp-actions"><button className="primary-button" disabled={busy||!counts||!dirty} onClick={()=>change({service_ids:selected})}>Сохранить выбранные карточки</button></div>
  </>:<div className="mcp-actions">
   <button type="button" className="secondary-button" disabled={busy||!counts} onClick={onSelect}>Выбрать карточки</button>
   <button type="button" className="primary-button" disabled={busy||!counts||counts.total===0} onClick={()=>change({enabled:true})}>Разрешить все карточки</button>
   <button type="button" className="secondary-button" disabled={busy||!counts} onClick={()=>change({enabled:false})}>Закрыть все карточки</button>
  </div>}
 </section>
}
