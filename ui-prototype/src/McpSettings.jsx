import {McpNetworkSettings} from './McpNetworkSettings';
import {Modal} from './Transfer';
import {McpCardAccess} from './McpCardAccess';
import {McpCredentialAccess} from './McpCredentialAccess';
import {AppInput} from './FormFields';
import {SettingCaption} from './SettingHelp';
import React,{useEffect,useRef,useState} from 'react';
import {Save,Plus,Copy,Check,KeyRound,ShieldOff,SlidersHorizontal,X} from 'lucide-react';
import {api} from './api';
import {copyCredential} from './CredentialActions';
import {McpLog} from './McpLog';

export function McpSettings({notify,onDirty}){
 const [settings,setSettings]=useState(null),[catalog,setCatalog]=useState(null);
 const [name,setName]=useState(''),[days,setDays]=useState(90),[scopes,setScopes]=useState([]),[token,setToken]=useState(''),[tokenClientId,setTokenClientId]=useState(null);
 const [cardClient,setCardClient]=useState(null),[cardBusy,setCardBusy]=useState(false),[cardDirty,setCardDirty]=useState(false);
 const [creating,setCreating]=useState(false),[clientsOpen,setClientsOpen]=useState(false),[allowCards,setAllowCards]=useState(false);
 const [accessTab,setAccessTab]=useState('cards'),[accessRevision,setAccessRevision]=useState(0),[credentialBusy,setCredentialBusy]=useState(false),[credentialDirty,setCredentialDirty]=useState(false);
 const [networkDirty,setNetworkDirty]=useState(false);
 const [saved,setSaved]=useState(null);
 const [editing,setEditing]=useState(null);
 const [urlError,setUrlError]=useState('');
 const urlInput=useRef(null);
 const suggestedUrl=`${window.location.origin}/mcp/`;
 function updateUrl(value){setSettings(old=>({...old,public_url:value}));setUrlError('');setError('')}
 async function saveSettings(){
  const public_url=settings.public_url.trim();
  if(settings.enabled&&!public_url){setError('');setUrlError('Введите адрес подключения или используйте адрес этого приложения.');urlInput.current?.focus();return}
  setUrlError('');
  await run(async()=>{const s=await api('/mcp/settings','PUT',{...settings,public_url});setSettings(s);setSaved(s);notify('Настройки MCP сохранены')});
 }
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const pending=useRef(false);
 const [now,setNow]=useState(Date.now());
 useEffect(()=>{const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[]);
 async function load(initial=false){const c=await api('/mcp/clients');setCatalog(c);if(initial){const s=await api('/mcp/settings');setSettings(s);setSaved(s)}}
 useEffect(()=>{load(true).catch(e=>setError(e.message))},[]);
 useEffect(()=>{onDirty(credentialBusy||credentialDirty||networkDirty||cardBusy||cardDirty||busy||creating||!!editing||!!token||JSON.stringify(settings)!==JSON.stringify(saved));return()=>onDirty(false)},[settings,saved,token,busy,editing,creating,cardBusy,cardDirty,credentialBusy,credentialDirty,networkDirty,onDirty]);
 async function run(fn){if(pending.current)return;pending.current=true;setBusy(true);setError('');try{await fn()}catch(e){setError(e.message)}finally{pending.current=false;setBusy(false)}}
 async function create(){const result=await api('/mcp/clients','POST',{name,scopes,expires_days:Number(days),allow_existing_cards:allowCards});setToken(result.token);setTokenClientId(result.client.id);setCatalog(old=>({...old,clients:[result.client,...old.clients]}));setName('');notify('Токен создан. Сохраните его сейчас.')}
 async function savePermissions(){
  const client=await api(`/mcp/clients/${editing.id}`,'PATCH',{scopes:editing.scopes});
  setCatalog(old=>({...old,clients:old.clients.map(c=>c.id===client.id?client:c)}));
  setEditing(null);notify('Права сохранены. Токен не изменился.');
 }
 const cardView=cardClient&&<section className="maintenance mcp-settings"><div className="section-heading"><h3>Доступ ключа «{cardClient.name}»</h3><button type="button" className="secondary-button" disabled={cardBusy||credentialBusy} onClick={()=>{setCardClient(null);setAccessRevision(v=>v+1)}}>Назад к клиентам</button></div><p className="muted">Каждая вкладка сохраняется отдельно. Кнопка «Назад» отменяет несохранённый выбор.</p><div className="view-switch" role="group" aria-label="Выбор доступа"><button type="button" className={accessTab==='cards'?'active':''} onClick={()=>setAccessTab('cards')}>Карточки</button><button type="button" className={accessTab==='credentials'?'active':''} onClick={()=>setAccessTab('credentials')}>Хранилище</button></div><div hidden={accessTab!=='cards'}><McpCardAccess key={cardClient.id} clientId={cardClient.id} notify={notify} onBusy={setCardBusy} onDirty={setCardDirty} selectionOnly/></div><div hidden={accessTab!=='credentials'}><McpCredentialAccess key={cardClient.id} clientId={cardClient.id} notify={notify} onBusy={setCredentialBusy} onDirty={setCredentialDirty} selectionOnly/></div></section>;
 return <>{cardView}<section hidden={!!cardClient} className="maintenance mcp-settings" aria-label="Настройки MCP">
  <div className="settings-intro"><h3>MCP</h3>
  <p>Отдельный токен для каждого клиента. Доступ к карточкам задаётся отдельно для каждого ключа. Записи хранилища выбираются отдельно для каждого ключа, включая записи без карточек. Дополнительно нужны переключатель «Доступно по MCP» у записи и права на действие.</p></div>
  {error&&<p className="error-banner" role="alert">{error}</p>}
  {!settings||!catalog?<>{error?<button type="button" className="secondary-button" disabled={busy} onClick={()=>run(()=>load(true))}>Повторить загрузку</button>:<p>Загрузка MCP…</p>}</>:<>
   <label className="config-field boolean-field"><SettingCaption label="Включить MCP-сервер" help="Разрешает подключение MCP-клиентов с действующим токеном. Изменение вступит в силу после сохранения настроек."/><AppInput aria-label="Включить MCP-сервер" type="checkbox" role="switch" disabled={busy} checked={settings.enabled} onChange={e=>setSettings({...settings,enabled:e.target.checked})}/></label>
   <div className="config-field"><label htmlFor="mcp-public-url"><SettingCaption label="Адрес подключения" help="Полный адрес MCP-сервера с путём /mcp/, без параметров и учётных данных. Этот адрес должен быть доступен вашему агенту или приложению."/></label><AppInput id="mcp-public-url" aria-label="Адрес подключения" ref={urlInput} type="url" placeholder="Например: https://nodedeck.example/mcp/" value={settings.public_url} disabled={busy} aria-invalid={!!urlError} aria-describedby={urlError?'mcp-url-help mcp-url-error':'mcp-url-help'} onChange={e=>updateUrl(e.target.value)}/><small id="mcp-url-help">Введите адрес с окончанием /mcp/ или подставьте адрес этого приложения. Для удалённого доступа используйте HTTPS или защищённый туннель.</small>
    {urlError&&<p id="mcp-url-error" className="error-banner" role="alert">{urlError}</p>}
    <div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>updateUrl(suggestedUrl)}>Использовать адрес этого приложения</button></div>
   </div>
   <div className="mcp-actions"><button type="button" className="primary-button" disabled={busy||JSON.stringify(settings)===JSON.stringify(saved)} onClick={saveSettings}><Save size={16}/>Сохранить настройки</button></div>
   <div className="mcp-actions"><button type="button" className="primary-button" disabled={busy} onClick={()=>{setCreating(true);setError('')}}><Plus size={16}/>Новый токен</button></div>
   {creating&&<Modal className="mcp-token-dialog" onClose={()=>{if(!busy&&!token)setCreating(false)}}>
   <div className="section-heading"><h2>Новый токен</h2><button type="button" className="icon-button" aria-label="Закрыть создание токена" disabled={busy||!!token} onClick={()=>setCreating(false)}><X size={18}/></button></div>
   {error&&<p className="error-banner" role="alert">{error}</p>}
   {!token&&<>
   <div className="config-grid"><label className="config-field"><SettingCaption label="Имя агента или приложения" help="Понятное имя клиента, чтобы различать выданные токены и отзывать нужный."/><AppInput aria-label="Имя агента или приложения" autoComplete="off" maxLength={128} value={name} disabled={busy} onChange={e=>setName(e.target.value)}/></label><label className="config-field"><SettingCaption label="Срок действия, дней" help="От 1 до 365 дней. После истечения срока токен перестанет давать доступ."/><AppInput aria-label="Срок действия, дней" type="number" min={1} max={365} value={days} disabled={busy} onChange={e=>setDays(e.target.value)}/></label></div>
   <label className="config-field boolean-field"><SettingCaption label="Разрешить существующие карточки этому ключу" help="Разрешает доступ только этому клиенту. Новые карточки остаются закрытыми. Для чтения, изменения и удаления нужны соответствующие права."/><AppInput type="checkbox" checked={allowCards} disabled={busy} onChange={e=>setAllowCards(e.target.checked)}/></label>
   <p>Разрешите только нужные действия. Все остальные действия запрещены.</p>
   <div className="config-grid">{Object.entries(catalog.scopes).map(([key,label])=><label key={key} className="config-field boolean-field"><SettingCaption label={label} help={key==='network:analyze'?'Проверка занятости IP в разрешённых сетях без резервирования. Учитывает полный каталог, но не раскрывает содержимое закрытых карточек.':`Разрешает действие «${label}». Неотмеченные действия запрещены. Карточки ограничены разрешениями этого ключа; записи хранилища — выбором этого ключа и переключателем «Доступно по MCP».`}/><AppInput aria-label={label} type="checkbox" disabled={busy} checked={scopes.includes(key)} onChange={e=>setScopes(old=>e.target.checked?[...old,key]:old.filter(v=>v!==key))}/></label>)}</div>
   <button type="button" className="primary-button mcp-create-token" disabled={busy||!!token||!name.trim()||!scopes.length||!Number.isInteger(Number(days))||Number(days)<1||Number(days)>365} onClick={()=>run(create)}><Plus size={16}/>Создать токен</button>
   </>}
   {token&&<div className="config-field mcp-token" role="status"><p>Токен показывается один раз. Сохраните его в защищённых настройках клиента.</p><label className="mcp-token-field">Новый токен<AppInput type="password" readOnly autoComplete="off" value={token}/></label><div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>run(async()=>{await copyCredential(token);notify('Токен скопирован')})}><Copy size={16}/>Копировать токен</button><button type="button" className="secondary-button" onClick={()=>{setToken('');setTokenClientId(null);setCreating(false);setScopes([]);setAllowCards(false)}}><Check size={16}/>Сохранён — скрыть</button></div></div>}
   </Modal>}
   <details className="mcp-collapsible" open={clientsOpen} onToggle={e=>setClientsOpen(e.currentTarget.open)}><summary><h3>Клиенты</h3><span className="subtle-pill">{catalog.clients.length}</span></summary>
   <div className="mcp-list">{!catalog.clients.length&&<div className="config-field mcp-empty"><KeyRound size={24}/><p>Токены пока не созданы. Добавьте токен для первого агента или приложения.</p></div>}
   {catalog.clients.map(client=><article className="config-field mcp-client" key={client.id}>
    <div className="mcp-row"><strong>{client.name}</strong><span className="subtle-pill">{client.revoked_at?'Отозван':new Date(client.expires_at).getTime()>now?'Активен':'Истёк'}</span></div>
    <small>Действует до {new Date(client.expires_at).toLocaleString()}</small>
    <div className="mcp-permissions">{!client.scopes.length&&<span className="subtle-pill">Нет разрешённых действий</span>}{client.scopes.map(s=><span className="subtle-pill" key={s} title={s}>{Object.hasOwn(catalog.scopes,s)?catalog.scopes[s]:'Неизвестное право'}</span>)}</div>
    {editing?.id===client.id&&<div className="mcp-permissions-editor" role="group" aria-label={`Права клиента ${client.name}`}>
     <p>Изменения применяются к следующим запросам сразу после сохранения. Токен остаётся прежним.</p>
     <div className="config-grid">{Object.entries(catalog.scopes).map(([key,label])=><label key={key} className="config-field boolean-field"><SettingCaption label={label} help={key==='network:analyze'?'Проверка занятости IP в разрешённых сетях без резервирования. Учитывает полный каталог, но не раскрывает содержимое закрытых карточек.':`Разрешает действие «${label}». Карточки ограничены выбором этого ключа; записи хранилища — выбором этого ключа и переключателем «Доступно по MCP».`}/><AppInput aria-label={label} type="checkbox" disabled={busy} checked={editing.scopes.includes(key)} onChange={e=>setEditing(old=>({...old,scopes:e.target.checked?[...old.scopes,key]:old.scopes.filter(s=>s!==key)}))}/></label>)}</div>
     {!editing.scopes.length&&<p>Все действия будут запрещены. Позже права можно включить снова.</p>}
     <div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>setEditing(null)}><X size={16}/>Отмена</button><button type="button" className="primary-button" disabled={busy||new Date(client.expires_at).getTime()<=now||JSON.stringify([...editing.scopes].sort())===JSON.stringify([...client.scopes].sort())} onClick={()=>run(savePermissions)}><Save size={16}/>Сохранить права</button></div>
    </div>}
    {!client.revoked_at&&new Date(client.expires_at).getTime()>now&&editing?.id!==client.id&&<div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy||!!editing} onClick={()=>{setError('');setEditing({id:client.id,scopes:[...client.scopes]})}}><SlidersHorizontal size={16}/>Изменить права</button></div>}
    {!client.revoked_at&&new Date(client.expires_at).getTime()>now&&clientsOpen&&<div key={accessRevision}><McpCardAccess clientId={client.id} notify={notify} onSelect={()=>{setAccessTab('cards');setCardClient(client)}}/><McpCredentialAccess clientId={client.id} notify={notify} onSelect={()=>{setAccessTab('credentials');setCardClient(client)}}/></div>}
    <div className="mcp-row"><small>Последний успешный вызов инструмента: {client.last_used_at?new Date(client.last_used_at).toLocaleString():'не было'}</small>{!client.revoked_at&&new Date(client.expires_at).getTime()>now&&<button type="button" className="secondary-button" disabled={busy} onClick={()=>run(async()=>{await api(`/mcp/clients/${client.id}`,'DELETE');setCatalog(old=>({...old,clients:old.clients.map(c=>c.id===client.id?{...c,active:false,revoked_at:new Date().toISOString()}:c)}));if(tokenClientId===client.id){setToken('');setTokenClientId(null)}if(editing?.id===client.id)setEditing(null);notify('Токен отозван')})}><ShieldOff size={16}/>Отозвать токен</button>}</div>
   </article>)}</div></details>
   <McpNetworkSettings notify={notify} onDirty={setNetworkDirty}/>
   <McpLog clients={catalog.clients} scopeLabels={catalog.scopes}/>
  </>}
 </section></>
}
