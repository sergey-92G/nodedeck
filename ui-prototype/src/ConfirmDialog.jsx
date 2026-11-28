import React,{useEffect,useId,useRef} from 'react';
import {createPortal} from 'react-dom';
import {createRoot} from 'react-dom/client';
import {Trash2,TriangleAlert} from 'lucide-react';

export function ConfirmDialog({title,name,detail,message,confirmLabel='Удалить',busy=false,error='',onConfirm,onCancel,destructive=true,children,disabled=false}){
 const ref=useRef(null),lock=useRef(false),id=useId();
 useEffect(()=>{const prior=document.activeElement,dialog=ref.current;dialog.showModal();return()=>{dialog.close();if(prior?.isConnected)prior.focus()}},[]);
 async function confirm(){if(busy||disabled||lock.current)return;lock.current=true;try{await onConfirm()}finally{lock.current=false}}
 return createPortal(<dialog ref={ref} className="editor-dialog confirm-dialog" role="alertdialog" aria-labelledby={`${id}-title`} aria-describedby={`${id}-message`} onClick={e=>e.stopPropagation()} onCancel={e=>{e.preventDefault();e.stopPropagation();if(!busy&&!lock.current)onCancel()}}><div className="dialog-content confirmation-panel"><span className="confirmation-icon">{destructive?<Trash2 size={22}/>:<TriangleAlert size={22}/>}</span><h2 id={`${id}-title`}>{title}</h2>{name&&<div className="confirmation-record"><strong>{name}</strong>{detail&&<small>{detail}</small>}</div>}<p id={`${id}-message`}>{message}</p>{children}{error&&<p role="alert" className="error-banner">{error}</p>}<div className="dialog-actions"><button type="button" autoFocus className="secondary-button" disabled={busy} onClick={()=>{if(!lock.current)onCancel()}}>Отмена</button><button type="button" className={destructive?'confirmation-button':'primary-button'} disabled={busy||disabled} onClick={confirm}>{busy?'Выполняется…':confirmLabel}</button></div></div></dialog>,document.body);
}
let activeConfirmation=null;
export function confirmAction(options){
 if(activeConfirmation)return Promise.resolve(false);
 const host=document.createElement('div');document.body.append(host);const root=createRoot(host);
 const promise=new Promise(resolve=>{const finish=value=>{root.unmount();host.remove();activeConfirmation=null;resolve(value)};root.render(<ConfirmDialog {...options} onConfirm={()=>finish(true)} onCancel={()=>finish(false)}/>)});
 activeConfirmation=promise;return promise;
}
