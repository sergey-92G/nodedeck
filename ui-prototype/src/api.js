import {fieldLabels} from './labels.js';

const defaultHttpDetails = {
 'Bad Request': 'Некорректный запрос',
 'Unauthorized': 'Требуется вход в NodeDeck',
 'Forbidden': 'Доступ запрещён',
 'Not Found': 'Запрошенные данные не найдены',
 'Method Not Allowed': 'Операция недоступна',
 'Conflict': 'Запрос конфликтует с текущим состоянием',
 'Request Entity Too Large': 'Запрос слишком большой',
 'Content Too Large': 'Запрос слишком большой',
 'Unsupported Media Type': 'Формат запроса не поддерживается',
 'Unprocessable Entity': 'Не удалось обработать данные запроса',
 'Too Many Requests': 'Слишком много запросов. Повторите попытку позже.',
 'Bad Gateway': 'Сервер получил некорректный ответ от вышестоящего сервиса',
 'Gateway Timeout': 'Вышестоящий сервис не ответил вовремя',
 'Internal Server Error': 'Внутренняя ошибка сервера',
 'Service Unavailable': 'Сервер временно недоступен',
};

const httpStatusDetails = {
 400:'Bad Request', 401:'Unauthorized', 403:'Forbidden', 404:'Not Found',
 405:'Method Not Allowed', 409:'Conflict', 413:'Content Too Large',
 415:'Unsupported Media Type', 422:'Unprocessable Entity', 429:'Too Many Requests',
 500:'Internal Server Error', 502:'Bad Gateway', 503:'Service Unavailable', 504:'Gateway Timeout',
};

function validationDetail(error){
 const path=Array.isArray(error?.loc)?error.loc.filter(part=>!['body','query','path'].includes(part)):[];
 const label=path.map(part=>typeof part==='number'?`№ ${part+1}`:Object.hasOwn(fieldLabels,part)?fieldLabels[part]:'Поле формы').join(' → ');
 const message=typeof error?.msg==='string'&&error.msg?error.msg:'Некорректное значение';
 return label?`${label}: ${message}`:message;
}

function httpError(status, detail){
 let message=defaultHttpDetails[httpStatusDetails[status]]||`Ошибка ${status}`;
 if(typeof detail==='string'&&detail.trim())message=Object.hasOwn(defaultHttpDetails,detail)?defaultHttpDetails[detail]:detail;
 if(Array.isArray(detail)&&detail.length)message=detail.map(validationDetail).join('; ');
 return Object.assign(new Error(message),{status});
}

export async function api(path, method='GET', body, {signal}={}){
 const controller=new AbortController();
 const cancel=()=>controller.abort(new Error('Запрос отменён.'));
 if(signal?.aborted)cancel();else signal?.addEventListener('abort',cancel,{once:true});
 const timer=setTimeout(()=>controller.abort(new Error('NodeDeck не ответил вовремя.')),20000);
 try{
  controller.signal.throwIfAborted();
  const json=body&&!(body instanceof FormData);
  let response;
  try{
   response=await fetch('/api'+path,{method,credentials:'same-origin',signal:controller.signal,
    headers:json?{'Content-Type':'application/json'}:undefined,body:json?JSON.stringify(body):body||undefined});
  }catch{
   controller.signal.throwIfAborted();
   throw new Error('Не удалось связаться с NodeDeck. Проверьте подключение и повторите попытку.');
  }
  if(response.status===401&&!['/auth/login','/auth/password'].includes(path)){
   window.dispatchEvent(new Event('netdash-auth'));
   throw httpError(401,'Войдите в NodeDeck');
  }
  if(response.status===204)return null;
  let data;
  try{data=await response.json()}
  catch{
   controller.signal.throwIfAborted();
   if(response.ok)throw new Error('NodeDeck вернул некорректный ответ.');
  }
  if(!response.ok)throw httpError(response.status,data?.detail);
  return data;
 }finally{
  clearTimeout(timer);
  signal?.removeEventListener('abort',cancel);
 }
}
