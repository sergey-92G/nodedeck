import {AppInput,AppTextarea} from './FormFields';
import {SettingCaption} from './SettingHelp';
import React,{useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Settings2,X,Plus} from 'lucide-react';
import {api} from './api';

export function PortCatalog({value={},onChange,disabled=false}){
 const [defaults,setDefaults]=useState({}),[error,setError]=useState(''),[editor,setEditor]=useState(null);
 useEffect(()=>{api('/scan/port-catalog').then(data=>setDefaults(data.defaults)).catch(e=>setError(e.message))},[]);
 const profiles={...defaults,...value.scan_port_catalog};
 const selected=value.scan_port_profile||'safe';
 function save(key,profile){onChange({...value,scan_port_profile:key,scan_port_catalog:{...value.scan_port_catalog,[key]:profile}});setEditor(null)}
 return <div className="config-field"><SettingCaption label="Справочник TCP-портов" help="Выберите набор TCP-портов для сканирования. Профиль всех портов охватывает 1–65535; собственный набор можно создать кнопкой «+»."/><div className="port-profile-controls"><select aria-label="Справочник портов" disabled={disabled} value={selected} onChange={e=>onChange({...value,scan_port_profile:e.target.value})}>{Object.entries(profiles).map(([key,p])=><option key={key} value={key}>{p.name} · {p.ports.length}</option>)}<option value="all_tcp">Все TCP-порты · 1–65535</option></select><button type="button" className="icon-button" title="Редактировать справочник" aria-label="Редактировать справочник" disabled={disabled||selected==='all_tcp'||!profiles[selected]} onClick={()=>setEditor({key:selected,...profiles[selected]})}><Settings2 size={17}/></button><button type="button" className="icon-button" title="Создать справочник" aria-label="Создать справочник" disabled={disabled||Object.keys(value.scan_port_catalog||{}).length>=32} onClick={()=>setEditor({key:`custom_${Date.now()}`,name:'',ports:[]})}><Plus size={17}/></button></div>{error&&<p role="alert">{error}</p>}{editor&&createPortal(<CatalogEditor profile={editor} defaults={defaults[editor.key]} onClose={()=>setEditor(null)} onSave={save}/>,document.body)}</div>
}

export function CatalogEditor({profile,defaults,onClose,onSave}){
 const dialog=useRef(null),[name,setName]=useState(profile.name),[ports,setPorts]=useState(profile.ports.join(', ')),[error,setError]=useState(''),[saving,setSaving]=useState(false);
 useEffect(()=>{dialog.current.showModal()},[]);
 async function submit(e){e.preventDefault();e.stopPropagation();const result=new Set();for(const item of ports.split(',')){if(!/^\s*\d{1,5}\s*(?:-\s*\d{1,5}\s*)?$/.test(item)){setError('Укажите порты и диапазоны: 22,80,443,8000-8100');return}const bounds=item.split('-').map(Number),first=bounds[0],last=bounds.at(-1);if(first<1||last>65535||last<first){setError('Порты должны быть в диапазоне 1–65535');return}for(let port=first;port<=last;port++)result.add(port)}if(!name.trim()){setError('Укажите название');return}setSaving(true);try{await onSave(profile.key,{name:name.trim(),ports:[...result].sort((a,b)=>a-b)})}catch(e){setError(e.message)}finally{setSaving(false)}}
 return <dialog ref={dialog} className="editor-dialog" aria-label="Справочник портов" onCancel={onClose}><form autoComplete="off" className="dialog-content" onSubmit={submit}><div className="section-heading"><h2>Справочник портов</h2><button type="button" className="icon-button" aria-label="Закрыть" onClick={onClose}><X size={18}/></button></div><label className="config-field">Название<AppInput required maxLength={80} value={name} onChange={e=>setName(e.target.value)}/></label><label className="config-field">TCP-порты и диапазоны<AppTextarea required rows={5} maxLength={65536} placeholder="22,80,443,8000-8100" value={ports} onChange={e=>setPorts(e.target.value)}/></label>{error&&<p className="error-banner" role="alert">{error}</p>}<div className="port-profile-controls">{defaults&&<button type="button" className="secondary-button" onClick={()=>{setName(defaults.name);setPorts(defaults.ports.join(', '));setError('')}}>Заводской список</button>}<button className="primary-button" disabled={saving}>Применить</button><button type="button" className="secondary-button" onClick={onClose}>Отмена</button></div></form></dialog>
}
