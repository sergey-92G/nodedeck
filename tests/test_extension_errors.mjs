import assert from 'node:assert/strict';
import {test} from 'node:test';

test('background service worker reports localized failures and validates pairing before saving', async () => {
  const connection = {url: 'https://netdash.example.test', token: 'synthetic'};
  let saved = connection;
  let listener;
  const originalFetch = globalThis.fetch;
  const sender = {id: 'extension', url: 'chrome-extension://extension/popup.html'};
  globalThis.chrome = {
    storage: {
      local: {
        setAccessLevel: async () => {},
        get: async () => ({connection: saved}),
        set: async data => { saved = data.connection; },
      },
      session: {setAccessLevel: async () => {}},
    },
    runtime: {
      id: sender.id,
      getURL: name => `chrome-extension://extension/${name}`,
      onMessage: {addListener: callback => { listener = callback; }},
    },
    tabs: {onUpdated: {addListener() {}}, onRemoved: {addListener() {}}},
  };
  const send = message => new Promise(resolve => assert.equal(listener(message, sender, resolve), true));
  const catalogue = {type: 'catalogue'};

  try {
    await import('../chrome-extension/background.js');
    globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
    assert.deepEqual(await send(catalogue), {error: 'Не удалось связаться с NodeDeck. Проверьте подключение.'});
    globalThis.fetch = async () => { throw new DOMException('Timed out', 'TimeoutError'); };
    assert.deepEqual(await send(catalogue), {error: 'NodeDeck не ответил вовремя.'});
    globalThis.fetch = async () => Response.json({detail: 'Too Many Requests'}, {status: 429});
    assert.deepEqual(await send(catalogue), {error: 'Слишком много запросов. Повторите попытку позже.'});
    globalThis.fetch = async () => Response.json({detail: 'Доступ к записи закрыт'}, {status: 403});
    assert.deepEqual(await send(catalogue), {error: 'Доступ к записи закрыт'});
    globalThis.fetch = async () => new Response('<html>Proxy error</html>');
    assert.deepEqual(await send(catalogue), {error: 'NodeDeck вернул некорректный ответ.'});

    saved = undefined;
    const pair = {type: 'pair', url: connection.url, code: 'demo'};
    assert.deepEqual(await send({...pair, url: 'bad-url'}), {error: 'Укажите HTTPS-адрес NodeDeck.'});
    globalThis.fetch = async () => Response.json({});
    assert.deepEqual(await send(pair), {error: 'NodeDeck вернул некорректный ответ.'});
    assert.equal(saved, undefined);
    globalThis.fetch = async () => Response.json({token: connection.token});
    assert.deepEqual(await send(pair), {data: {url: connection.url}});
    assert.deepEqual(saved, connection);
  } finally {
    globalThis.fetch = originalFetch;
    delete globalThis.chrome;
  }
});
