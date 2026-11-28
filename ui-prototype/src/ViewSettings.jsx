import React,{useEffect,useRef,useState} from 'react';
import {SlidersHorizontal,X} from 'lucide-react';
import './view-settings.css';
const defaults={columns:'auto',density:'compact',gap:'small',address:true,protocol:true,credentials:true,title:'2'};
function normalize(value){
 const v=value&&typeof value==='object'?value:{};
 return Object.fromEntries(Object.entries(defaults).map(([key,fallback])=>[key,typeof fallback==='boolean'?(typeof v[key]==='boolean'?v[key]:fallback):({columns:['auto','1','2','3','4','5','6'],density:['compact','normal'],gap:['small','normal'],title:['1','2']}[key].includes(v[key])?v[key]:fallback)]));
}
export function useCardDisplay(scope){
 const key=`nd-card-display-${scope}`;
 const [value,setValue]=useState(()=>{try{return normalize(JSON.parse(localStorage.getItem(key)))}catch{return {...defaults}}});
 useEffect(()=>{try{localStorage.setItem(key,JSON.stringify(value))}catch{}},[key,value]);
 return [value,setValue];
}
export function cardDisplayProps(value){return {
 'data-card-density':value.density,'data-card-gap':value.gap,'data-card-title':value.title,
 'data-card-address':String(value.address),'data-card-protocol':String(value.protocol),
 'data-card-credentials':String(value.credentials),
 style:{'--display-track':value.columns==='auto'?'240px':`calc((100% - ${Number(value.columns)-1} * var(--display-gap)) / ${value.columns})`}
};}
export function ViewSettings({value,onChange,view}){
 const [open,setOpen]=useState(false),root=useRef(null),trigger=useRef(null);
 useEffect(()=>{
  if(!open)return;
  const outside=e=>{if(!root.current?.contains(e.target))setOpen(false)};
  const escape=e=>{if(e.key==='Escape'){setOpen(false);trigger.current?.focus()}};
  document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
  return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape)};
 },[open]);
 const update=(key,v)=>onChange({...value,[key]:v});
 return <div className="view-settings" ref={root}>
  <button type="button" className="icon-button" ref={trigger} title="Настроить вид" aria-label="Настроить вид" aria-expanded={open} onClick={()=>setOpen(!open)}><SlidersHorizontal size={18}/></button>
  {open&&<section className="view-settings-panel" aria-label="Настройки вида">
   <div className="view-settings-heading"><strong>Настроить вид</strong><button type="button" className="icon-button" aria-label="Закрыть настройки вида" onClick={()=>{setOpen(false);trigger.current?.focus()}}><X size={16}/></button></div>
   <label>Колонки<select aria-label="Колонки" disabled={view==='list'} value={value.columns} onChange={e=>update('columns',e.target.value)}>{['auto','1','2','3','4','5','6'].map(v=><option key={v} value={v}>{v==='auto'?'Авто':v}</option>)}</select></label>
   <small>{view==='list'?'Колонки доступны в режиме карточек.':'На узком экране колонок будет меньше.'}</small>
   <label>Плотность<select value={value.density} onChange={e=>update('density',e.target.value)}><option value="compact">Компактная</option><option value="normal">Обычная</option></select></label>
   <label>Интервалы<select value={value.gap} onChange={e=>update('gap',e.target.value)}><option value="small">Маленькие</option><option value="normal">Обычные</option></select></label>
   <label>Название<select value={value.title} onChange={e=>update('title',e.target.value)}><option value="1">Одна строка</option><option value="2">Две строки</option></select></label>
   <fieldset><legend>Показывать на карточках</legend>{[['address','Адрес'],['protocol','Протокол'],['credentials','Количество доступов']].map(([key,label])=><label key={key}>{label}<input type="checkbox" checked={value[key]} onChange={e=>update(key,e.target.checked)}/></label>)}</fieldset>
   <div className="view-settings-bottom"><small>Сохраняется в этом браузере</small><button type="button" className="subtle-button" onClick={()=>onChange({...defaults})}>Сбросить</button></div>
  </section>}
 </div>;
}
