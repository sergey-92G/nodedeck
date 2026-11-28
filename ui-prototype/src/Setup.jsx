import {AppInput} from './FormFields';
import React, {useEffect, useState} from 'react';
import {Network, ShieldCheck, ArrowRight, Eye, EyeOff} from 'lucide-react';
import {api} from './api';

export function Setup({onComplete}) {
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[visible,setVisible]=useState(false);
 const [networks,setNetworks]=useState([]),[network,setNetwork]=useState('');
 useEffect(()=>{let active=true;api('/auth/setup').then(state=>{if(active)setNetworks(state.detected_cidrs||[])}).catch(()=>{});return()=>{active=false}},[]);
 async function submit(event) {
  event.preventDefault();
  const data=Object.fromEntries(new FormData(event.currentTarget));
  data.username=data.username.trim();
  if(!/^[A-Za-z0-9_.-]{3,64}$/.test(data.username)){setError('Логин: от 3 до 64 символов — латинские буквы, цифры, точка, дефис или подчёркивание.');return;}
  if(data.password.length<8||new TextEncoder().encode(data.password).length>72||!data.password.trim()){setError('Пароль должен содержать от 8 символов и занимать не более 72 байт.');return;}
  if(data.password!==data.password_confirm){setError('Пароли не совпадают.');return;}
  setError('');setBusy(true);
  try{await api('/auth/setup','POST',data);await onComplete()}
  catch(e){if(e.status===409){await onComplete()}else{setError(e.message)}}
  finally{setBusy(false)}
 }
 return <main className="login-screen setup-screen"><form autoComplete="off" onSubmit={submit}>
  <span className="brand-mark"><Network size={24} aria-hidden="true"/></span>
  <span className="setup-eyebrow">NODEDECK · ПЕРВЫЙ ЗАПУСК</span>
  <h1>Ваш дом.<br/>Ваше пространство.</h1>
  <p>Создайте учётную запись для доступа к приложениям и управления инфраструктурой.</p>
  <label className="config-field">Логин<AppInput authentication name="username" autoComplete="username" minLength={3} maxLength={64} pattern="[A-Za-z0-9_.\-]+" required autoFocus aria-describedby="username-hint"/></label>
  <small id="username-hint">Латинские буквы, цифры, точка, дефис или подчёркивание. От 3 до 64 символов.</small>
  <label className="config-field">Пароль<span className="setup-password"><AppInput authentication name="password" type={visible?'text':'password'} autoComplete="new-password" minLength={8} maxLength={72} required aria-describedby="password-hint"/><button type="button" className="icon-button" title={visible?'Скрыть пароль':'Показать пароль'} aria-label={visible?'Скрыть пароль':'Показать пароль'} aria-pressed={visible} onClick={()=>setVisible(!visible)}>{visible?<EyeOff size={18}/>:<Eye size={18}/>}</button></span></label>
  <small id="password-hint">От 8 символов, не более 72 байт. Для кириллицы и эмодзи предел достигается раньше.</small>
  <label className="config-field">Повторите пароль<AppInput authentication name="password_confirm" type={visible?'text':'password'} autoComplete="new-password" required/></label>
  <label className="config-field">Подсеть для сканирования<AppInput name="scan_cidr" list="setup-networks" value={network} onChange={event=>setNetwork(event.target.value)} placeholder="192.168.10.0/24" autoComplete="off" required aria-describedby="network-hint"/></label>
  <datalist id="setup-networks">{networks.map(cidr=><option key={cidr} value={cidr}/>)}</datalist>
  <small id="network-hint">Выберите подсеть из подсказок или введите свою. Сканирование запускается вручную.</small>
  {error&&<p role="alert" className="error-banner">{error}</p>}
  <button className="primary-button" disabled={busy}>{busy?'Создаём пространство…':'Создать пользователя'}<ArrowRight size={17}/></button>
  <div className="setup-note"><ShieldCheck size={18}/><span>Учётная запись хранится на вашем сервере. После создания регистрация закроется.</span></div>
 </form></main>
}
