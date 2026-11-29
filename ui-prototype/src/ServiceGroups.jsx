import {AppInput} from './FormFields';
import {ConfirmDialog} from './ConfirmDialog';
import React,{useEffect,useRef,useState} from 'react';
import {X,Plus,Save,Trash2} from 'lucide-react';
import {api} from './api';

export function ServiceGroups({initial={},apps,groups,onClose,onSaved,notify}){
 const dialog=useRef(null);
 const [draft,setDraft]=useState(initial.group?{...initial.group,service_ids:[...initial.group.service_ids]}:{name:'',service_ids:[]}),[query,setQuery]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[confirmDelete,setConfirmDelete]=useState(false);
 useEffect(()=>{const prior=document.activeElement;dialog.current.showModal();return()=>prior?.focus()},[]);
 const choose=g=>{setDraft({...g,service_ids:[...g.service_ids]});setError('');setConfirmDelete(false);setQuery('')};
 const toggle=id=>setDraft(d=>({...d,service_ids:d.service_ids.includes(id)?d.service_ids.filter(x=>x!==id):[...d.service_ids,id]}));
 async function save(e){e.preventDefault();setBusy(true);setError('');try{await api('/service-groups'+(draft.id?'/'+draft.id:''),draft.id?'PUT':'POST',{name:draft.name,service_ids:draft.service_ids,parent_id:draft.parent_id??null});await onSaved();notify('Группа сохранена');onClose()}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function remove(){setBusy(true);setError('');try{await api('/service-groups/'+draft.id,'DELETE');await onSaved();notify('Группа удалена');onClose()}catch(e){setError(e.message)}finally{setBusy(false)}}

 const savedGroup=groups.find(g=>g.id===draft.id);
 const visible=apps.filter(a=>`${a.name} ${a.host} ${a.port}`.toLowerCase().includes(query.toLowerCase()));
 return <dialog ref={dialog} className="editor-dialog" aria-label="Мои группы" onCancel={e=>{if(busy)e.preventDefault();else onClose()}}><form autoComplete="off" className="dialog-content" onSubmit={save}>
  <button type="button" disabled={busy} className="icon-button close-dialog" title="Закрыть" aria-label="Закрыть" onClick={onClose}><X size={20}/></button>
  <h2>Мои группы</h2>
  <fieldset disabled={busy} className="manual-group-fields">
  <label className="config-field"><span>Группа</span><select value={draft.id||''} onChange={e=>choose(groups.find(g=>g.id===Number(e.target.value))||{name:'',service_ids:[]})}><option value="">Новая группа</option>{groups.map(g=><option key={g.id} value={g.id}>{g.parent_id?`${groups.find(p=>p.id===g.parent_id)?.name} / `:''}{g.name} · {g.service_ids.length}</option>)}</select></label>
  <label className="config-field"><span>Название группы</span><AppInput required maxLength={64} value={draft.name} placeholder="Например, Медиа или Разработка" onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
  <label className="config-field"><span>Расположение</span><select value={draft.parent_id??''} onChange={e=>setDraft(d=>({...d,parent_id:e.target.value?Number(e.target.value):null}))}><option value="">Верхний уровень</option>{groups.filter(g=>g.id!==draft.id).map(g=><option key={g.id} value={g.id}>Подгруппа · {g.name}</option>)}</select></label>
  <label className="config-field"><span>Поиск приложений</span><AppInput value={query} onChange={e=>setQuery(e.target.value)} placeholder="Название или IP-адрес"/></label>

  <div className="membership-tools"><span>Выбрано: {draft.service_ids.length}</span><button type="button" className="subtle-button" onClick={()=>setDraft(d=>({...d,service_ids:[...new Set([...d.service_ids,...visible.map(a=>a.id)])]}))}>Выбрать видимые</button><button type="button" className="subtle-button" onClick={()=>setDraft(d=>({...d,service_ids:[]}))}>Снять всё</button></div>
  <div className="manual-group-list">{visible.map(a=>{const current=groups.find(g=>g.service_ids.includes(a.id));return <label key={a.id} className="manual-group-item"><AppInput type="checkbox" checked={draft.service_ids.includes(a.id)} onChange={()=>toggle(a.id)}/><span><strong>{a.name}</strong><small>{a.host}:{a.port}{current?` · ${current.name}`:''}</small></span></label>})}{!visible.length&&<p>Приложения не найдены</p>}</div>
  </fieldset>
  {error&&<p role="alert" className="error-banner">{error}</p>}
  <div className="dialog-actions"><button disabled={busy} className="primary-button"><Save size={16}/>{busy?'Сохранение…':'Сохранить'}</button><button type="button" disabled={busy} className="secondary-button" onClick={()=>choose({name:'',service_ids:[]})}><Plus size={16}/>Новая группа</button>{draft.id&&<button type="button" disabled={busy} className="secondary-button" onClick={()=>setConfirmDelete(true)}><Trash2 size={16}/>Удалить группу</button>}</div>
  {confirmDelete&&<ConfirmDialog title="Удалить группу?" name={draft.name} message={savedGroup?.parent_id?`Карточки вернутся в «${groups.find(g=>g.id===savedGroup.parent_id)?.name}».`:"Подгруппы будут удалены, карточки перейдут в «Без группы»."} busy={busy} error={error} onCancel={()=>setConfirmDelete(false)} onConfirm={remove}/>}
 </form></dialog>
}
