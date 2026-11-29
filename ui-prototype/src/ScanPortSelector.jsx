import {AppInput} from './FormFields';
import React,{useEffect,useState} from 'react';
import {createPortal} from 'react-dom';
import {Settings2} from 'lucide-react';
import {CatalogEditor} from './PortCatalog';
import {api} from './api';
export function scanPortParams(value,config){return value.manual_ports?{ports:value.ports||''}:{port_profile:value.port_profile??config.runtime_options?.scan_port_profile??'safe'}}
export function ScanPortSelector({config,value,onChange}){
 const [catalog,setCatalog]=useState(null),[error,setError]=useState(''),[editor,setEditor]=useState(null),[attempt,setAttempt]=useState(0);
 useEffect(()=>{let alive=true;setError('');setCatalog(null);api('/scan/port-catalog').then(data=>{if(alive)setCatalog(data)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[config,attempt]);
 const profile=value.port_profile??config.runtime_options?.scan_port_profile??'safe';
 const manual=value.manual_ports===true;
 async function save(key,entry){
  setCatalog(await api('/scan/port-catalog/'+encodeURIComponent(key),'PUT',entry));setEditor(null);
 }
 return <>
   <div className="config-field"><div className="quick-port-heading"><span>TCP-порты</span><label><AppInput type="checkbox" checked={manual} onChange={e=>onChange({...value,manual_ports:e.target.checked})}/> Вручную</label></div>
   {manual?<AppInput required aria-label="TCP-порты и диапазоны" maxLength={65536} placeholder="22,80,443,8000-8100" value={value.ports||''} onChange={e=>onChange({...value,ports:e.target.value})}/>:<div className="port-profile-controls"><select required aria-label="Справочник TCP-портов" value={catalog||profile==='all_tcp'?profile:''} onChange={e=>onChange({...value,port_profile:e.target.value})}><option value="" disabled>{error?'Каталог недоступен':catalog?'Выберите справочник':'Загрузка…'}</option>{Object.entries(catalog?.profiles||{}).map(([key,p])=><option key={key} value={key}>{p.name} · {p.ports.length}</option>)}<option value="all_tcp">Все TCP-порты · 1–65535</option></select><button type="button" className="icon-button" title="Редактировать справочник" aria-label="Редактировать справочник" disabled={profile==='all_tcp'||!catalog?.profiles?.[profile]} onClick={()=>setEditor({key:profile,...catalog.profiles[profile]})}><Settings2 size={17}/></button></div>}
   </div>
 {error&&<p role="alert" className="error-banner">{error} <button type="button" className="secondary-button" onClick={()=>setAttempt(n=>n+1)}>Повторить</button></p>}
 {editor&&createPortal(<CatalogEditor profile={editor} defaults={catalog?.defaults?.[editor.key]} onClose={()=>setEditor(null)} onSave={save}/>,document.body)}
 </>;
}
