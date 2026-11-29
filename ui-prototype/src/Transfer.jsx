import {AppInput} from './FormFields';
import React,{useEffect,useMemo,useRef,useState} from 'react';
import {Download,Upload,FileJson,Plus,X,Globe,KeyRound,Search} from 'lucide-react';
import {createPortal} from 'react-dom';
import {api} from './api';
import {serviceIcons} from './serviceIcons';
import './service-card.css';

export function Modal({children,onClose,className=''}){
 const ref=useRef(null),backdropPress=useRef(false);
 useEffect(()=>{const prior=document.activeElement;const el=ref.current;el.showModal();return()=>{el.close();prior?.focus()}},[]);
 return <dialog ref={ref} className={`editor-dialog record-dialog ${className}`} onPointerDown={e=>{const r=e.currentTarget.getBoundingClientRect();backdropPress.current=e.target===e.currentTarget&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)}} onClick={e=>{const outside=backdropPress.current;backdropPress.current=false;if(!outside||e.target!==e.currentTarget)return;const r=e.currentTarget.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom){e.stopPropagation();onClose()}}} onCancel={e=>{e.preventDefault();onClose()}}><div className="dialog-content">{children}</div></dialog>;
}
function download(data,name){
 const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
 const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function parseDocument(text){
 let value;
 try{value=JSON.parse(text.replace(/^\uFEFF/,''))}
 catch{throw Error('Некорректный JSON. Проверьте кавычки, запятые и переносы строк в файле.')}
 if(value===null||typeof value!=='object'||Array.isArray(value))throw Error('В корне файла ожидается объект NodeDeck.');
 return value;
}
export function TransferModal({onClose,onSaved,notify,onAdd}){
 const fileInput=useRef(null),previewWindow=useRef(null);
 const [previewRoot,setPreviewRoot]=useState(null),[selected,setSelected]=useState([]);
 useEffect(()=>()=>{previewWindow.current?.close()},[]);
 function openPreview(){
  if(previewWindow.current&&!previewWindow.current.closed){previewWindow.current.focus();return;}
  const tab=window.open('about:blank','_blank');
  if(!tab){setError('Разрешите открытие вкладки предпросмотра в браузере');return;}
  tab.document.title='Предпросмотр импорта · NodeDeck';
  tab.document.documentElement.className=window.document.documentElement.className;
  Object.assign(tab.document.documentElement.dataset,window.document.documentElement.dataset);
  tab.document.documentElement.lang='ru';
  const viewport=tab.document.createElement('meta');viewport.name='viewport';viewport.content='width=device-width, initial-scale=1';tab.document.head.appendChild(viewport);
  tab.document.body.className=window.document.body.className;
  window.document.querySelectorAll('link[rel="stylesheet"],style').forEach(node=>tab.document.head.appendChild(node.cloneNode(true)));
  const root=tab.document.createElement('div');root.className=window.document.querySelector('.shell')?.className||'shell';tab.document.body.appendChild(root);
  previewWindow.current=tab;setPreviewRoot(root);
  tab.addEventListener('pagehide',()=>{previewWindow.current=null;setPreviewRoot(null)},{once:true});
 }
 function toggleCard(card,checked){setSelected(current=>checked?[...new Set([...current,...card.refs])]:current.filter(ref=>!card.refs.includes(ref)))}
 const [password,setPassword]=useState(''),[document,setDocument]=useState(null),[fileName,setFileName]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [unlinked,setUnlinked]=useState(0),[includeUnlinked,setIncludeUnlinked]=useState(false),[groupCount,setGroupCount]=useState(0),[includeGroups,setIncludeGroups]=useState(false);
 const [preview,setPreview]=useState(null),[previewBusy,setPreviewBusy]=useState(false),[previewError,setPreviewError]=useState(''),[query,setQuery]=useState(''),[limit,setLimit]=useState(24);
 const [importPassword,setImportPassword]=useState('');
 const [mergeWarning,setMergeWarning]=useState('');
 useEffect(()=>{
  const controller=new AbortController();let active=true;setMergeWarning('');setPreview(null);setSelected([]);setUnlinked(0);setIncludeUnlinked(false);setGroupCount(0);setIncludeGroups(false);setPreviewError('');setQuery('');setLimit(24);
  if(!document||(document.format==='netdash-encrypted'&&importPassword.length<12)){setPreviewBusy(false);return;}
  setPreviewBusy(true);
  const timer=setTimeout(async()=>{try{const result=await api('/transfer/preview','POST',{document,...(importPassword?{password:importPassword}:{})},{signal:controller.signal});if(active){setMergeWarning(result.merge_warning||'');setPreview(result.cards);setUnlinked(result.unlinked_credentials||0);setGroupCount(result.groups||0);setIncludeUnlinked(false);setSelected(result.cards.flatMap(card=>card.refs))}}catch(e){if(active)setPreviewError(e.message)}finally{if(active)setPreviewBusy(false)}},350);
  return()=>{active=false;clearTimeout(timer);controller.abort()};
 },[document,importPassword]);
 const selectedSet=useMemo(()=>new Set(selected),[selected]);
 const address=card=>card.port>0?`${card.host}:${card.port}`:card.host;
 const visibleCards=(preview||[]).filter(card=>[card.name,`${card.host}:${card.port}`,card.group].some(value=>(value||'').toLowerCase().includes(query.trim().toLowerCase())));
 const restoreOptions=<>{unlinked>0&&<label className="transfer-select-all"><AppInput type="checkbox" disabled={busy} checked={includeUnlinked} onChange={e=>setIncludeUnlinked(e.target.checked)}/>Восстановить записи без приложения · {unlinked}</label>}{groupCount>0&&<label className="transfer-select-all"><AppInput type="checkbox" disabled={busy} checked={includeGroups} onChange={e=>setIncludeGroups(e.target.checked)}/>Все группы, включая пустые · {groupCount}</label>}</>;
 const previewCards=(<section className="transfer-preview" aria-label="Предпросмотр карточек"><div className="section-heading"><h3>Предпросмотр · {preview?.length||0}</h3><small>Новых: {(preview||[]).filter(card=>!card.existing).length} · Существующих: {(preview||[]).filter(card=>card.existing).length}</small></div>
 <label className="search"><Search size={16}/><AppInput aria-label="Поиск в предпросмотре" placeholder="Название, адрес или группа" value={query} onChange={e=>{setQuery(e.target.value);setLimit(24)}}/></label>
 <div className="group-board transfer-preview-grid">{visibleCards.slice(0,limit).map((card,index)=>{const Icon=serviceIcons[card.icon]?.Icon||Globe;return <article key={index} className="app-card service-tile"><div className="card-top"><AppInput type="checkbox" aria-label={`Импортировать ${card.name}`} disabled={busy} checked={card.refs.every(ref=>selectedSet.has(ref))} onChange={e=>toggleCard(card,e.target.checked)}/><span className="app-icon slate"><Icon size={22}/></span><div className="app-link"><h3 title={card.name}>{card.name}</h3></div></div><div className="card-footer"><span className="endpoint"><span className="endpoint-address" title={`${card.host}:${card.port}`}>{card.host}{card.port>0&&<span className="port">:{card.port}</span>}</span></span><span className="protocol">{(card.protocol||'').toUpperCase()}</span></div><div className="service-group-tags"><span className="service-group-label">{card.group||'Без группы'}</span></div><div className="transfer-preview-state"><span className={card.existing?'':'is-new'}>{card.existing?'Существующая':'Новая карточка'}</span>{card.credentials>0&&<span title="Доступы из файла"><KeyRound size={13}/>{card.credentials}</span>}</div></article>})}</div>
 {visibleCards.length===0&&<small>Ничего не найдено</small>}
 {visibleCards.length>limit&&<button className="secondary-button" onClick={()=>setLimit(value=>value+24)}>Показать ещё</button>}
 </section>);
 async function run(fn){setBusy(true);setError('');try{await fn()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <Modal onClose={()=>!busy&&onClose()}><div className="transfer-panel"><div className="section-heading"><h2>Приложения</h2><button className="icon-button" aria-label="Закрыть" disabled={busy} onClick={onClose}><X size={18}/></button></div>
 {onAdd&&<section className="action-section"><div><h3>Новая карточка</h3><small>Добавление приложения вручную</small></div><button className="secondary-button" disabled={busy} onClick={onAdd}><Plus size={16}/>Добавить</button></section>}
 <section className="action-section action-section-stack"><h3>Импорт и экспорт</h3><small>Существующие карточки дополняются. Сохранённые доступы не заменяются.</small>
 <div className="transfer-file"><FileJson size={24}/><div><strong title={fileName}>{fileName||'Карточки и доступы'}</strong><small>JSON · до 5 МБ</small></div><button className="secondary-button" disabled={busy} onClick={()=>fileInput.current?.click()}><Upload size={16}/>{fileName?'Заменить':'Выбрать файл'}</button>{document&&<button className="icon-button" aria-label="Убрать файл" disabled={busy} onClick={()=>{setDocument(null);setPreview(null);setFileName('');setPassword('');setImportPassword('')}}><X size={16}/></button>}<AppInput ref={fileInput} hidden type="file" accept=".json,application/json" disabled={busy} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(!file)return;run(async()=>{if(file.size>5000000)throw Error('Файл превышает 5 МБ');const parsed=parseDocument(await file.text());setPassword('');setImportPassword('');setPreview(null);setDocument(parsed);setFileName(file.name)})}}/></div>
 {(!document||document.format==='netdash-encrypted')&&<label className="config-field">{document?'Пароль импорта':'Пароль экспорта'}<AppInput type="password" autoComplete="new-password" placeholder="Для переноса доступов · от 12 символов" value={password} disabled={busy} onChange={e=>{if(document){setPreview(null);setImportPassword('')}setPassword(e.target.value)}} minLength={12}/></label>}
 {document?.format==='netdash-encrypted'&&!importPassword&&<button className="secondary-button" disabled={password.length<12||busy} onClick={()=>setImportPassword(password)}>Открыть предпросмотр</button>}
 {previewBusy&&<p className="transfer-preview-message" role="status">Подготовка предпросмотра…</p>}
 {previewError&&<p role="alert" className="error-banner">{previewError}</p>}
 {document?.format==='netdash-encrypted'&&password.length<12&&<p className="transfer-preview-message">Введите пароль для предпросмотра.</p>}
 {preview&&<>{mergeWarning&&<p role="status">При выборе всего файла: {mergeWarning}</p>}{restoreOptions}<div className="section-heading"><button className="secondary-button" onClick={openPreview}>Предпросмотр · {preview.length}</button><small>Выбрано: {preview.filter(card=>card.refs.every(ref=>selectedSet.has(ref))).length}</small></div>
 <label className="transfer-select-all"><AppInput type="checkbox" disabled={busy||!preview.length} checked={preview.length>0&&preview.every(card=>card.refs.every(ref=>selectedSet.has(ref)))} onChange={e=>setSelected(e.target.checked?preview.flatMap(card=>card.refs):[])}/>Выбрать все</label>
 <div className="transfer-selection-list">{preview.slice(0,limit).map(card=><label key={card.refs[0]}><AppInput type="checkbox" disabled={busy} checked={card.refs.every(ref=>selectedSet.has(ref))} onChange={e=>toggleCard(card,e.target.checked)}/><span>{card.name}<small>{address(card)}</small></span></label>)}</div>{preview.length>limit&&<button className="secondary-button" onClick={()=>setLimit(n=>n+24)}>Показать ещё</button>}</>}
 {previewRoot&&createPortal(<main className="transfer-preview-page"><div className="section-heading"><h1>NodeDeck · Импорт приложений</h1><button className="secondary-button" onClick={()=>previewWindow.current?.close()}>Вернуться</button></div>{preview? <>{mergeWarning&&<p role="status">При выборе всего файла: {mergeWarning}</p>}{restoreOptions}<label className="transfer-select-all"><AppInput type="checkbox" disabled={busy||!visibleCards.length} checked={visibleCards.length>0&&visibleCards.every(card=>card.refs.every(ref=>selectedSet.has(ref)))} onChange={e=>{const refs=new Set(visibleCards.flatMap(card=>card.refs));const checked=e.target.checked;setSelected(current=>checked?[...new Set([...current,...refs])]:current.filter(ref=>!refs.has(ref)))}}/>Выбрать найденные · {preview.filter(card=>card.refs.every(ref=>selectedSet.has(ref))).length} / {preview.length}</label>{previewCards}</>:<p>Выберите файл в окне импорта.</p>}</main>,previewRoot)}
 {error&&<p role="alert" className="error-banner">{error}</p>}
 <div className="transfer-actions"><button disabled={busy} className="secondary-button" onClick={()=>run(async()=>{download(await api('/transfer/template'),'netdash-template.json');notify('Заполните секреты в шаблоне или удалите ненужные записи credentials')})}><Download size={16}/>Шаблон</button><button disabled={busy||!!document||!!password&&password.length<12} className="secondary-button" onClick={()=>run(async()=>download(await api('/transfer/export','POST',password?{password}:{}),'netdash-export.json'))}><Download size={16}/>Экспорт</button><button disabled={busy||!preview||(!selected.length&&!includeUnlinked&&!includeGroups)||previewBusy||!!importPassword&&importPassword.length<12} className="primary-button" onClick={()=>run(async()=>{const result=await api('/transfer/import','POST',{document,selected_refs:selected,include_unlinked_credentials:includeUnlinked,include_all_groups:includeGroups,...(importPassword?{password:importPassword}:{})});notify(`Группы: ${result.groups}. Карточки: +${result.cards}, дополнено ${result.updated_cards}. Доступы: +${result.credentials}, повторов пропущено ${result.reused_credentials}`);onClose();try{await onSaved()}catch{notify('Импорт завершён. Обновите страницу для просмотра изменений.')}})}><Upload size={16}/>Импортировать</button></div>
 </section></div></Modal>;
}
