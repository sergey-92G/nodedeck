import React, {useEffect, useRef, useState} from 'react';
import {Plus, Save, Search, Star, Trash2, X} from 'lucide-react';
import {api} from './api';
import {AppInput, AppTextarea} from './FormFields';
import {ConfirmDialog} from './ConfirmDialog';

const emptyNote = {title:'', content:'', color:'green', pinned:false};

export function NotesPage({notify}) {
 const [rows, setRows] = useState([]);
 const [error, setError] = useState('');
 const [edit, setEdit] = useState(null);
 const [query, setQuery] = useState('');

 async function load() {
  try {
   setRows(await api('/notes'));
   setError('');
  } catch (e) {
   setError(e.message);
  }
 }

 useEffect(() => {load()}, []);

 return <section className="resource-page">
  <div className="section-heading">
   <div><h1>Ваши заметки</h1><p>Идеи, адреса и инструкции рядом с приложениями.</p></div>
   <button className="primary-button" onClick={() => setEdit(emptyNote)}><Plus size={16}/>Добавить</button>
  </div>
  <label className="search"><Search size={18}/><AppInput value={query} onChange={e => setQuery(e.target.value)} placeholder="Поиск"/></label>
  {error && <p role="alert" className="error-banner">{error}</p>}
  <div className="resource-grid">
   {rows.filter(note => note.title.toLowerCase().includes(query.toLowerCase()))
    .sort((a, b) => Number(b.pinned) - Number(a.pinned))
    .map(note => <article className="resource-card" key={note.id}>
     <h3>{note.pinned && <Star size={15}/>} {note.title}</h3>
     <p className="preserve-lines">{note.content}</p>
     <div className="resource-actions">
      <button className="secondary-button" onClick={() => setEdit(note)}>Редактировать</button>
     </div>
    </article>)}
  </div>
  {!rows.length && !error && <div className="empty"><h3>Здесь пока пусто</h3><p>Добавьте первую запись.</p></div>}
  {edit && <NoteEditor initial={edit} onClose={() => setEdit(null)} onSaved={async () => {setEdit(null); await load()}} notify={notify}/>}
 </section>;
}

function NoteEditor({initial, onClose, onSaved, notify}) {
 const [draft, setDraft] = useState(initial);
 const [busy, setBusy] = useState(false);
 const [error, setError] = useState('');
 const [confirmDelete, setConfirmDelete] = useState(false);
 const dialog = useRef(null);
 const path = initial.id ? `/notes/${initial.id}` : '/notes';

 useEffect(() => {
  const prior = document.activeElement;
  dialog.current.showModal();
  return () => prior?.focus();
 }, []);

 async function save(e) {
  e.preventDefault();
  setBusy(true);
  setError('');
  try {
   const {title, content, color, pinned} = draft;
   await api(path, initial.id ? 'PATCH' : 'POST', {title, content, color, pinned});
   await onSaved();
   notify('Сохранено');
  } catch (e) {
   setError(e.message);
  } finally {
   setBusy(false);
  }
 }

 async function remove() {
  setBusy(true);
  setError('');
  try {
   await api(path, 'DELETE');
   await onSaved();
   notify('Запись удалена');
  } catch (e) {
   setError(e.message);
  } finally {
   setBusy(false);
  }
 }

 return <dialog ref={dialog} className="editor-dialog record-dialog" aria-label="Заметка" onCancel={e => {if (busy) e.preventDefault(); else onClose()}}>
  <form autoComplete="off" className="dialog-content" onSubmit={save}>
   <button type="button" disabled={busy} className="icon-button close-dialog" title="Закрыть" aria-label="Закрыть" onClick={onClose}><X size={20}/></button>
   <h2>Заметка</h2>
   <div className="config-grid">
    <label className="config-field"><span>Заголовок</span><AppInput required value={draft.title} onChange={e => setDraft({...draft, title:e.target.value})}/></label>
    <label className="config-field wide-field"><span>Текст</span><AppTextarea rows={2} value={draft.content || ''} onChange={e => setDraft({...draft, content:e.target.value})}/></label>
    <label className="config-field"><span>Цвет</span><AppInput value={draft.color ?? ''} onChange={e => setDraft({...draft, color:e.target.value})}/></label>
    <label className="config-field boolean-field"><span>Закрепить</span><AppInput type="checkbox" checked={!!draft.pinned} onChange={e => setDraft({...draft, pinned:e.target.checked})}/></label>
   </div>
   {error && <p className="error-banner" role="alert">{error}</p>}
   <div className="dialog-actions">
    <button className="primary-button" disabled={busy}><Save size={16}/>{busy ? 'Сохранение…' : 'Сохранить'}</button>
    {initial.id && <button type="button" disabled={busy} className="secondary-button" onClick={() => setConfirmDelete(true)}><Trash2 size={16}/>Удалить</button>}
   </div>
   {confirmDelete && <ConfirmDialog title="Удалить запись?" name={initial.title} message="Действие нельзя отменить." busy={busy} error={error} onCancel={() => setConfirmDelete(false)} onConfirm={remove}/>}
  </form>
 </dialog>;
}
