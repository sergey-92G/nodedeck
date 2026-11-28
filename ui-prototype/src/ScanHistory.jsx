import {RotateCcw} from 'lucide-react';
import React,{useEffect,useState} from 'react';
import {api} from './api';
import {DataTable} from './DataTable';

const statuses={completed:'Завершено',running:'Выполняется',pending:'В очереди',cancelled:'Остановлено',failed:'Ошибка'};
const columns=[
 {accessorKey:'cidr',header:'Подсеть'},
 {accessorKey:'created_at',header:'Начало',cell:info=>new Date(info.getValue()).toLocaleString('ru-RU')},
 {accessorKey:'status',header:'Состояние',cell:info=>statuses[info.getValue()]||info.getValue()},
 {accessorKey:'found_count',header:'Найдено'},
];
function ScanFindings({job}){
 const [rows,setRows]=useState(null),[error,setError]=useState(''),[retry,setRetry]=useState(0);
 useEffect(()=>{let active=true;setError('');api(`/scans/${job.id}/findings`).then(value=>{if(active)setRows(value)}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[job.id,job.found_count,job.status,retry]);
 if(error)return <div role="alert">{error} <button className="secondary-button" onClick={()=>setRetry(n=>n+1)}>Повторить</button></div>;
 if(rows===null)return <p role="status">Загрузка результатов…</p>;
 if(!rows.length)return <p className="table-empty">{job.found_count?'Подробные результаты этого задания не сохранены.':'Найденных сервисов пока нет.'}</p>;
 const hosts=Map.groupBy?Map.groupBy(rows,row=>row.host):rows.reduce((map,row)=>map.set(row.host,[...(map.get(row.host)||[]),row]),new Map());
 return <div aria-label="Найденные сервисы по IP">{[...hosts].map(([host,items])=><div className="scan-host-row" key={host}><strong>{host}</strong><ul>{items.map(item=><li key={item.port}><code>{item.port||'HOST'} · {item.protocol.toUpperCase()}</code><span>{item.name}</span></li>)}</ul></div>)}</div>;
}
export function ScanHistory({jobs,onRepeat,disabled}){return <div className="scan-history"><h3>Последние задания</h3><DataTable data={jobs} columns={[...columns,{id:'repeat',header:'',cell:({row})=><button className="icon-button" disabled={disabled||!row.original.can_repeat} title={row.original.can_repeat?'Повторить сканирование':'Параметры запуска не сохранены'} aria-label="Повторить сканирование" onClick={()=>onRepeat(row.original.id)}><RotateCcw size={16}/></button>}]} label="Последние задания" empty="Заданий ещё нет" renderDetails={job=><ScanFindings job={job}/>}/></div>}
