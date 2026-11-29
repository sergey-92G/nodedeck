import React from 'react';
const activityLabels=new Map([
 ['discovery','Обнаружение устройств'],
 ['ports','Поиск открытых портов'],
 ['identify','Распознавание сервисов'],
]);
export function compactPorts(values){
 const ports=[...new Set(values)].sort((a,b)=>a-b), ranges=[];
 for(let i=0;i<ports.length;i++){const start=ports[i];let end=start;while(ports[i+1]===end+1)end=ports[++i];ranges.push(start===end?String(start):`${start}–${end}`)}
 return ranges.join(', ');
}
export function ScanMetrics({job,view}){
 if(!job)return null;
 const active=['pending','running'].includes(job.status), activity=active?(job.activity||[]):[];
 return <div className="scan-metrics-panel"><dl className="scan-metrics"><div><dt>Найдено</dt><dd>{job.found_count||0}</dd></div><div><dt>Прошло</dt><dd>{view.elapsed}</dd></div></dl>{activity.length>0&&<div className="scan-activity" aria-label="Текущая проверка"><span className="scan-activity-label">Активные блоки</span>{activity.map((item,index)=><div className="scan-activity-row" key={index}><span>{item.hosts.join(', ')}</span><span>{activityLabels.get(item.kind)||'Проверка сети'}{item.ports.length>0&&` · TCP ${compactPorts(item.ports)}`}</span></div>)}</div>}</div>
}
