import {api} from './api';

export async function copyCredential(value){
 if(navigator.clipboard?.writeText){
  try{await navigator.clipboard.writeText(value);return}catch{throw new Error('Не удалось скопировать в буфер обмена')}
 }
 const el=document.createElement('textarea');el.value=value;el.style.position='fixed';el.style.opacity='0';document.body.append(el);
 let copied=false;
 try{el.select();copied=document.execCommand('copy')}catch{}finally{el.remove()}
 if(!copied)throw new Error('Не удалось скопировать в буфер обмена');
}
export async function performCredentialAction(record,action,notify,serviceId){
 const scoped=serviceId==null?null:await api(`/keys/${record.id}/card-action?service_id=${serviceId}&action=${action}`);
 if(action==='username'){await copyCredential(scoped?scoped.value:record.username);notify('Логин скопирован');return}
 const value=scoped?{secret:scoped.value}:action==='public_key'?{secret:record.public_key}:await api(`/keys/${record.id}/reveal`);
 if(record.kind!=='ssh'){await copyCredential(value.secret);notify(record.kind==='api_key'?'API-ключ скопирован':'Секрет скопирован');return}
 const url=URL.createObjectURL(new Blob([value.secret],{type:'application/octet-stream'}));
 const link=document.createElement('a');link.href=url;link.download=(record.name||'ssh-key').replace(/[^a-zA-Z0-9._-]/g,'_')+(action==='public_key'?'.pub':'.key');document.body.append(link);
 try{link.click();notify('SSH-ключ подготовлен к скачиванию')}finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)}
}
