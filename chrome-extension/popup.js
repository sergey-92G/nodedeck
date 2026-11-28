import {ExtensionError, errorMessage} from './errors.js';

const $ = id => document.getElementById(id);
let catalogue = [], view = 'site';
let tab, matches = [], pageUrl = '', connected = false, busy = false;
const labels = {password: 'Логин и пароль', token: 'Токен', api_key: 'API-ключ', ssh: 'SSH-ключ'};
function status(text = '', error = false) { $('status').textContent = text; $('status').className = error ? 'error' : ''; }
async function send(message) {
  const response = await chrome.runtime.sendMessage(message);
  if (!response || response.error) throw new ExtensionError(response?.error || 'Расширение недоступно.');
  return response.data;
}
async function run(action) {
  if (busy) return;
  busy = true; document.querySelectorAll('button').forEach(b => b.disabled = true);
  try { await action(); } catch (error) { status(errorMessage(error, 'Не удалось выполнить действие.'), true); }
  finally { busy = false; document.querySelectorAll('button').forEach(b => b.disabled = false); }
}
function settings(show) { $('connect').hidden = !show; $('credentials').hidden = show; $('disconnect').hidden = !connected; $('copy-token').hidden = !connected; $('pair').hidden = connected; }
function permissionPattern(url) { const u = new URL(url); return `${u.protocol}//${u.hostname}/*`; }
async function load() {
  status();
  catalogue = []; matches = []; pageUrl = "";
  $("list").replaceChildren(); $("count").textContent = "0";
  const c = await send({type: 'status'}); connected = !!c.url; $('server').value = c.url;
  settings(!connected);
  if (!connected) return;
  [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab?.id) throw new ExtensionError('Выберите вкладку приложения.');
  catalogue = await send({type: 'catalogue'});
  matches = []; pageUrl = '';
  if (/^https?:\/\//.test(tab.url || '')) {
    const result = await send({type: 'matches', tabId: tab.id});
    matches = result.matches; pageUrl = result.url;
  }
  view = matches.length ? 'site' : 'apps';
  render();
  if (pageUrl) await updateAutomatic();
}
async function updateAutomatic() {
  const config = await send({type: 'status'});
  const enabled = config.autoSites.includes(new URL(pageUrl).origin);
  $('automatic').textContent = enabled ? 'Отключить автозаполнение сайта' : 'Разрешить автозаполнение сайта';
  $('automatic').dataset.enabled = String(enabled);
}
function actionButton(label, title, handler, primary = false) {
  const b = document.createElement('button'); b.textContent = label; b.title = title; b.setAttribute('aria-label', title);
  if (primary) b.className = 'primary';
  b.addEventListener('click', () => run(handler)); return b;
}
async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
  } catch {
    throw new ExtensionError('Не удалось скопировать в буфер обмена.');
  }
}

