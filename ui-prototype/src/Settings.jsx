import {NetworkDiagnostics} from './NetworkDiagnostics';
import {AppInput,AppTextarea} from './FormFields';
import {SettingCaption,settingHelp} from './SettingHelp';
import {AuthSettings,PortalLogin} from './AuthSettings';
import {McpSettings} from './McpSettings';
import {PortCatalog} from './PortCatalog';
import React,{useState,useEffect,useRef} from 'react';
import {Network,Save,Search,RotateCcw,LockKeyhole,Download} from 'lucide-react';
import {api} from './api';
import {fieldLabels as labels} from './labels';
const choices={theme:['light','midnight','ocean','ember','nord','homer'],services_columns:['comfortable','normal','compact'],card_style:['detailed','compact'],pinned_card_size:['classic','classic-sm','medium','compact','compact-big'],default_access_filter:['all','public','login','wol','pinned'],discovery_policy:['off','on_demand','passive','scheduled','adaptive']};
const optionLabels={new_endpoints:'\u041d\u043e\u0432\u044b\u0435 IP \u0438 \u043f\u043e\u0440\u0442\u044b',manual_only:'\u0422\u043e\u043b\u044c\u043a\u043e \u0432\u0440\u0443\u0447\u043d\u0443\u044e',ocean:'Океан',ember:'Тлеющие угли',nord:'Север',homer:'Homer',light:'Светлая',midnight:'Тёмная',safe:'Безопасный список',popular:'Популярные',all_listed:'Все известные',all_tcp:'Все TCP-порты 1–65535',off:'Выключено',on_demand:'По запросу',passive:'Пассивный',scheduled:'По расписанию',adaptive:'Адаптивный',all:'Все',public:'Без входа',wol:'Wake-on-LAN',pinned:'Избранное',classic:'Классический','classic-sm':'Классический малый','compact-big':'Компактный крупный',login:'Со входом',comfortable:'Просторно',normal:'Обычно',compact:'Компактно',detailed:'Подробно',small:'Маленькие',medium:'Средние',large:'Крупные',auto:'Автоматически',weak:'Слабое',strong:'Мощное'};
function group(key,runtime){if(runtime){if(/^(discovery|passive|auto_discovery|weak_dual)/.test(key))return 'Расписание';if(/^arp_/.test(key))return 'Сеть и здоровье';return 'Сканирование'}if(/^(scan_|full_scan|host_|discovery)/.test(key))return 'Обнаружение';if(/^(wol_|sol_|arp_|health_|stale_)/.test(key))return 'Сеть и здоровье';return 'Внешний вид'}
const tabs=['Внешний вид','Обнаружение','Сканирование','Расписание','Сеть и здоровье','Интеграции','Вход','Обслуживание'];
export function SettingsPage({config,onSaved,onOpenAccount,onRestored,notify}){
 const [schema,setSchema]=useState(null),[draft,setDraft]=useState(config),[tab,setTab]=useState(tabs[0]),[query,setQuery]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{api('/settings/schema').then(setSchema).catch(e=>setError(e.message))},[]);
 const changes=Object.fromEntries(Object.entries(draft).filter(([k,v])=>JSON.stringify(v)!==JSON.stringify(config[k])));
 const [mcpDirty,setMcpDirty]=useState(false);
 const [authDirty,setAuthDirty]=useState(false);
 const dirty=Object.keys(changes).length>0||mcpDirty||authDirty;
 useEffect(()=>{const warn=e=>{if(dirty){e.preventDefault();e.returnValue=''}};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn)},[dirty]);
 async function save(e){e.preventDefault();setBusy(true);setError('');try{const result=await api('/settings','PATCH',changes);onSaved(result);setDraft(result);notify('Настройки сохранены')}catch(e){setError(e.message)}finally{setBusy(false)}}
 const fields=schema?[...Object.entries(schema.settings.properties).filter(([k])=>!['runtime_options','wol_broadcast_ip','wol_port','sol_port'].includes(k)).map(([k,s])=>({k,s,r:false})),...Object.entries(schema.runtime.properties).filter(([k])=>!['scan_port_catalog','scan_port_profile'].includes(k)).map(([k,s])=>({k,s,r:true}))]:[];
 function field({k,s,r}){const actual=s.anyOf?.find(x=>x.type!=='null')||s;const value=r?draft.runtime_options?.[k]:draft[k];const opts=choices[k]||actual.enum;const disabled=(k==='discovery_enabled'&&config.discovery_env_locked)||(k==='discovery_policy'&&config.discovery_policy_env_locked);const set=v=>setDraft(d=>r?{...d,runtime_options:{...d.runtime_options,[k]:v}}:{...d,[k]:v});return <label key={k} className={`config-field ${actual.type==='boolean'?'boolean-field':''}`}><span><SettingCaption label={labels[k]||k} help={settingHelp(k,s)}/>{disabled&&<small>Задано переменной окружения</small>}</span>{actual.type==='boolean'?<AppInput aria-label={labels[k]||k} type="checkbox" role="switch" checked={!!value} disabled={disabled||busy} onChange={e=>set(e.target.checked)}/>:opts?<select aria-label={labels[k]||k} disabled={disabled||busy} value={value??''} onChange={e=>set(e.target.value||null)}><option value="">По умолчанию</option>{opts.map(o=><option key={o} value={o}>{optionLabels[o]||o}</option>)}</select>:['custom_css','about_project','author_bio'].includes(k)?<AppTextarea aria-label={labels[k]||k} rows={4} value={value??''} onChange={e=>set(e.target.value)}/>:<AppInput aria-label={labels[k]||k} type={actual.type==='integer'||actual.type==='number'?'number':'text'} step={actual.type==='integer'?1:'any'} min={actual.minimum} max={actual.maximum} value={value??''} autoComplete="off" onChange={e=>set(e.target.value===''?(s.anyOf?.some(x=>x.type==='null')?null:''):actual.type==='integer'||actual.type==='number'?Number(e.target.value):e.target.value)}/>}</label>}
 const maintenance=tab==='Обслуживание'&&!query;
 const showSettingsForm=query||(!maintenance&&tab!=='Вход');
 const matchingFields=fields.filter(({k,r})=>query?`${labels[k]||k} ${k}`.toLowerCase().includes(query.trim().toLowerCase()):group(k,r)===tab);
 const showPorts=query?'справочник tcp портов порты'.includes(query.trim().toLowerCase()):tab==='Сканирование';
 return <section className="settings-page" data-settings-dirty={dirty}>
  <div className="section-heading"><h1>Настройки</h1><span className="subtle-pill">{dirty?'Есть изменения':'Сохранено'}</span></div>
  <div className="settings-layout"><nav className="settings-nav">{tabs.map(t=><button key={t} className={tab===t?'active':''} aria-pressed={tab===t} onClick={()=>{if(t!==tab&&mcpDirty&&!window.confirm('Настройки MCP не сохранены или новый токен ещё не скрыт. Покинуть раздел?'))return;if(t!==tab&&authDirty&&!window.confirm('Настройки входа не сохранены. Покинуть раздел?'))return;setTab(t);setQuery('')}}>{t}</button>)}</nav>
   <div>
    <div role="search" className="search"><Search size={18}/><AppInput type="search" name="settings-filter" aria-label="Поиск по всем настройкам" autoComplete="off" data-1p-ignore="true" data-lpignore="true" spellCheck={false} value={query} onChange={e=>{if(authDirty&&!window.confirm("Настройки входа не сохранены. Покинуть раздел?"))return;setQuery(e.target.value)}} placeholder="Поиск по всем настройкам"/></div>
    {showSettingsForm&&<form autoComplete="off" onSubmit={save}>
     {error&&<p className="error-banner" role="alert">{error}</p>}
     {!schema?<p>Загрузка параметров…</p>:<>
      <div className="settings-intro"><h3>{query?'Результаты поиска':tab}</h3>{tab==='Сканирование'&&!query&&<p>Профиль «Все TCP-порты» проверяет 1–65535. Щадящий режим и лимиты времени могут ограничить проход. Здесь настройки; запуск — на странице сети.</p>}{tab==='Расписание'&&!query&&<p>Расписание используется в режиме «По расписанию». Время — UTC. Формат: 03:00 или 6h.</p>}{tab==='Интеграции'&&!query&&<p>Доступ агентов и приложений через MCP.</p>}</div>
      {showPorts&&<PortCatalog value={draft.runtime_options} disabled={busy} onChange={runtime_options=>setDraft(d=>({...d,runtime_options}))}/>}
      <div className="config-grid">{matchingFields.map(field)}</div>
      {query&&!matchingFields.length&&!showPorts&&<p className="settings-empty">Настройки не найдены.</p>}
     </>}
     <div className="save-bar"><span>{Object.keys(changes).length?`${Object.keys(changes).length} изменённых разделов/полей`:'Все изменения сохранены'}</span><button type="button" className="secondary-button" disabled={!Object.keys(changes).length||busy} onClick={()=>{setDraft(config);setError('')}}><RotateCcw size={16}/>Сбросить</button><button className="primary-button" disabled={!Object.keys(changes).length||busy}><Save size={16}/>{busy?'Сохранение…':'Сохранить'}</button></div>
    </form>}
    {maintenance&&!schema&&<p role={error?'alert':undefined}>{error||'Загрузка параметров…'}</p>}
    {maintenance&&schema&&<Maintenance notify={notify} onOpenAccount={onOpenAccount} onRestored={result=>{onSaved(result);setDraft(result);onRestored?.()}} onLogoSaved={result=>{onSaved(result);setDraft(previous=>({...previous,custom_logo_url:result.custom_logo_url}))}}/>}
    {tab==='Сеть и здоровье'&&!query&&<NetworkDiagnostics/>}
    {tab==='Вход'&&!query&&<AuthSettings notify={notify} onDirty={setAuthDirty}/>}
    {tab==='Интеграции'&&<McpSettings notify={notify} onDirty={setMcpDirty}/>}
   </div>
  </div>
 </section>
}
function Maintenance({notify,onOpenAccount,onRestored,onLogoSaved}){
 const [backup,setBackup]=useState(null),[reading,setReading]=useState(false),[busy,setBusy]=useState(false);
 const selectedBackup=useRef(0);
 useEffect(()=>()=>{selectedBackup.current++},[]);

 async function chooseBackup(e){
  const input=e.currentTarget;
  const file=input.files[0];
  if(!file)return;
  input.value='';
  const selection=++selectedBackup.current;
  setBackup(null);
  setReading(true);
  try{
   const data=JSON.parse(await file.text());
   if(selection!==selectedBackup.current)return;
   if(data?.format!=='netdash-backup'||!Number.isInteger(data.format_version)||
      !data.settings||typeof data.settings!=='object'||Array.isArray(data.settings)){
    notify('Выберите резервную копию NodeDeck.');
    return;
   }
   setBackup({name:file.name,data});
  }catch{
   if(selection===selectedBackup.current)notify('Не удалось прочитать JSON-файл.');
  }finally{
   if(selection===selectedBackup.current)setReading(false);
  }
 }

 async function restore(){
  if(!backup||reading||busy)return;
  setBusy(true);
  try{
   const result=await api('/settings/import','POST',backup.data);
   onRestored(result);
   setBackup(null);
   notify('Резервная копия восстановлена');
  }catch(e){notify(e.message)}
  finally{setBusy(false)}
 }

 async function logo(e){
  const input=e.currentTarget;
  const file=input.files[0];
  if(!file)return;
  input.value='';
  const data=new FormData();
  data.append('file',file);
  setBusy(true);
  try{onLogoSaved(await api('/settings/logo','POST',data));notify('Логотип загружен')}
  catch(e){notify(e.message)}
  finally{setBusy(false)}
 }

 return <div className="maintenance">
  <h3>Учётная запись</h3>
  <button type="button" className="secondary-button" onClick={onOpenAccount}><LockKeyhole size={16}/>Открыть личный аккаунт</button>
  <h3>Резервные копии</h3>
  <p>JSON-копия содержит настройки, приложения, устройства, заметки и хранилище ключей. Профили выключения и их секреты в неё не входят. Храните копию как приватный файл.</p>
  <a className="secondary-button" href="/api/settings/export" download="netdash-backup.json"><Download size={16}/>Скачать резервную копию</a>
  <label className="config-field"><SettingCaption label="Восстановить резервную копию" help="Выберите JSON-копию NodeDeck. Замена данных начнётся после отдельного подтверждения."/><AppInput type="file" aria-label="Восстановить резервную копию" accept="application/json,.json" disabled={busy} onChange={chooseBackup}/></label>
  {reading&&<p role="status">Читаем резервную копию…</p>}
  {backup&&<div className="error-banner">
   <p>Файл <strong>{backup.name}</strong> заменит текущие приложения, настройки, заметки и ключи.</p>
   <button type="button" className="secondary-button" disabled={busy} onClick={restore}>Заменить данные из копии</button>
   <button type="button" disabled={busy} onClick={()=>setBackup(null)}>Отмена</button>
  </div>}
  <h3>Логотип пространства</h3>
  <label className="config-field"><SettingCaption label="Загрузить изображение" help="Выберите изображение логотипа в формате PNG, JPEG, WebP, SVG или ICO."/><AppInput type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml,image/x-icon" disabled={busy} onChange={logo}/></label>
 </div>
}
export function Login({onLogin}){const [error,setError]=useState(''),[busy,setBusy]=useState(false);async function submit(e){e.preventDefault();const f=new FormData(e.currentTarget);setBusy(true);try{await api('/auth/login','POST',Object.fromEntries(f));await onLogin()}catch(e){setError(e.message)}finally{setBusy(false)}}return <div className="login-screen"><form autoComplete="off" onSubmit={submit}><span className="brand-mark"><Network size={24} aria-hidden="true"/></span><h1>Добро пожаловать домой.</h1><p>Войдите в ваше пространство NodeDeck.</p><label className="config-field">Имя пользователя<AppInput authentication name="username" autoComplete="username" required autoFocus/></label><label className="config-field">Пароль<AppInput authentication name="password" type="password" autoComplete="current-password" required/></label>{error&&<p role="alert" className="error-banner">{error}</p>}<button className="primary-button" disabled={busy}>{busy?'Входим…':'Войти'}</button><PortalLogin/></form></div>}
