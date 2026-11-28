import React,{useEffect,useState} from 'react';
import {AppInput} from './FormFields';
import {api} from './api';

export function AuthSettings({notify,onDirty}){
 const [saved,setSaved]=useState(null),[draft,setDraft]=useState(null),[secret,setSecret]=useState(''),[password,setPassword]=useState(''),[reset,setReset]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const dirty=!!saved&&(JSON.stringify(saved)!==JSON.stringify(draft)||!!secret||reset);
 useEffect(()=>{onDirty(dirty);return()=>onDirty(false)},[dirty,onDirty]);
 useEffect(()=>{let live=true;api('/auth/oidc/settings').then(v=>{if(live){setSaved(v);setDraft(v)}}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[]);
 async function act(action){
  setBusy(true);setError('');
  try{
   if(action==='save'){
    const result=await api('/auth/oidc/settings','PUT',{enabled:draft.enabled,issuer:draft.issuer,client_id:draft.client_id,revision:saved.revision,client_secret:secret||null,password,reset_bindings:reset});
    setSaved(result);setDraft(result);setSecret('');setReset(false);notify('Настройки входа сохранены');
   }else if(action==='link'){
    const result=await api('/auth/oidc/link','POST',{password});window.location.assign(result.authorization_url);
   }else{
    await api('/auth/oidc/unlink','POST',{password});const result=await api('/auth/oidc/settings');setSaved(result);setDraft(result);notify('Access Portal отвязан');
   }
  }catch(e){setError(e.message)}finally{setPassword('');setBusy(false)}
 }
 const change=(key,value)=>setDraft(d=>({...d,[key]:value}));
 return <section className="maintenance" aria-label="Настройки входа">
  <h3>Вход</h3><p>Локальный пароль NodeDeck продолжает работать независимо от Access Portal.</p>
  {error&&<p className="error-banner" role="alert">{error}</p>}
  {!draft?<p>Загрузка…</p>:<>
   {!draft.trusted_origins_configured&&<p className="error-banner">Администратору сервера нужно задать доверенные HTTPS-адреса NodeDeck и Access Portal.</p>}
   <label className="config-field boolean-field"><span>Вход через Access Portal</span><AppInput type="checkbox" role="switch" checked={draft.enabled} disabled={busy} onChange={e=>change('enabled',e.target.checked)}/></label>
   <div className="config-grid">
    <label className="config-field">Адрес поставщика входа<AppInput value={draft.issuer} disabled={busy} placeholder="https://portal.example/application/o/nodedeck/" onChange={e=>change('issuer',e.target.value)}/></label>
    <label className="config-field">Идентификатор клиента<AppInput value={draft.client_id} disabled={busy} onChange={e=>change('client_id',e.target.value)}/></label>
    <label className="config-field">Секрет клиента<AppInput type="password" autoComplete="new-password" value={secret} disabled={busy} onChange={e=>setSecret(e.target.value)}/><small>{saved.has_secret?'Секрет сохранён. Введите новый для замены.':'Секрет ещё не сохранён.'}</small></label>
    <div className="config-field">Адрес возврата<small style={{overflowWrap:'anywhere'}}>{draft.callback||'Доверенный адрес не задан'}</small></div>
   </div>
   {(draft.issuer!==saved.issuer||draft.client_id!==saved.client_id)&&<label className="config-field boolean-field"><span>Сбросить все привязки при смене адреса поставщика входа или идентификатора клиента. Потребуются новый секрет клиента и повторная привязка.</span><AppInput type="checkbox" checked={reset} disabled={busy} onChange={e=>setReset(e.target.checked)}/></label>}
   <label className="config-field">Подтвердите локальный пароль<AppInput authentication type="password" autoComplete="current-password" value={password} disabled={busy} onChange={e=>setPassword(e.target.value)}/><small>Требуется для сохранения, привязки и отвязки.</small></label>
   <button type="button" className="primary-button" disabled={busy||!password||!dirty} onClick={()=>act('save')}>Сохранить настройки входа</button>
   <h3>Моя учётная запись</h3><p>{saved.bound?(saved.binding_valid?'Access Portal привязан к вашему аккаунту NodeDeck.':'Локальная учётная запись изменилась. Отвяжите Access Portal и выполните привязку заново.'):'Access Portal не привязан.'}</p>
   <button type="button" className="secondary-button" disabled={busy||!password||dirty||(!saved.bound&&!saved.enabled)} onClick={()=>act(saved.bound?'unlink':'link')}>{saved.bound?'Отвязать Access Portal':'Привязать Access Portal'}</button>
   <small>Привязка выполняется после входа в портал. Имя и email не используются для поиска аккаунта.</small>
  </>}
 </section>
}

export function PortalLogin(){
 const [visible,setVisible]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{let live=true;api('/auth/oidc/status').then(s=>{if(live)setVisible(s.visible===true)}).catch(()=>{});return()=>{live=false}},[]);
 async function login(){setBusy(true);setError('');try{const result=await api('/auth/oidc/login','POST',{});window.location.assign(result.authorization_url)}catch(e){setError(e.message);setBusy(false)}}
 return <>{error&&<p className="error-banner" role="alert">{error}</p>}{visible&&<button type="button" className="secondary-button" disabled={busy} onClick={login}>{busy?'Переход…':'Войти через Access Portal'}</button>}</>
}

export function PortalResult(){
 const [result]=useState(()=>new URLSearchParams(window.location.search).get('access_portal'));
 useEffect(()=>{if(result){const url=new URL(window.location.href);url.searchParams.delete('access_portal');window.history.replaceState(null,'',url.pathname+url.search+url.hash)}},[result]);
 return result==='error'?<p className="error-banner" role="alert">Вход или привязка через Access Portal не выполнены. Повторите попытку или войдите с локальным паролем.</p>:result==='linked'?<p role="status">Access Portal привязан к вашему аккаунту NodeDeck.</p>:null;
}
