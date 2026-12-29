# TARS. Этап 3: генерация документов, картинок и архивов

Дата: 2 декабря 2026. Реализация по плану `C:\Users\Whirlwind\.opencode\plan\tars-3-docs.md`.
Этапы 1 и 2 не менялись по поведению. Этапы 4 и 5 не трогались.

## Новые файлы (строки)

| Файл | Строки | Назначение |
| --- | --- | --- |
| `tars/builders/__init__.py` | 17 | список модулей пакета |
| `tars/builders/schema.py` | 271 | строгая проверка схемы документа, русские ошибки |
| `tars/builders/style.py` | 187 | оформление: умолчания плюс правила памяти |
| `tars/builders/raster.py` | 180 | вывод схемы в SVG и в PNG через Pillow |
| `tars/builders/charts.py` | 322 | диаграммы bar, line, pie, hbar; инструмент `chart_create` |
| `tars/builders/signature.py` | 84 | файлы печати и блоки подписи для reportlab |
| `tars/builders/pdf_builder.py` | 298 | PDF на reportlab |
| `tars/builders/docx_builder.py` | 194 | DOCX на python-docx |
| `tars/builders/xlsx_builder.py` | 177 | XLSX на openpyxl и CSV в UTF-8 с BOM |
| `tars/builders/pptx_builder.py` | 206 | PPTX на python-pptx |
| `tars/builders/zip_builder.py` | 262 | распаковка с защитой и упаковка; инструменты `zip_extract`, `zip_pack` |
| `tars/builders/docgen.py` | 296 | единая точка: схема, реквизиты, правила, файл; `doc_create`, `doc_build_from_text` |
| `tars/fonts.py` | 178 | скачивание и проверка шрифтов Liberation |
| `tars/artifacts.py` | 218 | готовые файлы, список, скачивание, превью |
| `tars/imagegen.py` | 203 | картинки по описанию; инструмент `image_generate` |
| `tars/docskills.py` | 96 | навыки типовых документов РФ |
| `tars/server/routes_docs.py` | 105 | `/api/docs`, `/api/docs/build`, `/api/artifacts` |
| `tars/server/routes_charts.py` | 81 | `/api/charts` |
| `tars/server/routes_images.py` | 50 | `/api/images` |
| `tars/server/routes_zip.py` | 85 | `/api/zip/extract`, `/api/zip/pack` |
| `tests/stage3_docs.py` | 281 | схема, оформление, PDF, Office, диаграммы |
| `tests/stage3_archives.py` | 201 | архивы, инструменты, файлы |
| `tests/stage3_routes.py` | 162 | маршруты по HTTP |
| `tests/live_image_check.py` | 51 | живая проверка картинки |

Ни один файл не превышает 350 строк (`python -m compileall tars` даёт код 0).

## Изменённые файлы

| Файл | Строки | Что изменено |
| --- | --- | --- |
| `tars/config.py` | 62 | папки `Data/fonts`, `Data/archives`, `Data/previews` |
| `tars/db.py` | 324 | миграция таблицы `artifacts`: `title`, `size`, `chat_title` |
| `tars/tools.py` | 254 | метод `_register_stage3` с шестью инструментами этапа 3 |
| `tars/server/app.py` | 99 | подключение роутеров этапа 3 и навыков документов |
| `requirements.txt` | 14 | `reportlab`, `python-pptx`, `pypdfium2` |
| `README.md` | 75 | таблица файлов, проверки, список маршрутов |
| `tests/smoke_stage1.py` | 146 | вызов `toolcalls.extract_json_calls` вместо устаревшего пути |

`tests/smoke_stage1.py` падал и до этапа 3: этап 2 перенёс функцию разбора
вызовов в `tars/toolcalls.py`, а тест звал её через `tars.agent`. Правка
однострочная, поведение теста не менялось.

## Что сделано

- Схема документа: `title`, `format` (pdf, docx, xlsx, csv, pptx), элементы
  `title`, `heading`, `paragraph`, `list`, `table`, `image`, `chart`,
  `signature`, `pagebreak`. Неизвестный элемент, формат или тип значения дают
  понятную русскую ошибку. Сырой JSON пользователю не показывается.
- Оформление: основной текст 11 pt нежирный, выравнивание строго из запроса
  («по ширине» = BOTH), жирный только в заголовках. Реквизиты ИП подставляются
  метками `{{inn}}` и подобными. Правила `memory_rules` (шрифт, кегль,
  выравнивание, жирный) имеют приоритет над умолчаниями.
- Шрифты: Liberation Serif Regular, Liberation Serif Bold, Liberation Sans
  Regular скачиваются в `Data/fonts` из пакета Debian `fonts-liberation2`.
  Проверка: размер больше 100 КБ и наличие кириллических знаков через
  `reportlab.pdfbase.ttfonts.TTFont` (`face.charToGlyph`).
- Печать и подпись: PNG из `Data/stamps` вставляются справа от поля «Подпись».
  Если поля подписи нет, штамп не ставится. Если модель выбрала место сама
  (`"signature": "auto"`), штамп встаёт в правый нижний угол.
