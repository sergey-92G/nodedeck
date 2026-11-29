import React,{useEffect,useRef,useState} from 'react';
import {Save} from 'lucide-react';
import {api} from './api';
import {AppInput} from './FormFields';
import {SettingCaption} from './SettingHelp';

export function McpNetworkSettings({notify,onDirty}){
 const pending=useRef(false);
 const [attempt,setAttempt]=useState(0);
 const [value,setValue]=useState(null),[saved,setSaved]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{let active=true;setError('');api('/mcp/network-settings').then(s=>{if(active){setValue(s);setSaved(s)}}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[attempt]);
 useEffect(()=>{onDirty(busy||JSON.stringify(value)!==JSON.stringify(saved));return()=>onDirty(false)},[value,saved,busy,onDirty]);
 const update=(key,v)=>setValue(old=>({...old,[key]:v}));
 async function save(){if(pending.current)return;pending.current=true;setBusy(true);setError('');try{const s=await api('/mcp/network-settings','PUT',value);setValue(s);setSaved(s);notify('Настройки анализа IP сохранены')}catch(e){setError(e.message)}finally{pending.current=false;setBusy(false)}}
 return <details className="mcp-collapsible"><summary><h3>Анализ IP</h3></summary>
 <p className="muted">Проверка выполняется с сервера NodeDeck. Отсутствие ответа не гарантирует свободный адрес. DHCP, ARP и DNS не проверяются; резервирование не выполняется.</p>
 <p className="muted">Для каждого ключа отдельно включите право «Анализ занятости IP без резервирования». Оно сообщает занятость адресов из общего каталога, но не раскрывает названия карточек и секреты.</p>
 {error&&<p role="alert" className="error-banner">{error}</p>}
 {!value&&error&&<button type="button" className="secondary-button" onClick={()=>setAttempt(n=>n+1)}>Повторить загрузку анализа IP</button>}
 {value&&<><div className="config-grid">
 <label className="config-field boolean-field"><SettingCaption label="Разрешить анализ IP" help="Работает только в указанных частных IPv4-сетях и только для ключей с отдельным правом."/><AppInput aria-label="Разрешить анализ IP" type="checkbox" checked={value.enabled} disabled={busy} onChange={e=>update('enabled',e.target.checked)}/></label>
 <label className="config-field"><SettingCaption label="Адресов за запрос" help="От 1 до 64. Большие сети проверяются страницами; одновременно проверяются не более восьми адресов."/><AppInput aria-label="Адресов за запрос" type="number" min={1} max={64} value={value.max_hosts} disabled={busy} onChange={e=>update('max_hosts',Number(e.target.value))}/></label>
 <label className="config-field"><SettingCaption label="Разрешённые сети IPv4" help="CIDR через запятую, например 192.168.1.0/24. Только частные сети RFC1918; максимум 16."/><AppInput aria-label="Разрешённые сети IPv4" value={value.allowed_cidrs.join(',')} disabled={busy} onChange={e=>update('allowed_cidrs',e.target.value?e.target.value.split(',').map(v=>v.trim()):[])}/></label>
 <label className="config-field"><SettingCaption label="Исключённые IP и сети" help="IP или CIDR через запятую. Добавьте шлюзы, DHCP-пулы и зарезервированные адреса; максимум 128."/><AppInput aria-label="Исключённые IP и сети" value={value.exclusions.join(',')} disabled={busy} onChange={e=>update('exclusions',e.target.value?e.target.value.split(',').map(v=>v.trim()):[])}/></label>
 </div><div className="mcp-actions"><button type="button" className="primary-button" disabled={busy||JSON.stringify(value)===JSON.stringify(saved)} onClick={save}><Save size={16}/>Сохранить анализ IP</button></div></>}
 </details>
}
