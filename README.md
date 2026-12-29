# TARS. Этапы 1-4: ядро, знания и документы, интеграции

Что здесь есть: каркас FastAPI + SQLite, клиент к OpenAI-совместимым провайдерам,
цикл агента с инструментами, MCP-клиент, постоянная память правил, субагенты,
подтверждения опасных действий, перехват ошибок, база знаний и генерация
документов, РосТендер, склад расходников, Яндекс.Почта, ежедневную подборку и
веб-поиск без ключей. Этап 5 (QR, туннель, фронтенд, гайдлайн, упаковка EXE,
PWA, голосовой ввод) здесь не реализован.

## Запуск

Нужен Python 3.12. Окружение уже создано в `.venv`.

```bat
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m tars.app
```

Программа выбирает свободный порт из диапазона 8000-8050, открывает окно
`http://127.0.0.1:<порт>` и слушает `0.0.0.0` (для доступа с телефона).
Без окна: `.venv\Scripts\python.exe -m tars.app --no-window`.

## Где что лежит

| Путь | Назначение |
| --- | --- |
| `tars/config.py` | пути, порты, лимиты |
| `tars/db.py` | схема SQLite (все таблицы плана) |
| `tars/secrets.py` | Fernet, `Data/secret.key`, перенос ключей из `keys.env` |
| `tars/errors.py` | журнал `Data/tars_error.log`, русские уведомления |
| `tars/providers.py` | чат к модели, поток, `reasoning_effort` |
| `tars/models_catalog.py` | `GET /models`, кэш таблицы `models` |
| `tars/agent.py` | цикл до 15 шагов, фолбэк-вызовы, «Стоп» |
| `tars/toolcalls.py` | разбор вызовов инструмента из ```json и сырого JSON |
| `tars/tools.py` | реестр инструментов: схема, опасность, режим чтения |
| `tars/rostender.py`, `tars/rostender_tools.py`, `tars/tendercard.py` | клиент РосТендера, лимиты, терпимый разбор карточек |
| `tars/tenders.py` | разбор закупки по стоп-правилам, вердикт, письмо с разъяснением |
| `tars/warehouse.py` | склад расходников: остатки, поиск, сверка со сметами |
| `tars/mail.py`, `tars/mailbox.py` | Яндекс.Почта: IMAP, SMTP, вложения, предпросмотр |
| `tars/scheduler.py` | ежедневная подборка: фоновый поток, письмо, действия в чате |
| `tars/websearch.py` | веб-поиск без ключей и чтение страниц по ссылке |
| `tars/mcp_client.py` | Streamable HTTP: initialize, tools/list, tools/call |
| `tars/memory.py` | правила, навыки, сборка системного промпта |
| `tars/subagents.py` | Бухгалтер, Юрист, Сметчик, Снабженец, Аналитик |
| `tars/server/` | API: настройки, провайдеры, модели, MCP, память, чаты, SSE, закупки, склад, почта, веб |
| `tars/app.py` | старт uvicorn и окно pywebview |
| `tests/` | проверки этапов 1-4 |

## Проверки

```bat
.venv\Scripts\python.exe -m compileall tars
.venv\Scripts\python.exe tests\smoke_stage1.py
.venv\Scripts\python.exe tests\stage2_knowledge.py
.venv\Scripts\python.exe tests\stage2_routes.py
.venv\Scripts\python.exe tests\stage3_docs.py
.venv\Scripts\python.exe tests\stage3_archives.py
.venv\Scripts\python.exe tests\stage3_routes.py
.venv\Scripts\python.exe tests\stage4_tenders.py
.venv\Scripts\python.exe tests\stage4_stock.py
.venv\Scripts\python.exe tests\stage4_mail_web.py
.venv\Scripts\python.exe tests\stage4_routes.py
.venv\Scripts\python.exe tests\stage5_ui.py
.venv\Scripts\python.exe tests\stage5_tunnel.py
.venv\Scripts\python.exe tests\stage5_icons.py
.venv\Scripts\python.exe tests\stage5_agent_steps.py
.venv\Scripts\python.exe tests\stage11_hands.py
.venv\Scripts\python.exe tests\stage11_interact.py
.venv\Scripts\python.exe tests\stage11_groups.py
.venv\Scripts\python.exe tests\stage11_provider.py
.venv\Scripts\python.exe tests\stage11_subagent.py
.venv\Scripts\python.exe tests\stage12_attach.py
.venv\Scripts\python.exe tests\stage13_agent.py
.venv\Scripts\python.exe tests\stage13_export.py
.venv\Scripts\python.exe tests\stage14_archives.py
.venv\Scripts\python.exe tests\stage15_prompt.py
.venv\Scripts\python.exe tests\stage16_limits.py
.venv\Scripts\python.exe tests\stage17_keywatch.py
.venv\Scripts\python.exe tests\stage18_pricing.py
.venv\Scripts\python.exe tests\test_mcp_local.py
.venv\Scripts\python.exe tests\test_confirmation.py
.venv\Scripts\python.exe tests\test_stop_and_fallback.py
.venv\Scripts\python.exe tests\test_chat_files.py
.venv\Scripts\python.exe tests\test_chat_setup_tools.py
.venv\Scripts\python.exe tests\live_check.py
.venv\Scripts\python.exe tests\live_chat_check.py
.venv\Scripts\python.exe tests\live_ocr_check.py
.venv\Scripts\python.exe tests\live_docs_check.py
```

`live_check.py`, `live_chat_check.py`, `live_ocr_check.py`, `live_docs_check.py`
и `live_stage4_check.py` обращаются к живым сервисам (RouterAI, РосТендер) с
настоящими ключами. Значения ключей не печатаются: в выводах только маска `***`
плюс последние 4 символа.

Ключи (`ROUTERAI_API_KEY`, `ROSTENDER_API_KEY`, `YANDEX_EMAIL`,
`YANDEX_APP_PASSWORD`) вводятся в Настройки → Ключи. Резервный путь: файл
`keys.env` рядом с `TARS.exe` (формат `КЛЮЧ=значение`, по одной паре на строку).
Импорт из файла заполняет только пустые поля, поэтому исправленные значения
пересохраняйте через экран «Ключи».

## API (кратко)

- `GET /api/health` — состояние программы.
- `GET /api/settings`, `PUT /api/settings` — настройки и маски ключей.
- `GET /api/providers`, `POST /api/providers`, `POST /api/providers/{id}/test` — профили и загрузка моделей.
- `GET /api/models`, `POST /api/models/select` — кэш моделей и выбор.
- `POST /api/secrets` — сохранение ключа из экрана «Ключи».
- `GET /api/mcp/servers`, `POST /api/mcp/servers`, `PUT /api/mcp/servers/{id}`,
  `DELETE /api/mcp/servers/{id}`, `POST /api/mcp/servers/{id}/connect` — MCP.
- `GET /api/memory/rules`, `POST /api/memory/learn` — правила памяти.
- `GET /api/agents`, `POST /api/agents`, `PUT /api/agents/{id}`,
  `DELETE /api/agents/{id}` — субагенты, включая встроенных.
- `GET /api/chats`, `POST /api/chat/stream` — диалог, поток SSE.
- `POST /api/chat/stop`, `POST /api/chat/confirm` — «Стоп» и подтверждение.
- `GET /api/rostender/info`, `GET /api/rostender/templates` — лимиты и шаблоны поиска.
- `GET /api/rostender/search`, `GET /api/rostender/tender/{id}` — поиск и карточка закупки.
- `POST /api/rostender/download` — архив документов закупки в базу знаний.
  Поддерживаются zip, вложенные zip, rar (через UnRAR.exe от WinRAR), 7z
  и сметы .sobx. Архив, который распаковать нечем, программа называет
  по имени и просит прислать файлы по одному.
- `POST /api/tenders/analyze` — разбор по стоп-правилам с вердиктом.
- `GET /api/warehouse`, `POST /api/warehouse`, `POST /api/warehouse/{id}/move`,
  `POST /api/warehouse/check` — склад и сверка со сметами.
- `POST /api/mail/check`, `POST /api/mail/preview`, `POST /api/mail/send` — почта.
- `GET /api/schedule`, `POST /api/schedule`, `DELETE /api/schedule` — подборка по времени.
- `POST /api/web/search`, `POST /api/web/fetch` — поиск и чтение страниц без ключей.

Next: `.venv\Scripts\python.exe -m tars.app`