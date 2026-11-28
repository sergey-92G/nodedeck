// Функция выполняется в изолированном окружении вкладки, без доступа к токену NodeDeck.
export async function fillForm(expectedUrl, credential, policy, submit) {
  if (location.href !== expectedUrl) return {error: 'Страница изменилась. Откройте расширение заново.'};
  const visible = el => el && !el.disabled && !el.readOnly && el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
  const findAll = selector => {
    const roots = [document], matches = [];
    for (const root of roots) {
      matches.push(...root.querySelectorAll(selector));
      for (const el of root.querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
    }
    return matches.filter(visible);
  };
  const choose = selector => { const found = findAll(selector); return found.length === 1 ? found[0] : null; };
  const isUsername = el => el.autocomplete.toLowerCase().split(/\s+/).includes('username');
  try {
    // Ждём отложенную отрисовку формы, но не переносим доступы на другой адрес.
    for (let attempt = 0; attempt < 20; attempt++) {
      if (location.href !== expectedUrl) return {error: 'Страница изменилась. Откройте расширение заново.'};
      if (findAll('input').some(el => el.type === 'password' || isUsername(el)) || (policy.username_selector && choose(policy.username_selector))) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    const passwords = findAll('input[type="password"]');
    const password = policy.password_selector ? choose(policy.password_selector) : passwords.length === 1 ? passwords[0] : null;
    if (policy.password_selector && !password) return {error: 'Настроенное поле пароля не найдено.'};
    if (password && (!visible(password) || password.tagName !== 'INPUT' || password.type !== 'password')) return {error: 'Поле пароля недоступно.'};
    if (!password && passwords.length > 1) return {error: 'На странице несколько полей пароля. Настройте поля входа в NodeDeck.'};
    const inputs = password?.form ? Array.from(password.form.elements) : findAll('input');
    const candidates = inputs.filter(el => el.tagName === 'INPUT' && ['text','email','tel'].includes(el.type) && visible(el) && (isUsername(el) || !/otp|one.?time|captcha|search|code/i.test(`${el.autocomplete} ${el.name} ${el.id}`)));
    const marked = candidates.filter(isUsername);
    const possible = marked.length ? marked : candidates;
    if (!policy.username_selector && possible.length > 1) return {error: 'На странице несколько полей логина. Укажите поле в настройках входа.'};
    const username = policy.username_selector ? choose(policy.username_selector) : possible[0];
    if (policy.username_selector && !username) return {error: 'Настроенное поле логина не найдено.'};
    if (username && (!visible(username) || username.tagName !== 'INPUT' || !['text','email','tel'].includes(username.type))) return {error: 'Поле логина недоступно.'};
    if (!password && !username) return {error: 'Форма входа не найдена. Настройте поля входа в NodeDeck.'};
    const form = password?.form || username?.form;
    if (password && username && password.form !== username.form) return {error: 'Логин и пароль относятся к разным формам.'};
    if (form?.action && new URL(form.action, location.href).origin !== location.origin) return {error: 'Форма отправляет данные на другой сайт. Заполнение отменено.'};
    const button = policy.submit_selector ? choose(policy.submit_selector) : Array.from(form?.elements || []).find(el => el.type === 'submit' && visible(el));
    if (button?.formAction && new URL(button.formAction, location.href).origin !== location.origin) return {error: 'Кнопка отправляет данные на другой сайт. Заполнение отменено.'};
    if (location.href !== expectedUrl) return {error: 'Страница изменилась. Откройте расширение заново.'};
    const write = (el, value) => {
      if (!el || !value) return;
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(el, value);
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
    };
    if (!credential.username && (submit || username?.value || !password)) return {error: 'Проверьте логин и продолжите вход вручную.'};
    write(username, credential.username);
    if (location.href !== expectedUrl) return {error: 'Страница изменилась. Откройте расширение заново.'};
    if (password && (!password.isConnected || password.form !== form || !visible(password))) return {error: 'Форма изменилась. Повторите заполнение.'};
    if (form?.action && new URL(form.action, location.href).origin !== location.origin) return {error: 'Адрес формы изменился.'};
    write(password, credential.value);
    if (submit) {
      if (location.href !== expectedUrl) return {error: 'Страница изменилась. Повторите вход вручную.'};
      if ((password && (!password.isConnected || password.form !== form || !visible(password))) ||
          (username && (!username.isConnected || username.form !== form || !visible(username)))) return {error: 'Форма изменилась. Повторите заполнение.'};
      if ((form?.action && new URL(form.action, location.href).origin !== location.origin) || (button?.formAction && new URL(button.formAction, location.href).origin !== location.origin)) return {error: 'Адрес отправки изменился. Вход отменён.'};
      if (!password) return {message: 'Логин заполнен. Перейдите к следующему шагу.'};
      if (button && ['BUTTON','INPUT'].includes(button.tagName) && button.isConnected && visible(button) && (!form || button.form === form)) { if (form && !form.noValidate && !button.formNoValidate && !form.reportValidity()) return {message: 'Проверьте заполнение обязательных полей.'}; button.click(); }
      else return {message: 'Поля заполнены. Нажмите кнопку входа на странице.'};
    }
    return {message: submit ? 'Нажата кнопка входа. Проверьте результат на сайте.' : 'Поля заполнены.'};
  } catch { return {error: 'Не удалось заполнить форму. Проверьте селекторы в NodeDeck.'}; }
}
