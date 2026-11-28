import {AppInput} from './FormFields';
import React,{useEffect,useRef,useState} from 'react';
import {X,FolderInput} from 'lucide-react';
import {api} from './api';

export function MoveService({service,groups,apps,hostName,onClose,onSaved}){
 const dialog=useRef(null),[target,setTarget]=useState(String(groups.find(g=>g.service_ids.includes(service.id))?.id||'')),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const prior=document.activeElement;dialog.current.showModal();return()=>prior?.focus()},[]);
 const available=groups;
 const [name,setName]=useState(''),[parent,setParent]=useState('');
 async function save(e){e.preventDefault();setBusy(true);setError('');try{if(target==='new')await api('/service-groups','POST',{name:name.trim(),parent_id:parent?Number(parent):null,service_ids:[service.id]});else await api(`/service-groups/members/${service.id}`,'PUT',{group_id:target?Number(target):null});await onSaved();onClose()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <dialog ref={dialog} className="editor-dialog" aria-label="Переместить приложение" onCancel={e=>busy?e.preventDefault():onClose()}><form autoComplete="off" className="dialog-content" onSubmit={save}><button type="button" className="icon-button close-dialog" title="Закрыть" aria-label="Закрыть" disabled={busy} onClick={onClose}><X size={20}/></button><h2>Переместить приложение</h2><p>{service.name} · {hostName(service.host)}</p><label className="config-field"><span>Размещение</span><select aria-label="Размещение" value={target} onChange={e=>setTarget(e.target.value)} disabled={busy}><option value="">Без группы</option><option value="new">＋ Создать группу…</option>{available.map(g=><option key={g.id} value={g.id}>{g.parent_id?`${groups.find(p=>p.id===g.parent_id)?.name} / `:''}{g.name}</option>)}</select></label>{target==='new'&&<><label className="config-field"><span>Название группы</span><AppInput required maxLength={64} disabled={busy} value={name} onChange={e=>setName(e.target.value)}/></label><label className="config-field"><span>Родительская группа</span><select disabled={busy} value={parent} onChange={e=>setParent(e.target.value)}><option value="">Без родительской группы</option>{groups.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label></>}{error&&<p className="error-banner" role="alert">{error}</p>}<button className="primary-button" disabled={busy}><FolderInput size={16}/>{busy?'Сохранение…':target==='new'?'Создать и переместить':'Переместить'}</button></form></dialog>
}
