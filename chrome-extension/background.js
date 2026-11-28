import {fillForm} from './fill.js';
import {ExtensionError, errorMessage} from './errors.js';

const httpErrors = {
  401: 'Подключите расширение заново.',
  403: 'Доступ запрещён.',
  404: 'Запрошенные данные не найдены.',
  422: 'Проверьте данные запроса.',
  429: 'Слишком много запросов. Повторите попытку позже.'
};

const ready = Promise.all([
  chrome.storage.local.setAccessLevel({accessLevel: 'TRUSTED_CONTEXTS'}),
  chrome.storage.session.setAccessLevel({accessLevel: 'TRUSTED_CONTEXTS'})
]);
async function connection() { await ready; return (await chrome.storage.local.get('connection')).connection; }
async function request(path, body, config) {
  config ||= await connection();
  if (!config) throw new ExtensionError('Подключите NodeDeck.');
  const url = serverUrl(config.url);
  let response;
  try {
    response = await fetch(`${url.origin}/api/browser/${path}`, {
      method: 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error',
      headers: {'Content-Type': 'application/json', ...(config.token ? {Authorization: `Bearer ${config.token}`} : {})},
      body: JSON.stringify(body), signal: AbortSignal.timeout(15000)
    });
  } catch (error) {
    throw new ExtensionError(error.name === 'TimeoutError' ? 'NodeDeck не ответил вовремя.' : 'Не удалось связаться с NodeDeck. Проверьте подключение.');
  }
  let data;
  try {
    data = await response.json();
  } catch (error) {
    if (response.ok) {
      throw new ExtensionError(error.name === 'TimeoutError' ? 'NodeDeck не ответил вовремя.' : 'NodeDeck вернул некорректный ответ.');
    }
  }
  if (!response.ok) {
    const detail = data?.detail;
    const localized = response.status < 500 && typeof detail === 'string' && /[а-яё]/iu.test(detail);
    const error = new ExtensionError(localized ? detail : httpErrors[response.status] || `Ошибка NodeDeck (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}

function serverUrl(value) {
  let url;
  try { url = new URL(value); } catch {}
  if (url?.protocol !== 'https:' || url.username || url.password) {
    throw new ExtensionError('Укажите HTTPS-адрес NodeDeck.');
  }
  return url;
}
async function current(tabId, expected) {
  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || !/^https?:\/\//.test(tab.url)) throw new ExtensionError('Откройте страницу приложения.');
  if (expected && tab.url !== expected) throw new ExtensionError('Адрес вкладки изменился. Обновите список.');
  return tab;
}
async function fill(tabId, url, match, submit) {
  const credential = await request('reveal', {url, service_id: match.service_id, key_id: match.key_id, action: 'fill'});
  await current(tabId, url);
  const results = await chrome.scripting.executeScript({target: {tabId}, func: fillForm, args: [url, credential, match.policy || {}, submit]}).catch(() => {
    throw new ExtensionError('Не удалось заполнить страницу. Проверьте, что расширению разрешён доступ к сайту.');
  });
  const result = results[0]?.result;
  if (!result || result.error) throw new ExtensionError(result?.error || 'Не удалось заполнить страницу.');
  return result;
}
async function handle(message) {
  if (message.type === 'status') {
    const c = await connection();
    return {url: c?.url || '', autoSites: (await chrome.storage.local.get('autoSites')).autoSites || []};
  }
  if (message.type === 'pair') {
    if (await connection()) throw new ExtensionError('Сначала отключите текущее подключение.');
    const url = serverUrl(message.url);
    if (url.pathname !== '/') throw new ExtensionError('Укажите HTTPS-адрес NodeDeck без пути.');
    const data = await request('pair', {code: message.code.trim()}, {url: url.origin});
    if (typeof data?.token !== 'string' || !data.token.trim()) throw new ExtensionError('NodeDeck вернул некорректный ответ.');
    await chrome.storage.local.set({connection: {url: url.origin, token: data.token}});
    return {url: url.origin};
  }
  if (message.type === 'disconnect') {
    // Отзыв на сервере обязателен: локального удаления токена недостаточно.
    try { await request('disconnect', {}); } catch (error) { if (error.status !== 401) throw error; }
    await chrome.storage.local.remove(['connection', 'autoSites']);
    await chrome.storage.session.clear();
    return {};
  }
  if (message.type === 'catalogue') return request('catalogue', {});
  if (message.type === 'token') {
    const c = await connection();
    if (!c?.token) throw new ExtensionError('Подключите NodeDeck.');
    return {token: c.token};
  }
  const tab = await current(message.tabId, message.url);
  if (message.type === 'automatic') {
    const url = new URL(tab.url), pattern = `${url.protocol}//${url.hostname}/*`;
    if (message.enabled && !await chrome.permissions.contains({origins: [pattern]})) throw new ExtensionError('Разрешите доступ к этому сайту.');
    const sites = new Set((await chrome.storage.local.get('autoSites')).autoSites || []);
    if (message.enabled) sites.add(url.origin); else sites.delete(url.origin);
    await chrome.storage.local.set({autoSites: [...sites]});
    return {};
  }
  const matches = await request('matches', {url: tab.url});
  if (message.type === 'matches') return {matches, url: tab.url};
  const match = matches.find(m => m.key_id === message.keyId && m.service_id === message.serviceId);
  if (!match) throw new ExtensionError('Доступ больше не связан с этой страницей.');
  if (message.type === 'fill') return fill(tab.id, tab.url, match, !!message.submit);
  if (message.type === 'reveal') {
    if (!['username','secret','public_key','private_key','passphrase'].includes(message.action)) throw new ExtensionError('Неизвестное действие.');
    const result = await request('reveal', {url: tab.url, service_id: match.service_id, key_id: match.key_id, action: message.action});
    await current(tab.id, tab.url);
    return result;
  }
  throw new ExtensionError('Неизвестное действие.');
}
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  // Принимаем команды только от собственного интерфейса расширения.
  if (sender.id !== chrome.runtime.id || sender.tab || sender.url !== chrome.runtime.getURL('popup.html')) return;
  handle(message).then(data => respond({data})).catch(error => respond({error: errorMessage(error, 'Не удалось выполнить действие в расширении.')}));
  return true;
});
chrome.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  if (change.status !== 'complete' || !tab.url || !/^https?:\/\//.test(tab.url)) return;
  try {
    if (!await connection()) return;
    const url = new URL(tab.url), pattern = `${url.protocol}//${url.hostname}/*`;
    if (!((await chrome.storage.local.get('autoSites')).autoSites || []).includes(url.origin)) return;
    if (!await chrome.permissions.contains({origins: [pattern]})) return;
    const key = `filled:${tabId}`;
    const previous = (await chrome.storage.session.get(key))[key];
    if (previous && ((previous.url === tab.url && Date.now() - previous.at < 300000) || Date.now() - previous.at < 30000)) return;
    const matches = (await request('matches', {url: tab.url})).filter(m => m.kind === 'password' && ['fill','submit'].includes(m.policy?.mode));
    const preferred = matches.filter(m => m.policy.default_key_id === m.key_id);
    const selected = preferred.length === 1 ? preferred[0] : matches.length === 1 ? matches[0] : null;
    if (!selected) return;
    await chrome.storage.session.set({[key]: {url: tab.url, at: Date.now()}});
    await fill(tabId, tab.url, selected, selected.policy.mode === 'submit');
    await chrome.action.setBadgeText({tabId, text: ''});
  } catch {
    await chrome.action.setBadgeText({tabId, text: '!'}).catch(() => {});
    await chrome.action.setTitle({tabId, title: 'NodeDeck: откройте расширение для выбора или заполнения'}).catch(() => {});
  }
});
chrome.tabs.onRemoved.addListener(tabId => chrome.storage.session.remove(`filled:${tabId}`));