- Картинки: запрос к моделям с выходом `image` (`recraft/recraft-v4`,
  `bytedance-seed/seedream-4.5`, `sourceful/riverflow-v2.5-fast`,
  `google/gemini-3.1-flash-image-preview`). Ответ приходит картинкой и
  ссылкой на скачивание.
- Диаграммы: SVG собирается на чистом Python, PNG рисует Pillow на шрифте
  Liberation Sans. Виды: столбики, линия, круги, горизонтальные столбики.
- Архивы: распаковка без лимита на число файлов, отказ по коэффициенту сжатия
  и общему размеру, отказ по путям `../`, пропуск битых файлов с сообщением.
  Упаковка набора файлов в `.zip`.
- Инструменты агента: `doc_create`, `doc_build_from_text`, `chart_create`,
  `image_generate`, `zip_extract`, `zip_pack`. Все шесть пишут файлы, поэтому
  помечены `read_only=False` и не работают в режиме «Советуй».
- Маршруты: `/api/docs`, `/api/docs/build`, `/api/charts`, `/api/images`,
  `/api/artifacts`, `/api/artifacts/{id}/download`,
  `/api/artifacts/{id}/preview`, `/api/zip/extract`, `/api/zip/pack`.
  Скачивание отдаёт `Content-Disposition: attachment` с именем в UTF-8.

## Результаты проверок

| Проверка | Итог |
| --- | --- |
| `python -m compileall tars` | код 0 |
| `tests\smoke_stage1.py` | пройдено |
| `tests\stage2_knowledge.py` | пройдено, 0 провалов |
| `tests\stage2_routes.py` | пройдено, 0 провалов |
| `tests\stage3_docs.py` | пройдено, 0 провалов (32 проверки) |
| `tests\stage3_archives.py` | пройдено, 0 провалов (21 проверка) |
| `tests\stage3_routes.py` | пройдено, 0 провалов (14 проверок) |
| `tests\test_mcp_local.py` | пройдено |
| `tests\test_confirmation.py` | пройдено |
| `tests\test_stop_and_fallback.py` | пройдено |

Конкретные критерии приёмки:

- PDF с кириллицей: текст извлекается `pypdf`, ИНН из реквизитов подставлен,
  таблица читается.
- DOCX, XLSX, PPTX открываются `python-docx`, `openpyxl`, `python-pptx`.
- Выравнивание BOTH применяется в PDF (`TA_JUSTIFY`) и DOCX (`JUSTIFY`).
- Основной текст 11 pt нежирный, жирный только в заголовках.
- Печать вставляется при наличии поля «Подпись» и при `signature: auto`,
  не вставляется при отсутствии поля.
- Архив-бомба отклонена («Архив подозрительно сильно сжат»), путь `../`
  отклонён, архив с 60 файлами распакован полностью, битый файл пропущен.
- CSV записан в UTF-8 с BOM.
- Диаграмма даёт PNG и SVG.

Живая проверка (`tests\live_image_check.py`, настоящие запросы к RouterAI):

```
провайдер: https://routerai.ru, ключ заполнен: True
модель изображений: recraft/recraft-v4
HTTP-запрос выполнен, файл: Схема подключения электрического щита  в_4.webp
размер: 659534 байт, формат: webp
ссылка: /api/artifacts/4/download, время: 13.0 с
запись в таблице artifacts: есть
ЖИВАЯ КАРТИНКА ПОЛУЧЕНА
```

Первый запрос упал с кодом 404: маршрут `/chat/completions` у провайдера
не работает, запрос уходит на `/api/v1/chat/completions`. После правки
`imagegen._request` перебирает оба пути, как это делает `providers.py`.
Итог: три обращения к провайдеру, два успешных, файлы сохранены в
`Data/artifacts`, строки есть в таблице `artifacts`. Значения ключей
не печатались и не писались в журнал.

Память: чистый процесс с импортом пакета занимает 19.5 МБ. Пик на один
документ: PDF 54.8 МБ, DOCX 39.9 МБ, XLSX 36.1 МБ, PPTX 40.0 МБ, CSV 19.9 МБ.
Импорты тяжёлых библиотек ленивые, каждая сборка тянет только свой модуль.

Процессы проверок выключены: порты 8000-8050 свободны, тестовые серверы
остановлены.

## Отклонения и заметки

1. Распаковка архивов с именами без флага UTF-8: имена в кодировке cp437
   возвращаются к русскому тексту, иначе файл не сохранился бы на диске.
2. `pypdfium2` добавлен в зависимости для превью первой страницы PDF.
   Без него превью собиралось бы рисованием по тексту, то есть неточно.
3. Превью для DOCX, XLSX и PPTX строится по содержимому файла (текст и таблица
   первой страницы), потому что точная растеризация Office недоступна.
4. Для `signature: "auto"` в схему добавляется элемент `signature` с меткой
   «М.П.», поэтому все сборщики ставят штамп одинаково.
5. Навыки типовых документов РФ создаются при старте сервера и не дублируются.
6. Живая генерация документов моделью отложена: план требует один живой
   прогон после этапа 5. Локально `doc_build_from_text` проверен на разбор
   ответа модели и на понятные ошибки.

Next: `.venv\Scripts\python.exe -m tars.app`