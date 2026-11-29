import React,{useEffect,useRef,useState} from 'react';
import {Radar,X} from 'lucide-react';
import {api} from './api';
import {ScanPortSelector,scanPortParams} from './ScanPortSelector';

export function HostScan({host,fullScan,onClose,onStarted}){
 const dialog=useRef(null);
 const [config,setConfig]=useState(null),[value,setValue]=useState({}),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{const prior=document.activeElement;dialog.current.showModal();return()=>prior?.focus()},[]);
 useEffect(()=>{let alive=true;api('/settings').then(data=>{if(alive)setConfig(data)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[]);
 async function start(e){e.preventDefault();setBusy(true);setError('');try{
  await api('/scan','POST',{cidr:host,quick_scan:false,full_scan:fullScan,...scanPortParams(value,config)});
  await onStarted();onClose();
 }catch(e){setError(e.message)}finally{setBusy(false)}}
 return <dialog ref={dialog} className="editor-dialog" aria-label="Сканировать IP" onCancel={e=>{if(busy)e.preventDefault();else onClose()}}><form className="dialog-content" onSubmit={start}>
  <button type="button" className="icon-button close-dialog" title="Закрыть" aria-label="Закрыть" disabled={busy} onClick={onClose}><X size={20}/></button>
  <h2>Сканировать {host}</h2>
  <fieldset className="host-scan-fields" disabled={busy||!config}>{config?<ScanPortSelector config={config} value={value} onChange={setValue}/>:<p>Загрузка…</p>}</fieldset>
  {error&&<p className="error-banner" role="alert">{error}</p>}
  <button className="primary-button" disabled={busy||!config}><Radar size={16}/>{busy?'Запускаем…':'Сканировать'}</button>
 </form></dialog>
}
