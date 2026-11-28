import {AppInput} from './FormFields';
import React,{useEffect,useRef,useState} from 'react';
import {RefreshCw,Download,X,Save,Archive} from 'lucide-react';
import {Modal} from './Transfer';
import {api} from './api';

const automationKeys=['check_enabled','auto_install','interval','window','timezone','retention'];
export function UpdateModal({onClose}){
 const [state,setState]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [automation,setAutomation]=useState(null),[backups,setBackups]=useState([]),[retention,setRetention]=useState(3);
 const pending=useRef(false),dirty=useRef(false),retentionDirty=useRef(false),alive=useRef(true);
 async function load(refresh=false){
  if(pending.current)return;
  pending.current=true;setBusy(true);
  try{
   const value=await api(refresh?'/updates/check':'/updates/status');
   if(!alive.current)return;
   setState(value);
   if(!dirty.current)setAutomation(Object.fromEntries(automationKeys.map(k=>[k,value.automation[k]])));
   if(!retentionDirty.current)setRetention(value.automation.retention);
   if(value.operation!=='running')setBackups((await api('/updates/backups')).backups);
   if(refresh)setError('');

  }catch(e){if(alive.current)setError(e.message)}finally{pending.current=false;if(alive.current)setBusy(false)}
 }
 useEffect(()=>{alive.current=true;load();const timer=setInterval(()=>load(),10000);return()=>{alive.current=false;clearInterval(timer)}},[]);
 async function action(path,method,body,section='schedule'){
  if(pending.current)return;
  pending.current=true;setBusy(true);setError('');
  let succeeded=false;
  try{
   await api(path,method,body);succeeded=true;
   if(path.endsWith('/automation')){if(section==='backups')retentionDirty.current=false;else dirty.current=false;}
   else setState(s=>({...s,operation:'running'}));
  }catch(e){setError(e.message)}finally{pending.current=false;setBusy(false);if(succeeded)load()}
 }
 function change(key,value){dirty.current=true;setAutomation(s=>({...s,[key]:value}))}
 const running=state?.operation==='running',disabled=busy||running;
 return <Modal onClose={onClose}>
  <div className="section-heading"><h2>Обновления</h2><button className="icon-button" aria-label="Закрыть" onClick={onClose}><X size={18}/></button></div>
  {state&&<>
   <div className="update-versions"><div><span className="muted">Установлено</span><strong>{state.current_commit?.slice(0,8)||'—'}</strong></div><div><span className="muted">Доступный выпуск</span><strong>{state.latest_commit?.slice(0,8)||'Не проверялся'}</strong></div></div>
   <p className="update-status" role="status">{running?`Операция выполняется: ${state.phase||'подготовка'}`:state.operation==='failed'?'Операция не завершена. Проверьте журнал менеджера.':state.update_available?'Доступно обновление.':state.latest_commit?'Установлен актуальный выпуск.':'Нажмите «Проверить обновления».'}</p>
   {state.checked_at&&<p className="muted">Последняя проверка: {new Date(state.checked_at).toLocaleString()}</p>}
   <div className="dialog-actions"><button className="secondary-button" disabled={disabled} onClick={()=>load(true)}><RefreshCw size={16}/>Проверить обновления</button><button className="primary-button" disabled={disabled||!state.update_apply_available} onClick={()=>action('/updates/apply','POST',{backup:true,commit:state.latest_commit})}><Download size={16}/>Обновить с резервной копией</button></div>
  </>}
  {automation&&<form autoComplete="off" className="update-section" onSubmit={e=>{e.preventDefault();action('/updates/automation','PUT',{...automation,retention:state.automation.retention})}}>
   <h3>Автоматические обновления</h3>
   <div className="config-grid">
    <label className="config-field boolean-field"><span>Проверять новые версии</span><AppInput type="checkbox" checked={!!automation.check_enabled} disabled={disabled} onChange={e=>change('check_enabled',e.target.checked)}/></label>
    <label className="config-field boolean-field"><span>Устанавливать автоматически</span><AppInput type="checkbox" checked={!!automation.auto_install} disabled={disabled} onChange={e=>change('auto_install',e.target.checked)}/></label>
    <label className="config-field"><span>Интервал проверки, минут</span><AppInput disabled={disabled} type="number" min="5" max="1440" required value={automation.interval} onChange={e=>change('interval',Number(e.target.value))}/></label>
    <label className="config-field"><span>Окно установки, ЧЧ:ММ-ЧЧ:ММ</span><AppInput disabled={disabled} required pattern="[0-2][0-9]:[0-5][0-9]-[0-2][0-9]:[0-5][0-9]" value={automation.window} onChange={e=>change('window',e.target.value)}/></label>
    <label className="config-field"><span>Часовой пояс</span><AppInput disabled={disabled} required value={automation.timezone} onChange={e=>change('timezone',e.target.value)}/></label>
   </div>
   <p className="muted">При выключенной автоустановке выполняется только проверка. Перед каждой установкой создаётся резервная копия.</p>
   <div className="dialog-actions"><button type="submit" className="primary-button" disabled={disabled}><Save size={16}/>Сохранить расписание</button></div>
  </form>}
  {state&&<section className="update-section"><h3>Резервные копии</h3><p className="muted">Перед обновлением можно создать и скачать копию. Архив содержит базу, ключ хранилища и конфигурацию — храните его как секрет.</p>
   <form autoComplete="off" className="backup-retention" onSubmit={e=>{e.preventDefault();action('/updates/automation','PUT',Object.fromEntries(automationKeys.map(k=>[k,k==='retention'?Number(retention):state.automation[k]])),'backups')}}>
    <label className="config-field"><span>Автоочистка: сколько последних копий хранить</span><AppInput type="number" min="1" max="365" required disabled={disabled} value={retention} onChange={e=>{retentionDirty.current=true;setRetention(e.target.value)}}/></label>
    <p className="muted">Старые копии удаляются после изменения лимита и после создания резервной копии или обновления. Архив для отката защищён и может сохраняться сверх лимита.</p>
    <div className="dialog-actions"><button type="button" className="secondary-button" disabled={disabled} onClick={()=>{retentionDirty.current=true;setRetention(3)}}>Оставлять 3 копии</button><button type="submit" className="primary-button" disabled={disabled}><Save size={16}/>Сохранить автоочистку</button></div>
   </form>
   <button className="secondary-button" disabled={disabled} onClick={()=>action('/updates/backups','POST',{})}><Archive size={16}/>Создать резервную копию</button>
   <div className="update-backups">{backups.length?backups.map(b=><div className="config-field" key={b.name}><span>{new Date(b.created_at).toLocaleString()} · {b.commit.slice(0,8)} · {(b.size/1024).toFixed(1)} КБ</span><a className="secondary-button" href={`/api/updates/backups/${encodeURIComponent(b.name)}`} download><Download size={16}/>Скачать</a></div>):<p className="muted">Проверенных резервных копий пока нет.</p>}</div>
  </section>}
  {!state&&<button className="secondary-button" disabled={busy} onClick={()=>load(true)}><RefreshCw size={16}/>Проверить обновления</button>}
  {!state&&!error&&<p role="status">Получение состояния…</p>}
  {error&&<p role="alert">{error}</p>}
 </Modal>
}
