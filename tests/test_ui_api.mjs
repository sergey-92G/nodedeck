import assert from 'node:assert/strict';
import {test} from 'node:test';
import {api} from '../ui-prototype/src/api.js';

test('API errors retain Russian details and localize field names', async () => {
 const originalFetch=globalThis.fetch;
 const originalWindow=globalThis.window;
 let authEvents=0;
 globalThis.window={dispatchEvent:()=>authEvents++};
 try{
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:'Неверное имя пользователя или пароль'}),{status:401});
  await assert.rejects(api('/auth/login','POST',{}),{message:'Неверное имя пользователя или пароль',status:401});
  assert.equal(authEvents,0);
  await assert.rejects(api('/services'),{message:'Войдите в NodeDeck',status:401});
  assert.equal(authEvents,1);
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:[{loc:['body','password_confirm'],msg:'Обязательное поле',type:'missing'}]}),{status:422});
  await assert.rejects(api('/auth/setup','POST',{}),{message:'Подтверждение пароля: Обязательное поле',status:422});
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:'Not Found'}),{status:404});
  await assert.rejects(api('/services/123'),{message:'Запрошенные данные не найдены',status:404});
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:'Too Many Requests'}),{status:429});
  await assert.rejects(api('/settings'),{message:'Слишком много запросов. Повторите попытку позже.',status:429});
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:[{loc:['body','constructor'],msg:'Обязательное поле'}]}),{status:422});
  await assert.rejects(api('/auth/setup','POST',{}),{message:'Поле формы: Обязательное поле',status:422});
  globalThis.fetch=async()=>new Response('<html>Proxy error</html>',{status:503});
  await assert.rejects(api('/settings'),{message:'Сервер временно недоступен',status:503});
  globalThis.fetch=async()=>new Response('<html>Proxy error</html>');
  await assert.rejects(api('/settings'),{message:'NodeDeck вернул некорректный ответ.'});
  globalThis.fetch=async()=>{throw new TypeError('Failed to fetch')};
  await assert.rejects(api('/settings'),{message:'Не удалось связаться с NodeDeck. Проверьте подключение и повторите попытку.'});
 }finally{
  globalThis.fetch=originalFetch;
  globalThis.window=originalWindow;
 }
});

test('API distinguishes timeout and cancellation before headers and while reading an error', async () => {
 const originalFetch=globalThis.fetch;
 const originalSetTimeout=globalThis.setTimeout;
 let timeout;
 globalThis.setTimeout=(callback,delay,...args)=>{
  if(delay!==20000)return originalSetTimeout(callback,delay,...args);
  timeout=callback;
 };
 const untilAbort=signal=>new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(signal.reason),{once:true}));
 try{
  for(const headers of [false,true]){
   globalThis.fetch=async(_,options)=>headers
    ?{ok:false,status:503,json:()=>untilAbort(options.signal)}
    :untilAbort(options.signal);
   const controller=new AbortController();
   const timed=api('/settings','GET',undefined,{signal:controller.signal});
   await Promise.resolve();
   timeout();
   controller.abort();
   await assert.rejects(timed,{message:'NodeDeck не ответил вовремя.'});
   const caller=new AbortController();
   const cancelled=api('/settings','GET',undefined,{signal:caller.signal});
   await Promise.resolve();
   caller.abort();
   await assert.rejects(cancelled,{message:'Запрос отменён.'});
  }
 }finally{
  globalThis.fetch=originalFetch;
  globalThis.setTimeout=originalSetTimeout;
 }
});
