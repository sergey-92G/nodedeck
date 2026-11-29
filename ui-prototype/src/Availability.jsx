import React from 'react';

const labels={online:'Доступен',warning:'Есть проблемы',offline:'Недоступен',unknown:'Нет данных'};
export function serviceAvailability(service){
 const value=service.availability||{};
 if(value.expires_at&&Date.parse(value.expires_at)<Date.now())return {...value,status:'unknown',reason:'Результат устарел'};
 return {...value,status:value.status||'unknown'};
}
export function groupAvailability(cards){
 const values=cards.map(serviceAvailability),counts={online:0,warning:0,offline:0,unknown:0};
 values.forEach(v=>counts[v.status]++);
 const status=!values.length||counts.unknown===values.length?'unknown':counts.online===values.length?'online':counts.offline===values.length?'offline':'warning';
 return {status,checking:values.some(v=>v.checking),reason:`Доступны: ${counts.online} · С проблемами: ${counts.warning} · Недоступны: ${counts.offline} · Нет данных: ${counts.unknown}`};
}
export function AvailabilityLed({value,label}){
 const state=value.status||'unknown';
 return <details className="availability"><summary aria-label={`${label}: ${labels[state]}${value.checking?' · Проверяется':''}`} title={value.reason||labels[state]}><span className={`availability-led ${state} ${value.checking?'checking':''}`}/></summary><div className="availability-popover" role="status"><strong>{labels[state]}</strong><span>{value.reason||'Ещё не проверен'}</span>{value.checked_at&&<small>Проверено: {new Date(value.checked_at).toLocaleString('ru-RU')}</small>}{value.checking&&<small>Проверяется…</small>}</div></details>;
}
