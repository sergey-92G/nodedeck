import {AppInput} from './FormFields';
import React,{useEffect,useRef,useState} from 'react';
import {X,Save} from 'lucide-react';
import {api} from './api';

export function HostNameEditor({value,onClose,onSaved}){
 const dialog=useRef(null),input=useRef(null);
 const [name,setName]=useState(value.name),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const prior=document.activeElement;dialog.current.showModal();input.current.focus();return()=>prior?.focus()},[]);
 async function save(e){e.preventDefault();setBusy(true);setError('');try{await api('/hosts','PUT',{host:value.host,name});await onSaved();onClose()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <dialog ref={dialog} className="editor-dialog" aria-label="Название группы" onCancel={e=>{if(busy)e.preventDefault();else onClose()}}><form autoComplete="off" className="dialog-content" onSubmit={save}>
  <button type="button" disabled={busy} className="icon-button close-dialog" title="Закрыть" aria-label="Закрыть" onClick={onClose}><X size={20}/></button>
  <h2>Название группы</h2><p>{value.host}</p>
  <label className="config-field"><span>Название</span><AppInput ref={input} disabled={busy} maxLength={128} value={name} placeholder={value.host} onChange={e=>setName(e.target.value)}/></label>
  {error&&<p role="alert" className="error-banner">{error}</p>}
  <div className="dialog-actions"><button disabled={busy} className="primary-button"><Save size={16}/>{busy?'Сохранение…':'Сохранить'}</button><button type="button" disabled={busy} className="secondary-button" onClick={()=>setName('')}>Использовать IP</button></div>
 </form></dialog>
}