async function use(match, action) {
  const request = {tabId: tab.id, url: pageUrl, keyId: match.key_id, serviceId: match.service_id};
  if (action === 'fill' || action === 'submit') {
    const result = await send({...request, type: 'fill', submit: action === 'submit'});
    status(result.message); return;
  }
  const result = await send({...request, type: 'reveal', action});
  if (action === 'public_key' || action === 'private_key') {
    const url = URL.createObjectURL(new Blob([result.value], {type: 'application/octet-stream'}));
    const a = document.createElement('a'); a.href = url;
    a.download = `${match.name.replace(/[^\p{L}\p{N}_.-]/gu, '_').slice(0,80) || 'ssh-key'}${action === 'public_key' ? '.pub' : '.key'}`;
    a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); status('Файл передан браузеру для скачивания.');
  } else { await copyText(result.value); status('Скопировано.'); }
}
function render() {
  $('list').replaceChildren();
  const q = $('search').value.toLocaleLowerCase();
  $('site').textContent = view === 'apps' ? 'Разрешённые приложения' : pageUrl ? new URL(pageUrl).host : 'Этот сайт';
  $('automatic').hidden = view === 'apps' || !pageUrl;
  $('site-view').className = view === 'site' ? 'primary' : '';
  $('apps-view').className = view === 'apps' ? 'primary' : '';
  if (view === 'apps') {
    const items = catalogue.filter(a => `${a.name} ${a.url}`.toLocaleLowerCase().includes(q));
    $('count').textContent = items.length;
    if (!items.length) { const p = document.createElement('p'); p.className = 'empty'; p.textContent = catalogue.length ? 'Ничего не найдено' : 'Нет разрешённых приложений. Измените доступ браузера в NodeDeck.'; $('list').append(p); }
    for (const app of items) {
      const row = document.createElement('article'); row.className = 'credential';
      const title = document.createElement('strong'); title.textContent = app.name;
      const address = document.createElement('small'); address.textContent = app.url;
      const count = document.createElement('small'); count.textContent = app.credential_count ? `Доступов: ${app.credential_count}` : 'Нет связанных доступов';
      row.append(title, address, count);
      try { const url = new URL(app.url); if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) row.append(actionButton('Открыть', 'Открыть приложение', () => chrome.tabs.create({url: url.href}))); } catch {}
      $('list').append(row);
    }
    return;
  }
  const visible = matches.filter(m => `${m.name} ${m.service_name} ${m.username}`.toLocaleLowerCase().includes(q));
  $('count').textContent = visible.length;
  if (!visible.length) { const empty = document.createElement('p'); empty.className = 'empty'; empty.textContent = matches.length ? 'Ничего не найдено' : 'Для этого сайта нет связанных доступов. Откройте нужный сайт из раздела «Приложения», затем вызовите расширение.'; $('list').append(empty); }
  for (const m of visible) {
    const article = document.createElement('article'); article.className = 'credential';
    const title = document.createElement('strong'); title.textContent = m.name || m.service_name; title.title = title.textContent;
    const subtitle = document.createElement('small'); subtitle.textContent = `${m.username || 'Без логина'} · ${Object.hasOwn(labels, m.kind) ? labels[m.kind] : 'Неизвестный тип'}`;
    const service = document.createElement('small'); service.textContent = m.service_name;
    const actions = document.createElement('div'); actions.className = 'actions';
    if (m.kind === 'password') {
      actions.append(actionButton('Заполнить', 'Заполнить логин и пароль', () => use(m,'fill'), true));
      actions.append(actionButton('Войти', 'Заполнить и отправить форму входа', () => use(m,'submit')));
    }
    if (m.username) actions.append(actionButton('Логин', 'Копировать логин', () => use(m,'username')));
    if (m.kind === 'ssh') {
      if (m.has_public_key) actions.append(actionButton('↓ Открытый', 'Скачать открытый SSH-ключ', () => use(m,'public_key')));
      actions.append(actionButton('↓ Закрытый', 'Скачать закрытый SSH-ключ', () => use(m,'private_key')));
      if (m.has_passphrase) actions.append(actionButton('Фраза', 'Копировать парольную фразу SSH', () => use(m,'passphrase')));
    } else actions.append(actionButton(m.kind === 'password' ? 'Пароль' : 'Копировать', 'Копировать секрет', () => use(m,'secret')));
    article.append(title,subtitle,service,actions); $('list').append(article);
  }
}
$('pair').addEventListener('submit', event => {
  event.preventDefault();
  // Запрос разрешения должен начинаться непосредственно по действию пользователя.
  let pattern; try { pattern = permissionPattern($('server').value); if (!pattern.startsWith('https:')) throw Error(); } catch { status('Укажите HTTPS-адрес NodeDeck.',true); return; }
  chrome.permissions.request({origins: [pattern]}).then(granted => run(async () => {
    if (!granted) throw new ExtensionError('Разрешите подключение к NodeDeck.');
    await send({type: 'pair', url: $('server').value, code: $('code').value}); $('code').value = ''; await load();
  })).catch(() => status('Не удалось запросить разрешение в браузере.', true));
});
$('disconnect').addEventListener('click', () => run(async () => { await send({type: 'disconnect'}); connected = false; matches = []; settings(true); status('Подключение отозвано.'); }));
$('settings').addEventListener('click', () => settings($('connect').hidden));
$('refresh').addEventListener('click', () => run(load));
$('search').addEventListener('input', render);
$('automatic').addEventListener('click', () => {
  if (!pageUrl) return;
  const origins = [permissionPattern(pageUrl)];
  const enabled = $('automatic').dataset.enabled === 'true';
  // Запрос начинаем в обработчике клика; согласие хранится отдельно для точного origin.
  const permission = enabled ? Promise.resolve(true) : chrome.permissions.request({origins});
  permission.then(granted => run(async () => {
    if (!granted) throw new ExtensionError('Разрешение не изменено.');
    await send({type:'automatic', tabId:tab.id, url:pageUrl, enabled:!enabled});
    await updateAutomatic(); status(enabled ? 'Автозаполнение отключено.' : 'Разрешение выдано. Режим входа задаётся в NodeDeck; он применяется при следующей загрузке страницы.');
  })).catch(() => status('Не удалось запросить разрешение в браузере.', true));
});
$('site-view').addEventListener('click', () => {view = 'site'; render();});
$('apps-view').addEventListener('click', () => {view = 'apps'; render();});
$('copy-token').addEventListener('click', () => run(async () => {const result = await send({type: 'token'}); await copyText(result.token); status('Токен скопирован.');}));
run(load);
