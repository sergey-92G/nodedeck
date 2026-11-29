import {AppInput} from './FormFields';
import React,{useState} from 'react';
import {Download,Trash2,Plus,Upload,X} from 'lucide-react';
import {api} from './api';
import {Modal} from './Transfer';
import {ConfirmDialog} from './ConfirmDialog';

export function VaultTools({count,onChanged,notify,onAdd,onImport}){
 const [mode,setMode]=useState(null),[password,setPassword]=useState(''),[confirmation,setConfirmation]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const close=()=>{if(!busy){setMode(null);setPassword('');setConfirmation('');setError('')}};
 const open=value=>{setMode(value);setPassword('');setConfirmation('');setError('')};
 async function run(action){setBusy(true);setError('');try{await action()}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function exportVault(){
  const data=await api('/transfer/vault-export','POST',{password});
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const anchor=document.createElement('a');anchor.href=url;anchor.download=`netdash-export-${new Date().toISOString().slice(0,10)}.json`;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  setPassword('');notify?.('Экспорт карточек и хранилища подготовлен');
 }
 const exportFields=<><label className="config-field">Пароль экспорта<AppInput type="password" autoComplete="new-password" minLength={12} maxLength={1024} placeholder="Не менее 12 символов" value={password} disabled={busy} onChange={e=>setPassword(e.target.value)}/></label><button type="button" className="secondary-button" disabled={busy||!count||password.length<12} onClick={()=>run(exportVault)}><Download size={16}/>Скачать зашифрованный JSON</button></>;
 return <><button className="primary-button" onClick={()=>open('actions')}><Plus size={16}/>Действия</button>{mode==='actions'&&<Modal onClose={close}><div className="transfer-panel"><div className="section-heading"><h2>Хранилище</h2><button className="icon-button" aria-label="Закрыть" disabled={busy} onClick={close}><X size={18}/></button></div><section className="action-section"><div><h3>Новая запись</h3><small>Пароль, токен, API-ключ или SSH-ключ</small></div><button className="secondary-button" disabled={busy} onClick={()=>{close();onAdd()}}><Plus size={16}/>Добавить</button></section><section className="action-section"><div><h3>Импорт CSV</h3><small>Пароли из браузера</small></div><button className="secondary-button" disabled={busy} onClick={()=>{close();onImport()}}><Upload size={16}/>Выбрать файл</button></section><section className="action-section action-section-stack"><h3>Экспорт карточек и хранилища</h3><small>Восстановление через импорт приложений</small>{exportFields}{error&&<p className="error-banner" role="alert">{error}</p>}</section><section className="action-section"><div><h3>Очистка хранилища</h3><small>Удаление всех записей с подтверждением</small></div><button className="secondary-button danger-action" disabled={busy||!count} onClick={()=>open('clear')}><Trash2 size={16}/>Очистить</button></section></div></Modal>}{mode==='clear'&&<ConfirmDialog title="Очистить хранилище?" message={`Будут удалены все записи (${count}) и их связи. Карточки приложений сохранятся.`} confirmLabel="Удалить все записи" busy={busy} error={error} disabled={confirmation!=='ОЧИСТИТЬ'} onCancel={close} onConfirm={()=>run(async()=>{await api('/keys/clear','POST',{confirmation});setMode(null);setPassword('');setConfirmation('');await onChanged();notify?.('Хранилище очищено')})}>{exportFields}<label className="config-field">Для удаления введите ОЧИСТИТЬ<AppInput autoComplete="off" value={confirmation} disabled={busy} onChange={e=>setConfirmation(e.target.value)}/></label></ConfirmDialog>}</>;
}
