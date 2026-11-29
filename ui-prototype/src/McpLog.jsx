import {AppInput} from './FormFields';
import React,{useEffect,useRef,useState} from 'react';
import {RefreshCw,ChevronDown,ScrollText} from 'lucide-react';
import {api} from './api';

const operations={'http.request':'HTTP-запрос','settings.update':'Изменение настроек','client.create':'Создание токена','client.revoke':'Отзыв токена',list_cards:'Просмотр карточек',get_card:'Чтение карточки',list_credentials:'Просмотр записей',get_credential:'Чтение записи',reveal_credential:'Получение секрета',save_card:'Сохранение карточки',save_credential:'Сохранение доступа',list_groups:'Просмотр групп',save_group:'Сохранение группы',set_group:'Перенос карточки (старый журнал)',delete_group:'Удаление группы'};
operations.move_card='Перенос карточки';
operations.delete_card='Удаление карточки';
operations.move_group='Перенос группы';
operations.delete_credential='Удаление записи хранилища';
operations['client.credentials.update']='Изменение доступа к хранилищу для ключа';
operations['client.cards.update']='Изменение доступа к карточкам для ключа';
operations['cards.visibility.update']='Изменение доступа ко всем карточкам';
operations['admin.request']='Запрос управления MCP';
operations['client.permissions.update']='Изменение прав токена';
operations['server.start']='Запуск транспорта MCP';
operations['server.stop']='Остановка транспорта MCP';
operations['audit.write']='Сохранение журнала';
operations['check_ip']='Проверка IP';
operations['find_available_ips']='Поиск кандидатов IP';
operations['network.settings.update']='Настройки анализа IP';
const outcomes={ok:'Выполнено',denied:'Отклонено',error:'Ошибка'};
const errors={invalid_token:'Токен отсутствует, отозван или истёк',origin_rejected:'Адрес запроса не разрешён',mcp_disabled:'MCP выключен',permission_denied:'Недостаточно прав',invalid_input:'Некорректные аргументы',not_found_or_not_allowed:'Запись отсутствует или недоступна',operation_failed:'Не удалось выполнить операцию',transport_failed:'Ошибка транспорта',client_disconnected:'Клиент отключился',conflict:'Конфликт данных',endpoint_conflict:'Карточка с таким адресом и портом уже существует',invalid_endpoint:'Некорректный адрес',group_not_empty:'Группа не пуста',rpc_error:'Ошибка протокола MCP'};
errors.network_analysis_disabled='Анализ IP выключен';
errors.network_not_allowed='Сеть не разрешена для анализа';
errors.network_analysis_busy='Другой анализ IP ещё выполняется';
errors.offset_out_of_range='Страница выходит за границы сети';
const empty={client_id:'',outcome:'',operation:'',request_id:'',since:'',until:''};
errors.name_and_url_required='Укажите название и адрес карточки';
errors.invalid_name='Некорректное название';
errors.invalid_links='Некорректные связи с карточками';
errors.name_required='Укажите название';
errors.parent_not_found='Родительская группа не найдена';
errors.group_cycle='Группу нельзя переместить внутрь себя или своей подгруппы';
errors.unknown_operation='Неизвестная операция';
errors.rate_limited='Превышена частота запросов';
errors.audit_unavailable='Журнал в базе временно недоступен';

