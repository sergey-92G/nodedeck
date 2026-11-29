import {AppInput} from './FormFields';
import React,{useEffect,useMemo,useRef,useState} from 'react';
import {Activity,Download,Plus,RefreshCw,Save,Search,X} from 'lucide-react';
import {api} from './api';
import {Modal} from './Transfer';
import './insights.css';

const states={online:'Доступен',offline:'Недоступен',warning:'Предупреждение',unknown:'Нет данных'};
const fields={host:'IP / адрес',port:'Порт',protocol:'Протокол',status:'Состояние',group:'Группа',uptime:'Доступность, %',coverage:'Наблюдение, %',outages:'Сбои',downtime:'Простой, мин',longest_outage:'Длиннейший сбой, мин',credentials:'Количество доступов',kind:'Тип доступа',link:'Связь',required:'Доступы нужны'};
const numericFields=['port','uptime','coverage','outages','downtime','longest_outage','credentials'];
const textFields=['host','protocol'];
const invalidRule=r=>r.op!=='empty'&&(!r.value.trim()||(numericFields.includes(r.field)&&!Number.isFinite(Number(r.value.trim().replace(',','.')))));
const defaults={period:'7',start:'',end:'',query:'',logic:'all',rules:[],sort:'name',direction:'asc',view:'table'};
const duration=n=>n<60?`${Math.round(n)} с`:n<3600?`${Math.round(n/60)} мин`:`${(n/3600).toFixed(1)} ч`;
const pct=n=>n==null?'—':`${n.toLocaleString('ru-RU',{maximumFractionDigits:2})}%`;
function groupIds(group,groups){return [group.id,...groups.filter(g=>g.parent_id===group.id).flatMap(g=>groupIds(g,groups))]}
function value(row,field,groups){
 if(field==='group')return groups.filter(g=>groupIds(g,groups).some(id=>groups.find(s=>s.id===id)?.service_ids?.includes(row.id))).map(g=>String(g.id));
 if(field==='credentials')return row.credentials.length;
 if(field==='kind')return row.credentials.map(k=>k.kind);
 if(field==='link')return row.credentials.flatMap(k=>[...(k.manual?['manual']:[]),...(k.automatic?['automatic']:[])]);
 if(field==='required')return String(row.credentials_required);
 if(['downtime','longest_outage'].includes(field))return row[field]/60;
 return row[field];
}
function matches(row,rule,groups){
 const current=value(row,rule.field,groups),expected=rule.value;
 if(current==null)return rule.op==='empty';
 if(rule.op==='empty')return Array.isArray(current)?!current.length:current==='';
 if(['port','uptime','coverage','outages','downtime','longest_outage','credentials'].includes(rule.field)&&rule.op!=='contains'){
  const target=Number(expected.trim().replace(',','.'));
  if(!expected.trim()||!Number.isFinite(target))return false;
  const actual=Number(current);
  return rule.op==='gte'?actual>=target:rule.op==='lte'?actual<=target:rule.op==='ne'?actual!==target:actual===target;
 }
 const values=(Array.isArray(current)?current:[current]).map(v=>String(v).toLowerCase());
 const found=values.some(v=>rule.op==='contains'&&rule.field!=='group'?v.includes(String(expected).toLowerCase()):v===String(expected).toLowerCase());
 return rule.op==='ne'?!found:found;
}
function Distribution({row,total}){
 const durations={online:Math.max(0,total-row.downtime-row.unknown),offline:row.downtime,unknown:row.unknown};
 return <div className="uptime-timeline" aria-label="Распределение времени по состояниям">{Object.entries(durations).filter(([,seconds])=>seconds>0).map(([state,seconds])=><span key={state} className={state} style={{flexGrow:seconds/total}} title={states[state]+' · '+duration(seconds)}/>)}</div>
}
function Timeline({items}){
 const total=items.reduce((n,i)=>n+(+new Date(i.end)-+new Date(i.start)),0);
 return <div className="uptime-timeline" aria-label="История доступности">{items.map((i,n)=><span key={n} className={i.state} style={{flexGrow:(new Date(i.end)-new Date(i.start))/Math.max(total,1)}} title={`${states[i.state]} · ${new Date(i.start).toLocaleString()} — ${new Date(i.end).toLocaleString()}`}/>)}</div>
}
export function AnalyticsPage({apps,groups,renderApp,onCredentials,notify}){
 const [filters,setFilters]=useState(defaults),[snapshot,setData]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[views,setViews]=useState([]),[viewName,setViewName]=useState(''),[detailId,setDetail]=useState(null);
 const request=useRef(0),viewsRequest=useRef(0);
 const dataKey=JSON.stringify([filters.period,filters.start,filters.end,detailId]);
 const data=snapshot?.requestKey===dataKey?snapshot:null;
 const invalidFilters=filters.rules.some(invalidRule);
 const appById=useMemo(()=>new Map(apps.map(app=>[app.id,app])),[apps]);
 const detail=data?.rows.find(row=>row.id===detailId);
 const incomplete=filters.period==='custom'&&(!filters.start||!filters.end);
 const [appliedView,setAppliedView]=useState('');
 const applyView=v=>{setFilters({...defaults,...v.filters,rules:(v.filters.rules||[]).map(r=>r.op==='contains'&&!textFields.includes(r.field)?{...r,op:'eq'}:r)});setAppliedView(v.id)};
 const change=(key,val)=>{setAppliedView('');setFilters(f=>({...f,[key]:val}));};
 async function load(){
  if(incomplete)return;
  const serial=++request.current;setBusy(true);setError('');
  try{
   const end=filters.period==='custom'?new Date(filters.end):new Date();
   const start=filters.period==='custom'?new Date(filters.start):new Date(end-Number(filters.period)*86400000);
   if(!Number.isFinite(+start)||!Number.isFinite(+end)||start>=end)throw Error('Укажите начало и конец периода');
   const result=await api(`/analytics?summary=true${detailId==null?'':`&detail_id=${detailId}`}&start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`);
   if(serial===request.current)setData({...result,requestKey:dataKey,receivedAt:new Date().toISOString()});
  }catch(e){if(serial===request.current){setError(e.message)}}finally{if(serial===request.current)setBusy(false)}
 }
 useEffect(()=>{let active=true,timer;setData(null);setError('');setBusy(false);async function poll(){await load();if(active)timer=setTimeout(poll,60000)}poll();return()=>{active=false;clearTimeout(timer);request.current++}},[filters.period,filters.start,filters.end,detailId]);
 async function loadViews(){const serial=++viewsRequest.current;try{const result=await api('/analytics/views');if(serial===viewsRequest.current)setViews(result)}catch(e){if(serial===viewsRequest.current)notify(e.message)}}
 useEffect(()=>{loadViews()},[]);
 const rows=useMemo(()=>{
  const query=filters.query.trim().toLowerCase();
  return (data?.rows||[]).filter(r=>(!query||`${r.name} ${r.host}:${r.port}`.toLowerCase().includes(query))&&(!filters.rules.length||(filters.logic==='all'?filters.rules.every(rule=>matches(r,rule,groups)):filters.rules.some(rule=>matches(r,rule,groups))))).sort((a,b)=>{
   const left=value(a,filters.sort,groups),right=value(b,filters.sort,groups);
   if(left==null||right==null)return left==null?(right==null?0:1):-1;
   return (typeof left==='number'?left-right:String(left).localeCompare(String(right),'ru',{numeric:true}))*(filters.direction==='asc'?1:-1);
  });
 },[data,filters,groups]);
 const linked=rows.filter(r=>r.credentials.length).length,missing=rows.filter(r=>r.credentials_required&&!r.credentials.length).length;
 const totalSeconds=data?(new Date(data.end)-new Date(data.start))/1000:0;
 const observed=rows.reduce((n,r)=>n+totalSeconds-r.unknown,0),down=rows.reduce((n,r)=>n+r.downtime,0);
 async function requireCredentials(row){try{await api(`/analytics/requirements/${row.id}`,'PUT',{required:!row.credentials_required});await load();return true}catch(e){notify(e.message);return false}}
 function exportCsv(){
  const cell=v=>`"${String(v??'').replaceAll('"','""').replace(/^[=+@-]/,"'$&")}"`;
  const records=[['Название','Адрес','Доступность %','Наблюдение %','Простой с','Сбои','Доступы'],...rows.map(r=>[r.name,`${r.host}:${r.port}`,r.uptime,r.coverage,r.downtime,r.outages,r.credentials.length])];
  const url=URL.createObjectURL(new Blob(['\ufeff'+records.map(r=>r.map(cell).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='netdash-analytics.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 return <section className="resource-page insights-page">
  <div className="section-heading"><h1>Аналитика</h1><div className="resource-actions"><button className="secondary-button" disabled={busy||incomplete} onClick={load}><RefreshCw size={15}/>Обновить</button><button className="secondary-button" disabled={!rows.length||busy||!!error||invalidFilters} onClick={exportCsv}><Download size={15}/>CSV</button></div></div>
  <div className="insights-toolbar"><label className="config-field">Период<select value={filters.period} onChange={e=>change('period',e.target.value)}><option value="1">24 часа</option><option value="7">7 дней</option><option value="30">30 дней</option><option value="90">90 дней</option><option value="365">Год</option><option value="custom">Свой период</option></select></label>{filters.period==='custom'&&<><label className="config-field">С<AppInput type="datetime-local" value={filters.start} onChange={e=>change('start',e.target.value)}/></label><label className="config-field">По<AppInput type="datetime-local" value={filters.end} onChange={e=>change('end',e.target.value)}/></label></>}<label className="config-field">Представление<select value={views.some(v=>v.id===appliedView)?appliedView:''} onChange={e=>{const v=views.find(v=>v.id===Number(e.target.value));if(v)applyView(v);else setAppliedView('')}}><option value="">Выбрать сохранённое</option>{views.map(v=><option key={v.id} value={v.id}>{v.name}</option>)}</select></label></div>
  <div className="insights-metrics">{[['Доступны сейчас',`${rows.filter(r=>r.status==='online').length} / ${rows.length}`],['Доступность',pct(observed?(observed-down)/observed*100:null)],['С доступами',`${linked} / ${rows.length}`],['Без доступов',rows.length-linked],['Нужны доступы',missing],['Сбои',rows.reduce((n,r)=>n+r.outages,0)]].map(([label,n])=><div className="insight-metric" key={label}><small>{label}</small><strong>{data?n:'—'}</strong></div>)}</div>
  <p className="insights-note">{data&&<>Получено: {new Date(data.receivedAt).toLocaleString()} · </>}История отдельных проверок; текущее состояние учитывает порог сбоев. Пропуски наблюдения не считаются простоем. Наличие доступа не подтверждает успешный вход.</p>
  <details className="insights-filter"><summary>Фильтры · {filters.rules.length}</summary><div className="insights-toolbar"><select aria-label="Объединение условий" value={filters.logic} onChange={e=>change('logic',e.target.value)}><option value="all">Все условия</option><option value="any">Любое условие</option></select><button className="secondary-button" disabled={filters.rules.length>=50} onClick={()=>change('rules',[...filters.rules,{field:'credentials',op:'eq',value:'0'}])}><Plus size={15}/>Условие</button><button className="text-button" onClick={()=>{setFilters(defaults);setAppliedView('')}}>Сбросить</button></div>
  {filters.rules.map((rule,index)=>{const update=(key,val)=>change('rules',filters.rules.map((r,i)=>i===index?{...r,[key]:val}:r));const options=rule.field==='group'?groups.map(g=>[g.id,g.name]):rule.field==='status'?Object.entries(states):rule.field==='kind'?[['password','Пароль'],['token','Токен'],['api_key','API-ключ'],['ssh','SSH']]:rule.field==='link'?[['manual','Ручная'],['automatic','По адресу']]:rule.field==='required'?[['true','Да'],['false','Нет']]:null;return <div className="insights-rule" key={index}><select aria-label="Поле" value={rule.field} onChange={e=>{change('rules',filters.rules.map((r,i)=>i===index?{field:e.target.value,op:'eq',value:''}:r))}}>{Object.entries(fields).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select><select aria-label="Оператор" value={rule.op} onChange={e=>update('op',e.target.value)}><option value="eq">Равно</option><option value="ne">Не равно</option>{textFields.includes(rule.field)&&<option value="contains">Содержит</option>}{['port','uptime','coverage','outages','downtime','longest_outage','credentials'].includes(rule.field)&&<><option value="gte">Не меньше</option><option value="lte">Не больше</option></>}<option value="empty">Нет значения</option></select>{rule.op!=='empty'&&(options?<select aria-label="Значение" value={rule.value} onChange={e=>update('value',e.target.value)}><option value="">Выберите</option>{options.map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>:<AppInput aria-label="Значение" maxLength={512} value={rule.value} onChange={e=>update('value',e.target.value)}/>)}{['port','uptime','coverage','outages','downtime','longest_outage','credentials'].includes(rule.field)&&!['empty','contains'].includes(rule.op)&&(!rule.value.trim()||!Number.isFinite(Number(rule.value.trim().replace(',','.'))))&&<small role="alert">Введите число</small>}<button className="icon-button" title="Удалить условие" onClick={()=>change('rules',filters.rules.filter((_,i)=>i!==index))}><X size={15}/></button></div>})}
  <div className="insights-toolbar"><AppInput aria-label="Название представления" placeholder="Название представления" value={viewName} maxLength={80} onChange={e=>setViewName(e.target.value)}/><button className="secondary-button" disabled={!viewName.trim()||invalidFilters||incomplete} onClick={async()=>{try{await api('/analytics/views','POST',{name:viewName.trim(),filters});setViewName('');await loadViews()}catch(e){notify(e.message)}}}><Save size={15}/>Сохранить</button>{views.map(v=><span key={v.id}><button className="text-button" onClick={()=>applyView(v)}>{v.name}</button><button className="icon-button" aria-label={`Удалить ${v.name}`} title={`Удалить ${v.name}`} onClick={async()=>{try{await api(`/analytics/views/${v.id}`,'DELETE');await loadViews()}catch(e){notify(e.message)}}}><X size={12}/></button></span>)}</div></details>
  <div className="insights-toolbar"><label className="insights-search"><Search size={16}/><AppInput maxLength={512} placeholder="Название или IP:порт" value={filters.query} onChange={e=>change('query',e.target.value)}/></label><select aria-label="Сортировка" value={filters.sort} onChange={e=>change('sort',e.target.value)}>{Object.entries({name:'Название',...fields}).filter(([k])=>!['kind','link','group','required'].includes(k)).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select><button className="secondary-button" onClick={()=>change('direction',filters.direction==='asc'?'desc':'asc')}>{filters.direction==='asc'?'↑':'↓'}</button><select aria-label="Вид" value={filters.view} onChange={e=>change('view',e.target.value)}><option value="table">Таблица</option><option value="cards">Карточки</option></select><span className="muted">{rows.length} карточек</span></div>
  {error&&<div role="alert">{error}{data?' · Показаны последние полученные данные.':''}</div>}{!data?<div className="empty">{incomplete?'Выберите начало и конец периода':error?'Данные недоступны':'Загрузка…'}</div>:!rows.length?<div className="empty"><Activity/><h3>Нет подходящих карточек</h3></div>:filters.view==='cards'?<div className="app-grid">{rows.map(r=><div key={r.id}>{appById.get(r.id)&&renderApp(appById.get(r.id),0)}<button className="insight-card-summary" onClick={()=>setDetail(r.id)}><Distribution row={r} total={(new Date(data.end)-new Date(data.start))/1000}/><span>{pct(r.uptime)} · Сбоев: {r.outages} · Доступов: {r.credentials.length}</span></button></div>)}</div>:<div className="insights-table-wrap"><table className="insights-table"><thead><tr>{['Приложение','Состояние','Доступность','Наблюдение','Простой','Сбои','Доступы'].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{rows.map(r=><tr key={r.id}><td><button className="text-button" onClick={()=>setDetail(r.id)}>{r.name}</button><small>{r.host}:{r.port} · {r.protocol.toUpperCase()}</small></td><td><span className={`insight-state ${r.status}`}>{states[r.status]}</span></td><td>{pct(r.uptime)}<Distribution row={r} total={(new Date(data.end)-new Date(data.start))/1000}/></td><td>{pct(r.coverage)}</td><td>{duration(r.downtime)}</td><td>{r.outages}</td><td><button className="text-button" disabled={!appById.has(r.id)} onClick={()=>onCredentials(appById.get(r.id))}>{r.credentials.length|| (r.credentials_required?'Нет':'Не нужны')}</button></td></tr>)}</tbody></table></div>}
  {detail&&<Modal onClose={()=>setDetail(null)}><div className="section-heading"><h2>{detail.name}</h2><button className="icon-button" title="Закрыть" onClick={()=>setDetail(null)}><X/></button></div><div className="insights-metrics"><div className="insight-metric"><small>Доступность</small><strong>{pct(detail.uptime)}</strong></div><div className="insight-metric"><small>Длиннейший сбой</small><strong>{duration(detail.longest_outage)}</strong></div><div className="insight-metric"><small>Нет наблюдений</small><strong>{duration(detail.unknown)}</strong></div></div><Timeline items={detail.timeline}/><div className="insights-toolbar"><button className="secondary-button" disabled={!appById.has(detail.id)} onClick={()=>{setDetail(null);onCredentials(appById.get(detail.id))}}>Доступы · {detail.credentials.length}</button><button className="secondary-button" onClick={async()=>{if(await requireCredentials(detail))setDetail(null)}}>{detail.credentials_required?'Отметить: доступы не нужны':'Доступы нужны'}</button></div><div className="insights-history">{detail.timeline.map((t,i)=><div key={i}><span className={`insight-state ${t.state}`}>{states[t.state]}</span><span>{new Date(t.start).toLocaleString()} — {new Date(t.end).toLocaleString()}</span><strong>{duration((new Date(t.end)-new Date(t.start))/1000)}</strong></div>)}</div></Modal>}
 </section>
}
