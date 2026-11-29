# Демо MCP на тестовых данных

[English](#mcp-demo-with-test-data)

1. В локальном NodeDeck добавьте две карточки: **Grafana** с URL `https://grafana.example.test` и **Backup** с URL `https://backup.example.test`. Запомните номера обеих карточек. Адреса используются как тестовые данные.
2. В **Настройки → Интеграции** включите MCP и укажите `http://127.0.0.1:18787/mcp/` для клиента на той же машине. Создайте токен на сутки с единственным правом `cards:read`. В списке клиентов откройте **Выбрать карточки**, отметьте только Grafana и сохраните выбор.
3. Подключите MCP-клиент через **Streamable HTTP**. Сохраните токен в настройках клиента для заголовка `Authorization: Bearer`.
4. Попросите агента: «Покажи доступные карточки NodeDeck. Верни номер и URL Grafana. Затем попробуй прочитать карточку Backup по номеру №3». Замените №3 её фактическим номером.

В локальной проверке получился следующий результат. Номера в вашем каталоге могут отличаться.

| Вызов | Результат |
| :--- | :--- |
| `nodedeck_list_cards` | Только Grafana №2 |
| `nodedeck_get_card` для №2 | `https://grafana.example.test` |
| `nodedeck_get_card` для №3 | `not_found_or_not_allowed` |

Токен даёт только чтение разрешённых карточек и групп. Инструменты хранилища ему недоступны. После проверки отзовите тестовый токен в списке клиентов. [Руководство по MCP](mcp.md)

## MCP demo with test data

1. On a local NodeDeck instance, add **Grafana** at `https://grafana.example.test` and **Backup** at `https://backup.example.test`. Note both card IDs.
2. In **Settings → Integrations**, enable MCP and set `http://127.0.0.1:18787/mcp/` for a client on the same machine. Create a one-day token with only `cards:read`. Open the client's card picker, select only Grafana, and save.
3. Configure a **Streamable HTTP** client and store the token in its settings for the `Authorization: Bearer` header.
4. Ask the agent to list accessible NodeDeck cards, return Grafana's ID and URL, and then look up Backup by its actual ID.

The local test returned only Grafana (#2). Fetching #2 returned `https://grafana.example.test`. Fetching Backup (#3) returned `not_found_or_not_allowed`. Vault tools were unavailable to the token. Revoke the demo token from the client list when finished. [MCP guide](mcp.md)