export function McpLog({clients,scopeLabels}){
 const [draft,setDraft]=useState(empty),[filters,setFilters]=useState(empty),[items,setItems]=useState([]),[next,setNext]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[refresh,setRefresh]=useState(0),[updated,setUpdated]=useState(null);
 const [open,setOpen]=useState(false);
 const generation=useRef(0);
 const pending=useRef(new Set());
 async function load(before,version){
  const key=`${version}:${before||''}`;
  if(pending.current.has(key))return;
  pending.current.add(key);
  setBusy(true);setError('');
  try{
   const query=new URLSearchParams({limit:'50'});
   Object.entries(filters).forEach(([key,value])=>{if(value)query.set(key,key==='until'?new Date(new Date(value).getTime()+59999).toISOString():key==='since'?new Date(value).toISOString():value)});
   if(before)query.set('before',before);
   const result=await api(`/mcp/logs?${query}`);
   if(version!==generation.current)return;
   setItems(old=>before?[...old,...result.items]:result.items);setNext(result.next_before);setUpdated(new Date());
  }catch(e){if(version===generation.current)setError(e.message)}
  finally{pending.current.delete(key);if(version===generation.current)setBusy(false)}
 }
 useEffect(()=>{if(!open)return;const version=++generation.current;setItems([]);setNext(null);setUpdated(null);load(null,version);return()=>{generation.current++}},[filters,refresh,open]);
 const field=(key,value)=>setDraft(old=>({...old,[key]:value}));
 return <section className="mcp-log" aria-label="Журнал MCP">
  <details className="mcp-collapsible" open={open} onToggle={e=>setOpen(e.currentTarget.open)}><summary><h3><ScrollText size={18}/> Журнал MCP</h3></summary>
  <div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>setRefresh(v=>v+1)}><RefreshCw size={16}/>Обновить</button></div>
  <p>Запросы, операции и изменения настроек. Аргументы, содержимое записей и значения секретов не сохраняются.</p>
  <div className="mcp-log-filters">
   <label className="config-field">Клиент<select value={draft.client_id} onChange={e=>field('client_id',e.target.value)}><option value="">Все клиенты</option>{clients.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
   <label className="config-field">Результат<select value={draft.outcome} onChange={e=>field('outcome',e.target.value)}><option value="">Все результаты</option>{Object.entries(outcomes).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
   <label className="config-field">Операция<select value={draft.operation} onChange={e=>field('operation',e.target.value)}><option value="">Все операции</option>{Object.entries(operations).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
   <label className="config-field">ID запроса<AppInput value={draft.request_id} maxLength={36} placeholder="Связать запрос и операцию" onChange={e=>field('request_id',e.target.value)}/></label>
   <label className="config-field">С<AppInput type="datetime-local" value={draft.since} onChange={e=>field('since',e.target.value)}/></label>
   <label className="config-field">По (включая выбранную минуту)<AppInput type="datetime-local" value={draft.until} onChange={e=>field('until',e.target.value)}/></label>
  </div>
  <div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>{setDraft(empty);setFilters({...empty})}}>Сбросить</button><button type="button" className="primary-button" disabled={busy} onClick={()=>setFilters({...draft,request_id:draft.request_id.trim()})}>Применить фильтры</button></div>
  {error&&<p className="error-banner" role="alert">{error}</p>}
  <p className="mcp-log-status" role="status">{busy?'Загрузка журнала…':`Показано событий: ${items.length}${updated?` · Обновлено ${updated.toLocaleTimeString()}`:''}`}</p>
  <div className="mcp-list">{!busy&&!error&&!items.length&&<div className="config-field mcp-empty"><ScrollText size={24}/><p>Событий по выбранным условиям нет.</p></div>}
   {items.map(item=>{const d=item.details||{};return <details className="config-field mcp-log-event" key={item.id}>
    <summary><span><strong title={item.operation}>{Object.hasOwn(operations,item.operation)?operations[item.operation]:'Неизвестная операция'}</strong><small>{new Date(item.created_at).toLocaleString()} · {item.client_id?(clients.find(c=>c.id===item.client_id)?.name||`Клиент #${item.client_id}`):d.category==='transport'?'Неавторизованный запрос':'Управление MCP'}</small></span><span className={`subtle-pill mcp-outcome-${item.outcome}`} title={item.outcome}>{Object.hasOwn(outcomes,item.outcome)?outcomes[item.outcome]:'Неизвестный результат'}</span></summary>
    <dl className="mcp-log-details"><dt>Событие</dt><dd>#{item.id}</dd>{d.actor_id&&<><dt>ID пользователя</dt><dd>{d.actor_id}</dd></>}{d.route&&<><dt>Маршрут</dt><dd>{d.route}</dd></>}{d.request_id&&<><dt>ID запроса</dt><dd><button type="button" className="secondary-button" onClick={()=>{const f={...empty,request_id:d.request_id};setDraft(f);setFilters(f)}}>{d.request_id}</button></dd></>}{d.duration_ms!=null&&<><dt>Длительность</dt><dd>{d.duration_ms} мс</dd></>}{d.http_status&&<><dt>HTTP</dt><dd>{d.http_method} · {d.http_status}</dd></>}{d.rpc_method&&<><dt>Метод MCP</dt><dd>{d.rpc_method}</dd></>}{d.required_scope&&<><dt>Право</dt><dd title={d.required_scope}>{Object.hasOwn(scopeLabels,d.required_scope)?scopeLabels[d.required_scope]:'Неизвестное право'}</dd></>}{d.target_id&&<><dt>ID записи</dt><dd>{d.target_id}</dd></>}{d.error_code&&<><dt>Причина</dt><dd title={d.error_code}>{Object.hasOwn(errors,d.error_code)?errors[d.error_code]:'Неизвестная причина'}</dd></>}</dl>
   </details>})}
  </div>
  {next&&<div className="mcp-actions"><button type="button" className="secondary-button" disabled={busy} onClick={()=>load(next,generation.current)}><ChevronDown size={16}/>Загрузить ещё</button></div>}
 </details></section>
}
