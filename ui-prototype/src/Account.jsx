import React,{useEffect,useRef,useState} from 'react';
import {X,LockKeyhole,Archive,Download,RefreshCw,LogOut} from 'lucide-react';
import {Modal} from './Transfer';
import {AppInput} from './FormFields';
import {api} from './api';
import './account.css';

function AccountBackups(){
 const [backups,setBackups]=useState([]),[running,setRunning]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[loaded,setLoaded]=useState(false);
 const alive=useRef(false),pending=useRef(false);
 async function load(){
  if(pending.current)return;
  pending.current=true;setBusy(true);
  try{
   const state=await api('/updates/status');
   if(!alive.current)return;
   setRunning(state.operation==='running');
   if(state.operation==='running'){setError('');return;}
   const result=await api('/updates/backups');
   if(!alive.current)return;
   setBackups(result.backups);setLoaded(true);
   setError(state.operation==='failed'?'Последняя операция менеджера завершилась ошибкой. Можно скачать ранее созданную копию.':'');
  }catch(e){if(alive.current)setError(e.message)}
  finally{pending.current=false;if(alive.current)setBusy(false)}
 }
 useEffect(()=>{alive.current=true;load();return()=>{alive.current=false}},[]);
 useEffect(()=>{if(!running)return;const timer=setInterval(load,3000);return()=>clearInterval(timer)},[running]);
 async function create(){
  if(pending.current)return;
  pending.current=true;setBusy(true);setError('');
  try{await api('/updates/backups','POST',{});if(alive.current)setRunning(true)}
  catch(e){if(alive.current)setError(e.message)}
  finally{pending.current=false;if(alive.current)setBusy(false)}
 }
 return <section className="account-section" aria-labelledby="account-backups-title">
  <h3 id="account-backups-title"><Archive size={17}/>Резервные копии</h3>
  <p className="muted">Полная копия NodeDeck: база всех записей, конфигурация и ключ хранилища. Архив содержит секреты — храните его в защищённом месте.</p>
  <div className="account-actions"><button className="secondary-button" disabled={busy||running} onClick={create}><Archive size={16}/>Создать копию</button><button className="icon-button" disabled={busy} onClick={load} aria-label="Обновить резервные копии"><RefreshCw size={16}/></button></div>
  {running&&<p role="status">Менеджер выполняет операцию. Список обновится автоматически.</p>}
  {error&&<p role="alert">{error}</p>}
  {!loaded&&!error&&<p role="status">Загрузка резервных копий…</p>}
  {loaded&&!backups.length&&<p className="muted">Резервных копий пока нет.</p>}
  <p className="muted">Для переноса основных данных также доступен JSON-экспорт. Он не заменяет полную копию: профили выключения и их секреты не входят.</p><a className="secondary-button" href="/api/settings/export" download="netdash-backup.json"><Download size={16}/>Скачать JSON-копию</a>
  <div className="account-backups">{backups.map(b=><div className="account-backup" key={b.name}><div><strong>{new Date(b.created_at).toLocaleString('ru-RU')}</strong><small className="muted">{(b.size/1024/1024).toFixed(2)} МиБ · {b.commit?.slice(0,8)||'—'}</small></div><a className="secondary-button" href={`/api/updates/backups/${encodeURIComponent(b.name)}`} download aria-label={`Скачать копию от ${new Date(b.created_at).toLocaleString('ru-RU')}`}><Download size={16}/>Скачать</a></div>)}</div>
 </section>;
}

export function AccountModal({username,onClose,onLogout}){
 const [tab,setTab]=useState('password'),[current,setCurrent]=useState(''),[next,setNext]=useState(''),[repeat,setRepeat]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 async function change(e){
  e.preventDefault();if(busy)return;setError('');setMessage('');
  if(next!==repeat){setError('Новые пароли не совпадают.');return}
  if(new TextEncoder().encode(next).length>72){setError('Пароль не должен превышать 72 байта UTF-8.');return}
  setBusy(true);
  try{await api('/auth/password','PATCH',{current_password:current,new_password:next});setCurrent('');setNext('');setRepeat('');setMessage('Пароль изменён. Для следующего локального входа используйте новый пароль.')}
  catch(e){setError(e.message)}finally{setBusy(false)}
 }
 async function logout(){setBusy(true);setError('');try{await api('/auth/logout','POST');onLogout()}catch(e){setError(e.message);setBusy(false)}}
 return <Modal onClose={onClose} className="account-dialog">
  <div className="section-heading"><div><h2>Личный аккаунт</h2><span className="muted">{username}</span></div><button className="icon-button" aria-label="Закрыть" onClick={onClose}><X size={18}/></button></div>
  <div className="account-tabs" aria-label="Раздел аккаунта"><button className="secondary-button" aria-pressed={tab==='password'} onClick={()=>setTab('password')}>Пароль</button><button className="secondary-button" aria-pressed={tab==='backups'} onClick={()=>setTab('backups')}>Резервные копии</button></div>
  {tab==='password'?<form className="account-section" onSubmit={change}>
   <h3><LockKeyhole size={17}/>Смена пароля</h3>
   <p className="muted">От 8 символов, не более 72 байт UTF-8. Если настроен вход через Access Portal, после смены пароля потребуется повторная привязка в настройках входа.</p>
   <label className="config-field"><span>Текущий пароль</span><AppInput authentication autoComplete="current-password" name="current-password" type="password" required value={current} disabled={busy} onChange={e=>setCurrent(e.target.value)}/></label>
   <label className="config-field"><span>Новый пароль</span><AppInput authentication autoComplete="new-password" name="new-password" type="password" required minLength={8} maxLength={72} value={next} disabled={busy} onChange={e=>setNext(e.target.value)}/></label>
   <label className="config-field"><span>Повторите новый пароль</span><AppInput authentication autoComplete="new-password" name="confirm-password" type="password" required value={repeat} disabled={busy} onChange={e=>setRepeat(e.target.value)}/></label>
   <button className="primary-button" disabled={busy} type="submit">{busy?'Сохранение…':'Изменить пароль'}</button>
  </form>:<AccountBackups/>}
  {error&&<p role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
  <footer className="account-footer"><button className="secondary-button" disabled={busy} onClick={logout}><LogOut size={16}/>Выйти из аккаунта</button></footer>
 </Modal>;
}
