/* Экран чата: режимы, модель, сообщения, поток шагов, файлы ответа. */

import { get, post, put, upload, del } from "./api.js";
import { el, qs, clear, showError, info, modal, text, closeModal } from "./ui.js";
import { icon } from "./icons.js";
import { createComposer } from "./chat_input.js";
import { createStream } from "./chat_stream.js";
import { addLiveLine, artifactCards, artifactNode, errorNode, liveBlock, messageNode, thinkBlock } from "./chat_cards.js";
import { plainText, richText } from "./text.js";
import { save_markdown } from "./export_md.js";

const SEEN = new Set();
const HISTORY = new Set();
// Поток текущего экрана: им подхватываются шаги хода, начатого до ухода.
let liveStream = null;

// Уход с экрана чата: транспорт потока гасим сразу. Иначе соединения SSE
// остаются открытыми от прошлого экрана, копятся, и браузер перестаёт
// пропускать обычные запросы: вкладки не переключаются, экран пустой.
// Ход на сервере при этом продолжается, ответ подхватит attach().
function stopLiveStream() {
  if (!liveStream) return;
  const stream = liveStream;
  liveStream = null;
  stream.stop();
}
window.addEventListener("tars:leave-chat", stopLiveStream);
// Экран чата: номер открытого чата нужен индикатору контекста.
let currentState = null;
// Повторный ответ: узел сообщений, поле ввода и признак идущего потока.
let messagesHost = null;
let composerRef = null;
let regenerateBusy = false;

function attachmentNames(item) {
  if (!item.attachments) return [];
  try {
    const parsed = JSON.parse(item.attachments);
    return Array.isArray(parsed) ? parsed.filter((name) => typeof name === "string") : [];
  } catch (error) {
    return [];
  }
}

async function loadChats() {
  const data = await get("/api/chats");
  return data.chats || [];
}

/* Кэш моделей: список приходит из настроек, при сбое остаётся поле ввода. */
async function loadModelList() {
  try {
    const data = await get("/api/models");
    return data.models || [];
  } catch (error) {
    return [];
  }
}

async function loadCommands() {
  try {
    const data = await get("/api/commands");
    return data.commands || [];
  } catch (error) {
    return [];
  }
}

function fillModelControl(node, models, current) {
  if (node.tagName === "SELECT") {
    clear(node);
    const ids = new Set(models.map((item) => item.model_id).filter(Boolean));
    if (current && !ids.has(current)) {
      const option = document.createElement("option");
      option.value = current;
      option.textContent = current;
      node.appendChild(option);
    }
    for (const item of models) {
      if (!item.model_id) continue;
      const option = document.createElement("option");
      option.value = item.model_id;
      option.textContent = item.name || item.model_id;
      node.appendChild(option);
    }
    if (current) node.value = current;
  } else {
    node.value = current || "";
  }
}

/* Примеры запросов: chip — подпись кнопки, text — фраза в поле ввода. */
const EXAMPLE_PROMPTS = [
  { chip: "Составь смету", text: "Составь смету" },
  { chip: "Найди закупки", text: "Найди закупки" },
  { chip: "Разбери договор", text: "Разбери договор" },
  { chip: "Сделай коммерческое предложение", text: "Сделай коммерческое предложение" },
  { chip: "Что осталось на складе", text: "Что осталось на складе" },
  { chip: "Проверь почту", text: "Проверь почту" },
  { chip: "Диктовать акт", text: "Диктуй акт: я запишу словами, программа оформит документ" },
  { chip: "Добавь сотрудника из фото паспорта", text: "Добавь сотрудника из фото паспорта" },
];

function hasMessages(host) {
  return !!host.querySelector(".msg");
}

function removeEmptyState(host) {
  const node = host.querySelector(".empty-state");
  if (node) node.remove();
}

/* Пустой чат: заголовок, примеры запросов и подсказка про вложения. */
function renderEmptyState(host, composer) {
  removeEmptyState(host);
  const node = el(`
    <div class="empty-state">
      <h2 class="empty-title">С чем помогу?</h2>
      <div class="empty-chips" role="list">
        ${EXAMPLE_PROMPTS.map(() =>
          `<button class="empty-chip" type="button" role="listitem"></button>`).join("")}
      </div>
      <p class="empty-hint">Можно прикрепить фото или файл — разберу</p>
    </div>`);
  const chips = [...node.querySelectorAll(".empty-chip")];
  chips.forEach((chip, index) => {
    const item = EXAMPLE_PROMPTS[index];
    chip.append(text(item.chip));
    chip.onclick = () => {
      if (composer) composer.set(item.text);
    };
  });
  host.appendChild(node);
}

function removeRegenerate(host) {
  const node = host.querySelector(".regen");
  if (node) node.remove();
}

/* Кнопка «Ответить заново» стоит только под последним ответом агента. */
function renderRegenerate(host) {
  removeRegenerate(host);
  if (!host || regenerateBusy) return;
  const nodes = host.querySelectorAll(".msg.agent");
  const last = nodes[nodes.length - 1];
  if (!last) return;
  const row = el(`<div class="regen"><button type="button">` +
    `${icon("refresh", "icon")}<span>Ответить заново</span></button></div>`);
  row.querySelector("button").onclick = () => regenerate();
  last.appendChild(row);
}

/* Вложения прошлого запроса лежат на диске: забираем байты и шлём заново. */
async function attachmentFiles(chatId, names) {
  const files = [];
  for (const name of names) {
    const response = await fetch(
      `/api/chats/${chatId}/uploads/${encodeURIComponent(name)}`,
      { credentials: "same-origin" });
    if (!response.ok) {
      throw new Error(`Вложение «${name}» не получилось забрать с диска.`);
    }
    const blob = await response.blob();
    files.push(new File([blob], name));
  }
  return files;
}

/* Общий путь отправки: запрос из поля ввода и «Ответить заново». */
async function sendMessage(text, files, names) {
  const host = messagesHost;
  const composer = composerRef;
  if (!host || !composer || !liveStream) return;
  // Агент ждёт ключ обычным сообщением: следующее сообщение уходит
  // ответом хода и не печатается в ленте открытым текстом.
  if (liveStream.waitingSecret && String(text || "").trim()) {
    try {
      await liveStream.answerSecret(text);
    } catch (error) {
      showError(error, { step: "ключ доступа" });
    }
    return;
  }
removeEmptyState(host);
  host.appendChild(messageNode("user", text, "",
    names || (files || []).map((file) => file.name)));
  // Агент спросил вопросом или выбором модели: следующее сообщение
  // уходит ответом хода, а не новым запросом.
  if (liveStream.waitingQuestion && String(text || "").trim()) {
    try {
      await liveStream.answerQuestion(text);
    } catch (error) {
      showError(error, { step: "ответ агенту" });
    }
    return;
  }
  if (liveStream.waitingModel && String(text || "").trim()) {
    try {
      await liveStream.answerModel(text);
      info("Модель выбрана.");
    } catch (error) {
      showError(error, { step: "модель" });
    }
    return;
  }
  // Явная просьба показать файлы: снимаем метки виденных, чтобы карточки
  // снова появились в конце этого хода, и добавляем карточки файлов из
  // общего списка (вкладка «Файлы»), созданных в других чатах. Копий
  // при этом не плодим: карточка ведёт на тот же самый файл.
  // Без такой просьбы старые файлы под сообщениями не всплывают.
  const rawText = String(text || "");
  // Отрицание («не показывай», «пока не просят») показом не считается.
  const negated = /(не\s+(показ|скид|прис|прилож|суй|пихай|выдава|трогай)|пока\s+не\s+(покаж|скид|прис|прилож|суй|пихай|выдава|трогай|прош|скаж))/i.test(rawText);
  const wantsFiles = !negated && /(покаж|скинь|пришли|дай|приложи|поработай|нужн|открой|разбери|передел|перегенер|доработай|исправь|обнов)[^\n]{0,60}(файл|кп|коммерч|документ)|(файл|кп|коммерч|документ)[^\n]{0,60}(покаж|скинь|пришли|дай|приложи|поработай|нужн|открой|разбери|передел|перегенер|доработай|исправь|обнов)/i.test(rawText);
  if (wantsFiles && currentState && currentState.chatId) {
    try {
      const data = await get(`/api/artifacts?chat_id=${currentState.chatId}&limit=20`);
      for (const item of data.artifacts || []) SEEN.delete(item.id);
    } catch { /* метки снимем в следующий раз */ }
    try {
      const all = await get("/api/artifacts?limit=50");
      const needle = /коммерч|кп/i.test(String(text || "")) ? /коммерч|кп/i : null;
      for (const item of all.artifacts || []) {
        if (item.chat_id === currentState.chatId) continue;
        const hay = `${item.title || ""} ${item.file_name || ""}`;
        if (needle && !needle.test(hay)) continue;
        if (SEEN.has(item.id)) continue;
        host.appendChild(artifactNode(item, {}));
        SEEN.add(item.id);
      }
    } catch { /* общий список не обязателен для хода */ }
  }
  regenerateBusy = true;
  removeRegenerate(host);
  composer.setStreaming(true);
  await syncSettings(currentState);
  let paths = [];
  if (files && files.length) {
    try {
      const form = new FormData();
      for (const file of files) form.append("files", file);
      const saved = await upload("/api/chat/upload", form);
      paths = saved.files || [];
    } catch (error) {
      regenerateBusy = false;
      composer.setStreaming(false);
      renderRegenerate(host);
      host.appendChild(errorNode("Вложения не загрузились. Отправьте сообщение снова."));
      showError(error, { step: "вложения" });
      return;
    }
  }
  liveStream.start(text, { files: paths });
}

/* Повторный ответ: последний запрос из базы, прошлый ответ остаётся в чате. */
async function regenerate() {
  if (regenerateBusy || !currentState || !messagesHost) return;
  const chatId = currentState.chatId;
  let last = null;
  try {
    const data = await get(`/api/chats/${chatId}/messages`);
    const items = (data.messages || []).filter((item) => item.role === "user");
    last = items.length ? items[items.length - 1] : null;
  } catch (error) {
    showError(error, { step: "история чата" });
    return;
  }
  const text = String((last && last.content) || "").trim();
  if (!text) {
    info("В этом чате нет запроса, который можно повторить.");
    return;
  }
  const names = attachmentNames(last);
  let files = [];
  if (names.length) {
    try {
      files = await attachmentFiles(chatId, names);
    } catch (error) {
      showError(error, { step: "вложения" });
      return;
    }
  }
  info("Генерирую ответ заново.");
  await sendMessage(text, files, names);
}

async function ensureChat(state, select) {
  const chats = await loadChats();
  if (chats.length) {
    state.chatId = chats[0].id;
    if (select) fillSelect(chats, state.chatId);
    return chats;
  }
  const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
  state.chatId = created.chat.id;
  if (select) fillSelect([created.chat], state.chatId);
  return [created.chat];
}

function fillSelect(chats, current) {
  const select = document.getElementById("chat-select");
  if (!select) return;
  clear(select);
  for (const chat of chats) {
    const option = document.createElement("option");
    option.value = String(chat.id);
    option.textContent = `Чат ${chat.id}: ${chat.title}`;
    if (chat.id === current) option.selected = true;
    select.appendChild(option);
  }
}

/* Название чата попадает в разметку: кавычки и угловые скобки обезвреживаем. */
function quoted(value) {
  return String(value)
    .replace(/\u0026/g, "\u0026amp;")
    .replace(/</g, "\u003clt;")
    .replace(/>/g, "\u003egt;")
    .replace(/"/g, "\u0022quot;");
}

/* Показывает свежий чат: если чатов не осталось, создаёт новый. */
async function freshChat(state, host, composer) {
  const list = await loadChats();
  if (!list.length) {
    const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
    state.chatId = created.chat.id;
    fillSelect([created.chat], state.chatId);
    await openChat(host, composer, state.chatId);
    return;
  }
  state.chatId = list[0].id;
  fillSelect(list, state.chatId);
  await openChat(host, composer, state.chatId);
}

/* Окно управления чатом: переименование и удаление с подтверждением. */
async function manageChat(state, host, composer) {
  const chats = await loadChats();
  const current = chats.find((item) => item.id === state.chatId) || chats[0];
  if (!current) {
    info("Чатов нет. Нажмите «Новый чат», чтобы создать первый.");
    return;
  }
  const title = String(current.title || "Новый чат");
  const box = await modal(
    `Чат «${quoted(title)}»`,
    `<p class="muted">Удалить чат «${quoted(title)}»? Сообщения удалятся безвозвратно.</p>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const rename = el(`<button>${icon("edit", "icon")}Переименовать</button>`);
  rename.onclick = () => renameChat(state, host, composer, current);
  const remove = el(`<button class="danger">${icon("trash", "icon")}Удалить</button>`);
  remove.onclick = async () => {
    try {
      await del(`/api/chats/${current.id}`);
    } catch (error) {
      showError(error, { step: "чаты" });
      return;
    }
    closeModal();
    info("Чат удалён.");
    await freshChat(state, host, composer);
  };
  row.appendChild(rename);
  row.appendChild(remove);
  const download = el(`<button>${icon("download", "icon")}Скачать переписку (.md)</button>`);
  download.onclick = () => exportMarkdown(current);
  const downloadAll = el(`<button>${icon("download", "icon")}Скачать все чаты (.md)</button>`);
  downloadAll.onclick = () => exportMarkdown(null, true);
  row.appendChild(download);
  row.appendChild(downloadAll);
}

/* Скачивание переписки из окна управления чатом: один чат или все сразу. */
async function exportMarkdown(chat, all = false) {
  const title = String((chat && chat.title) || "Новый чат");
  const name = all ? "ТАРС — все чаты.md" : `ТАРС — ${title}.md`;
  const url = all ? "/api/chats/export.md" : `/api/chats/${chat.id}/export.md`;
  try {
    const answer = await save_markdown(name, url);
    info(answer && answer.path ? `Переписка сохранена: ${answer.path}`
      : `Переписка скачана: ${name}`);
  } catch (error) {
    showError(error, { step: "экспорт переписки" });
  }
}

/* Окно экспорта текущего чата: имя файла по умолчанию и кнопка «Скачать». */
async function exportChatModal(state, host, composer) {
  const chats = await loadChats();
  const current = chats.find((item) => item.id === state.chatId) || chats[0];
  if (!current) {
    info("Чатов нет. Скачивать нечего.");
    return;
  }
  const title = String(current.title || "Новый чат");
  const suggested = `ТАРС — ${title}.md`;
  const box = await modal(
    `Скачать переписку «${quoted(title)}»`,
    `<p class="muted">Файл Markdown сохранит переписку со всеми сообщениями, вызовами инструментов и вложениями.</p>
     <div class="field"><label for="export-name">Имя файла</label>
       <input id="export-name" value="${quoted(suggested)}"></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Скачать</button>`);
  save.onclick = async () => {
    const name = qs(box, "#export-name").value.trim() || suggested;
    save.disabled = true;
    try {
      const answer = await save_markdown(name, `/api/chats/${current.id}/export.md`);
      closeModal();
      info(answer && answer.path ? `Переписка сохранена: ${answer.path}`
        : `Переписка скачана: ${name}`);
    } catch (error) {
      save.disabled = false;
      showError(error, { step: "экспорт переписки" });
    }
  };
  row.appendChild(save);
}

async function renameChat(state, host, composer, current) {
  const box = await modal(
    `Название чата «${quoted(current.title || "Новый чат")}»`,
    `<div class="field"><label for="chat-title">Название чата</label>
       <input id="chat-title" value="${quoted(current.title || "Новый чат")}"></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить название</button>`);
  save.onclick = async () => {
    const title = qs(box, "#chat-title").value.trim();
    if (!title) {
      showError(new Error("Название чата пустое."), { step: "чаты" });
      return;
    }
    try {
      const answer = await put(`/api/chats/${current.id}`, { title });
      closeModal();
      info("Название чата сохранено.");
      const list = await loadChats();
      const saved = (answer && answer.chat) || null;
      const fresh = saved
        ? list.map((item) => (item.id === saved.id ? saved : item))
        : list;
      fillSelect(fresh, current.id);
      state.chatId = current.id;
      await openChat(host, composer, current.id);
    } catch (error) {
      showError(error, { step: "чаты" });
    }
  };
  row.appendChild(save);
}

/* Сводка после сжатия сессии: в строке сообщения стоит метка compact или
   auto_compact. Такая сводка заменяет старые сообщения в базе. */
function compactNote(item) {
  const steps = item && item.steps;
  if (!steps || typeof steps !== "object") return false;
  return Boolean(steps.compact || steps.auto_compact);
}

/* Номер запроса истории: быстрый переход между чатами не должен подмешать
   сообщения другого чата, а сбой сети не должен убирать показанное. */
let historyRequest = 0;

async function loadHistory(host, chatId) {
  if (!host || !host.isConnected) return;
  const request = ++historyRequest;
  let data = null;
  try {
    data = await get(`/api/chats/${chatId}/messages`);
  } catch (error) {
    // История не пришла: сообщения на экране оставляем, ошибку показываем.
    showError(error, { step: "история чата" });
    return;
  }
  // Пока шёл запрос, открыли другой чат: этот ответ уже не нужен.
  if (request !== historyRequest || !host.isConnected) return;
  clear(host);
  SEEN.clear();
  HISTORY.clear();
  // Шаги хода восстанавливаем из строк инструментов: раньше после
  // перезахода они не показывались вообще, проверить вызовы было нельзя.
  let pendingTools = [];
  const flushTools = () => {
    if (!pendingTools.length) return;
    const block = liveBlock("Шаги агента");
    for (const toolItem of pendingTools) {
      let argKeys = "";
      try {
        const parsed = typeof toolItem.tool_args === "string"
          ? JSON.parse(toolItem.tool_args || "{}") : (toolItem.tool_args || {});
        argKeys = Object.keys(parsed).join(", ");
      } catch { argKeys = ""; }
      const status = (toolItem.steps && toolItem.steps.status) || "";
      const line = `Инструмент ${toolItem.tool_name || "?"}` +
        `${argKeys ? ` (${argKeys})` : ""}${status ? ` · ${status}` : ""}`;
      addLiveLine(block, line, "tool");
      const output = String(toolItem.tool_result || toolItem.content || "").trim();
      if (output) {
        const short = output.length > 400 ? `${output.slice(0, 400)}…` : output;
        addLiveLine(block, short.split("\n").slice(0, 4).join(" "), "out");
      }
    }
    host.appendChild(block);
    pendingTools = [];
  };
  for (const item of data.messages || []) {
    if (item.role === "tool") {
      pendingTools.push(item);
    } else if (item.role === "user") {
      flushTools();
      host.appendChild(messageNode("user", item.content || "", "",
        attachmentNames(item)));
    } else if (item.role === "assistant") {
      flushTools();
      const body = item.content || "";
      if (item.reasoning) {
        host.appendChild(thinkBlock(item.reasoning));
      }
      HISTORY.add(plainText(body));
      // Сжатие сессии сводкой заменяет старые сообщения: помечаем такую
      // сводку, чтобы пропажа переписки была видна и объяснима.
      const compact = compactNote(item);
      const node = messageNode("assistant", body,
        compact ? "ТАРС · сжатие сессии" : "ТАРС");
      if (compact) node.classList.add("compact");
      host.appendChild(node);
    }
  }
  flushTools();
}

/* Открытие чата: история из базы, затем шаги хода, который идёт прямо сейчас. */
async function openChat(host, composer, chatId) {
  // Черновик чата восстанавливается до истории: текст и плашки файлов
  // должны быть на месте сразу при возврате в чат или смене чата.
  if (composer && composer.loadDraft) await composer.loadDraft(chatId);
  await loadHistory(host, chatId);
  // Существующие файлы чата помечаем виденными молча, без карточек:
  // карточка обязана появляться только когда файл создан в этом ходе
  // или его явно попросили, а не под каждым следующим сообщением.
  if (chatId) {
    try {
      const data = await get(`/api/artifacts?chat_id=${chatId}&limit=20`);
      for (const item of data.artifacts || []) SEEN.add(item.id);
    } catch { /* список файлов не обязателен для открытия чата */ }
  }
  if (!hasMessages(host)) renderEmptyState(host, composer);
  refreshContext();
  renderRegenerate(host);
  if (liveStream && chatId) {
    const attached = await liveStream.attach();
    // Ход идёт: кнопка повторного ответа ждёт конца потока.
    if (attached) {
      regenerateBusy = true;
      renderRegenerate(host);
    }
  }
}

/* Контекст чата: кольцо с процентом и числами токенов. */
const CONTEXT_RADIUS = 15.5;
const CONTEXT_CIRCUMFERENCE = 2 * Math.PI * CONTEXT_RADIUS;
const CONTEXT_LIMIT_FALLBACK = 131072;

let contextData = null;
let contextChatId = null;

/* Русская сокращённая запись: 488 тыс. */
function contextThousands(value) {
  return `${Math.round((Number(value) || 0) / 1000)} тыс.`;
}

function contextNumber(value) {
  return (Number(value) || 0).toLocaleString("ru-RU");
}

/* Расход за чат: рубли из ответа сервера или события usage хода. */
function paintCost(data) {
  if (!data) return;
  const sum = qs(document.body, "#cost-sum");
  if (sum && data.cost_text) sum.textContent = data.cost_text;
  // Ненулевой расход подсвечиваем акцентом: платно заметно, нуль — нет.
  const button = qs(document.body, "#cost-button");
  if (button) button.classList.toggle("spent", Number(data.cost) > 0);
}

function paintContext(data, chatId) {
  contextData = data;
  if (chatId) contextChatId = chatId;
  const button = qs(document.body, "#ctx-button");
  if (!button) return;
  const used = Number(data.used) || 0;
  const limit = Number(data.context_limit) || CONTEXT_LIMIT_FALLBACK;
  const share = Math.max(0, Math.min(1, used / limit));
  const bar = qs(button, ".ctx-bar");
  if (bar) {
    bar.style.strokeDasharray = `${CONTEXT_CIRCUMFERENCE}`;
    bar.style.strokeDashoffset = `${CONTEXT_CIRCUMFERENCE * (1 - share)}`;
  }
  const num = qs(button, ".ctx-num");
  if (num) num.textContent = contextThousands(used);
  const pct = qs(button, ".ctx-pct");
  if (pct) pct.textContent = `${Number(data.percent) || 0}%`;
  button.title = `Контекст: ${contextNumber(used)} из ${contextNumber(limit)} токенов`;
  paintCost(data);
}

/* Индикатор не критичен: сетевой сбой оставляет прошлые числа. */
async function refreshContext(chatId) {
  if (!chatId) chatId = currentState && currentState.chatId;
  if (!chatId) return;
  try {
    const data = await get(`/api/chats/${chatId}/context`);
    paintContext(data, chatId);
  } catch (error) {
    /* Окно «Сессия» покажет ошибку, индикатор молчит. */
  }
}

async function openContextPanel() {
  const chatId = currentState && currentState.chatId;
  // Числа кэша принадлежат другому чату: берём свежие.
  if (chatId && contextChatId !== chatId) contextData = null;
  let data = contextData;
  if (!data) {
    try {
      data = await get(`/api/chats/${chatId}/context`);
    } catch (error) {
      showError(error, { step: "контекст чата" });
      return;
    }
  }
  // Флажок сжатия: настройка общая для программы, лежит в /api/settings.
  let autoCompact = true;
  try {
    const stored = await get("/api/settings");
    autoCompact = String((stored.settings || {}).auto_compact || "1") !== "0";
  } catch (error) {
    /* Сбой настроек не должен закрывать окно: флажок встаёт по умолчанию. */
  }
  paintContext(data, chatId);
  const row = (label, value) =>
    `<dt>${label}</dt><dd>${quoted(value)}</dd>`;
  const source = data.source === "usage"
    ? "данные провайдера"
    : "оценка по символам";
  const box = await modal(
    "Сессия",
    `<dl class="ctx-grid">
      ${row("Провайдер", data.provider || "—")}
      ${row("Модель", data.model_name || data.model_id || "—")}
      ${row("Лимит контекста", contextNumber(data.context_limit))}
      ${row("Использование", `${contextNumber(data.used)} · ${Number(data.percent) || 0}%`)}
      ${row("Входные токены", contextNumber(data.prompt_tokens))}
      ${row("Выходные токены", contextNumber(data.completion_tokens))}
      ${row("Токены рассуждения", contextNumber(data.reasoning_tokens))}
      ${row("Расход", `${data.cost_text || "0,00 ₽"} · входные и выходные токены × цена модели`)}
      ${row("Сообщений", contextNumber(data.messages))}
      ${row("Сессия создана", data.chat_created || "—")}
      ${row("Последняя активность", data.last_active || "—")}
      ${row("Источник чисел", source)}
    </dl>
    <label class="ctx-toggle" for="auto-compact">
      <input type="checkbox" id="auto-compact" ${autoCompact ? "checked" : ""}>
      Сжать сессию сама, когда заполнится (75%)
    </label>`
  );
  const toggle = qs(box, "#auto-compact");
  if (toggle) {
    toggle.onchange = async () => {
      try {
        await put("/api/settings", { auto_compact: toggle.checked ? "1" : "0" });
        info(toggle.checked
          ? "Сессия сжата сама при заполнении (75%)."
          : "Сжатие только вручную: команда /compact.");
      } catch (error) {
        showError(error, { step: "настройки сессии" });
      }
    };
  }
}

async function syncSettings(state) {
  const mode = qs(document.body, "#mode").value;
  const depth = qs(document.body, "#depth").value;
  try {
    await put(`/api/chats/${state.chatId}/mode`, { mode });
    await put(`/api/chats/${state.chatId}/depth`, { depth });
    const model = qs(document.body, "#model").value.trim();
    if (model) {
      await put(`/api/chats/${state.chatId}/model`, { model_id: model });
      await post("/api/models/select", { model_id: model });
    }
  } catch (error) {
    showError(error, { step: "настройки чата" });
  }
}

/* Последний выбранные режим и анализ: новый чат их наследует. */
let lastMode = "";
let lastDepth = "";

/* Подпись глубины размышлений текущего хода. Глубину выбирает программа
   (tars/depth_pick.py) и сообщает её событием «depth»:
   {"type": "depth", "depth": "deep", "reason": "разбор закупки",
   "auto": true}. */
const DEPTH_TITLES = { fast: "быстрый", deep: "глубокий" };

function depthNoteText(depth, reason, auto) {
  if (depth === "auto") {
    return "Размышления: авто — программа выберет по сообщению";
  }
  const title = DEPTH_TITLES[depth] || DEPTH_TITLES.fast;
  return `Размышления: ${title}${auto ? " (авто)" : ""}` +
    (reason ? ` — ${reason}` : "");
}

function paintDepthNote(depth, reason, auto) {
  const node = qs(document.body, "#depth-note");
  if (!node) return;
  const note = depthNoteText(depth, reason, auto);
  node.textContent = note;
  node.title = reason ? `Причина: ${reason}` : note;
  node.hidden = false;
}

function hideDepthNote() {
  const node = qs(document.body, "#depth-note");
  if (node) node.hidden = true;
}


export default async function render(screen, state) {
  currentState = state;
  // Страховка на повторный вход мимо события ухода: старый транспорт
  // гасим до первых запросов, чтобы соединения не голодали.
  stopLiveStream();
  const settings = await get("/api/settings").catch(() => ({ settings: {} }));
  // Экран ввода PIN может заменить этот экран, пока идут запросы.
  // Дальше рисовать нечего: элементы старого экрана уже не в документе.
  if (!screen.isConnected) return;
  const commands = await loadCommands();
  const chats = await ensureChat(state, true).catch((error) => {
    showError(error, { step: "чаты" });
    return [];
  });
  if (!screen.isConnected) return;

  screen.appendChild(el(`
    <section class="chat">
      <div class="chat-toolbar">
        <label class="muted" for="mode">Режим</label>
        <select id="mode" aria-label="Режим">
          <option value="do">Сделай</option>
          <option value="advise">Советуй</option>
        </select>
        <label class="muted" for="depth">Анализ</label>
        <select id="depth" aria-label="Глубина анализа">
          <option value="fast">Быстрый</option>
          <option value="deep">Глубокий</option>
          <option value="auto">Авто</option>
        </select>
        <span class="depth-note" id="depth-note" hidden></span>
        <span class="rule" aria-hidden="true"></span>
        <div class="spacer"></div>
        <button class="ctx" id="ctx-button" type="button"
          aria-label="Контекст чата" title="Контекст чата">
          <svg class="ctx-ring" viewBox="0 0 36 36" aria-hidden="true">
            <circle class="ctx-track" cx="18" cy="18" r="15.5"></circle>
            <circle class="ctx-bar" cx="18" cy="18" r="15.5"></circle>
          </svg>
          <span class="ctx-num">…</span>
          <span class="ctx-pct">…</span>
        </button>
        <button class="cost" id="cost-button" type="button"
          aria-label="Расход за этот чат" title="Расход за этот чат">
          <span class="cost-sum" id="cost-sum">0,00 ₽</span>
        </button>
        <div id="model-slot"></div>
        <select id="chat-select" aria-label="Чат"></select>
        <button id="new-chat">Новый чат</button>
        <button id="chat-manage">${icon("trash", "icon")}<span>Удалить чат</span></button>
<button id="chat-export" type="button" aria-label="Скачать переписку"
  title="Скачать переписку">${icon("download", "icon")}</button>
        <button id="chat-find" type="button" aria-label="Поиск по чатам"
          title="Поиск по чатам">${icon("search", "icon")}</button>
      </div>
      <div class="chat-search" id="chat-search" hidden>
        <div class="chat-search-row">
          ${icon("search", "icon sm")}
          <input id="chat-search-input" type="search" autocomplete="off"
            placeholder="Поиск по сообщениям всех чатов"
            aria-label="Поиск по сообщениям всех чатов">
          <span class="chat-search-count" id="chat-search-count" role="status"
            aria-live="polite"></span>
          <button id="chat-search-close" type="button" aria-label="Закрыть поиск">
            ${icon("close", "icon sm")}
          </button>
        </div>
        <div class="chat-search-results" id="chat-search-results" role="list"></div>
      </div>
      <div class="messages" id="messages"></div>
      <div class="composer-host" id="composer-host"></div>
    </section>`));

  // Режим и анализ: значения текущего чата. Без этого тулбар после любой
  // перерисовки показывает «Сделай/Быстрый» и затирает настройки чата.
  const currentChat = (chats || []).find(
    (item) => Number(item.id) === Number(state.chatId)) || null;
  const modeSelect = qs(screen, "#mode");
  const depthSelect = qs(screen, "#depth");
  lastMode = (currentChat && currentChat.mode) || "do";
  lastDepth = (currentChat && currentChat.depth) || "fast";
  const saveChatMode = async (kind, value) => {
    try {
      await put(`/api/chats/${state.chatId}/${kind}`, { [kind]: value });
    } catch (error) {
      showError(error, { step: "настройки чата" });
    }
  };
  if (modeSelect) {
    modeSelect.value = lastMode;
    modeSelect.onchange = () => {
      lastMode = modeSelect.value;
      saveChatMode("mode", modeSelect.value);
    };
  }
  if (depthSelect) {
    depthSelect.value = lastDepth;
    depthSelect.onchange = () => {
      lastDepth = depthSelect.value;
      saveChatMode("depth", depthSelect.value);
      // «Авто»: программе предстоит выбрать глубину по сообщению, об этом
      // и пишем. Ручной выбор хода такую подпись не получает.
      if (lastDepth === "auto") {
        paintDepthNote("auto", "", true);
      } else {
        hideDepthNote();
      }
    };
  }
  // Чат с анализом «Авто»: подпись видна до первого ходу.
  if (lastDepth === "auto") paintDepthNote("auto", "", true);
  state.applyChatMode = (chat) => {
    if (modeSelect) modeSelect.value = (chat && chat.mode) || "do";
    if (depthSelect) depthSelect.value = (chat && chat.depth) || "fast";
    if ((chat && chat.depth) === "auto") {
      paintDepthNote("auto", "", true);
    } else {
      hideDepthNote();
    }
  };

  const modelId = settings.settings.model_id || "";
  const models = await loadModelList();
  if (!screen.isConnected) return;
  let modelControl;
  if (models.length) {
    modelControl = el(`<select id="model" aria-label="Модель"></select>`);
    fillModelControl(modelControl, models, modelId);
  } else {
    modelControl = el(`<input id="model" size="34" aria-label="Модель"
      placeholder="модель">`);
    modelControl.value = modelId;
  }
  const modelSlot = qs(screen, "#model-slot");
  // Экран могли заменить (новый маршрут или PIN), пока шёл запрос.
  if (modelSlot) {
    modelSlot.replaceWith(modelControl);
  }
  // Выбор модели сохраняется сразу: без этого поле сбрасывалось обратно.
  modelControl.onchange = async () => {
    const value = modelControl.value.trim();
    if (!value) return;
    try {
      await post("/api/models/select", { model_id: value });
      info("Модель переключена.");
    } catch (error) {
      showError(error, { step: "модель" });
    }
  };

  // Индикатор контекста открывает окно со статистикой сессии.
  qs(screen, "#ctx-button").onclick = () => openContextPanel();
  // Кнопка расхода открывает то же окно: там строки цен и пояснение.
  const costButton = qs(screen, "#cost-button");
  if (costButton) costButton.onclick = () => openContextPanel();

  fillSelect(chats, state.chatId);
  qs(screen, "#chat-select").onchange = async (event) => {
    state.chatId = Number(event.target.value);
    await openChat(host, composer, state.chatId);
    if (state.applyChatMode) {
      const next = (chats || []).find(
        (item) => Number(item.id) === Number(state.chatId)) || null;
      state.applyChatMode(next);
    }
  };

  const host = qs(screen, "#messages");
  messagesHost = host;
  const composerHost = qs(screen, "#composer-host");

  const streamHandlers = {
    preview: (item) => window.open(item.preview, "_blank"),
    open: (item) => window.open(item.download, "_blank"),
  };
  const stream = createStream({
    host,
    state,
    artifacts: () => artifactCards(host, state.chatId, SEEN, streamHandlers),
    onError: (error) => showError(error, { step: "ответ агента" }),
    onDone: () => {
      composer.setStreaming(false);
      regenerateBusy = false;
      renderRegenerate(host);
      refreshContext();
    },
    onUsage: (event) => {
      // Событие usage несёт стоимость хода: рубли показываем сразу.
      paintCost(event);
      refreshContext();
    },
    handlers: streamHandlers,
    seenText: HISTORY,
    setBusy: (value) => composer.setStreaming(value),
    // Глубина размышлений этого ходу: подпись в панели управления.
    onDepth: (event) => paintDepthNote(event.depth, event.reason, event.auto),
    // Команда /model ответила кнопками: после выбора поле модели обновляем.
    onModel: (modelId) => {
      const control = qs(document.body, "#model");
      if (!control || !modelId) return;
      if (control.tagName === "SELECT") {
        const has = [...control.options].some((option) => option.value === modelId);
        if (!has) {
          const option = document.createElement("option");
          option.value = modelId;
          option.textContent = modelId;
          control.appendChild(option);
        }
        control.value = modelId;
        return;
      }
      control.value = modelId;
    },
  });
  liveStream = stream;

  const composer = createComposer({
    host: composerHost,
    state,
    commands,
    onSend: (text, files) => sendMessage(text, files),
    onStop: () => {
      stream.stop();
      composer.setStreaming(false);
      regenerateBusy = false;
      renderRegenerate(host);
      post("/api/chat/stop", { chat_id: state.chatId }).catch(() => {});
      info("Остановил. Ответ не дописан.");
    },
  });
  composerRef = composer;

  await openChat(host, composer, state.chatId);

  // Числа контекста обновляются сами, пока экран чата открыт.
  const contextTick = window.setInterval(() => {
    if (document.hidden) return;
    const button = qs(screen, "#ctx-button");
    if (!button || !button.isConnected) {
      window.clearInterval(contextTick);
      return;
    }
    refreshContext();
  }, 30000);

  // Высота поля ввода в переменной: тосты поднимаются выше и не перекрывают кнопки.
  const composerNode = composerHost.firstElementChild;
  const measureComposer = () => {
    const height = composerNode ? composerNode.offsetHeight : 0;
    document.documentElement.style.setProperty("--composer-h", `${height}px`);
  };
  measureComposer();
  if (composerNode && "ResizeObserver" in window) {
    new ResizeObserver(measureComposer).observe(composerNode);
  }

  qs(screen, "#new-chat").onclick = async () => {
    const created = await post("/api/chats", {
    title: "Новый чат",
    ...(lastMode ? { mode: lastMode } : {}),
    ...(lastDepth ? { depth: lastDepth } : {}),
  });
    state.chatId = created.chat.id;
    const list = await loadChats();
    fillSelect(list, state.chatId);
    await openChat(host, composer, state.chatId);
  };

  qs(screen, "#chat-manage").onclick = () => manageChat(state, host, composer);
  qs(screen, "#chat-export").onclick = () => exportChatModal(state, host, composer);

  // ---- Поиск по сообщениям всех чатов ----
  const searchPanel = qs(screen, "#chat-search");
  const searchInput = qs(screen, "#chat-search-input");
  const searchCount = qs(screen, "#chat-search-count");
  const searchResults = qs(screen, "#chat-search-results");
  let searchTimer = 0;
  let searchQuery = "";

  /* Время из базы вида «2026-12-04 09:15» показываем как «04.12.2026 09:15». */
  function searchTime(value) {
    const raw = String(value || "");
    if (raw.length < 16) return "";
    return `${raw.slice(8, 10)}.${raw.slice(5, 7)}.${raw.slice(0, 4)} ` +
      raw.slice(11, 16);
  }

  function searchRole(role) {
    if (role === "user") return "Вы";
    if (role === "chat") return "Чат";
    return "ТАРС";
  }

  function searchRow(item) {
    const row = el(`<button class="search-row" type="button" role="listitem"></button>`);
    const head = el(`<span class="search-head"><span class="search-chat"></span>
      <span class="search-time"></span></span>`);
    head.querySelector(".search-chat").append(
      text(item.chat_title || `Чат ${item.chat_id}`));
    head.querySelector(".search-time").append(text(searchTime(item.created_at)));
    const body = el(`<span class="search-snippet"></span>`);
    // Строка поиска приходит из базы: адреса в ней делаем ссылками.
    body.append(richText(item.snippet || ""));
    const role = el(`<span class="search-role"></span>`);
    role.append(text(searchRole(item.role)));
    row.append(head, body, role);
    row.onclick = () => openSearchResult(item);
    return row;
  }

  function closeSearch() {
    if (searchTimer) window.clearTimeout(searchTimer);
    searchTimer = 0;
    searchQuery = "";
    searchPanel.hidden = true;
    searchInput.value = "";
    searchCount.textContent = "";
    clear(searchResults);
  }

  async function runSearch(query) {
    searchQuery = query;
    clear(searchResults);
    if (!query) {
      searchCount.textContent = "";
      return;
    }
    let data = null;
    try {
      data = await get(`/api/search?q=${encodeURIComponent(query)}&limit=30`);
    } catch (error) {
      searchCount.textContent = "Поиск не получился.";
      return;
    }
    const items = data.results || [];
    if (!items.length) {
      searchCount.textContent = "Найдено: 0";
      searchResults.appendChild(el(`<p class="search-empty">Ничего не найдено.</p>`));
      return;
    }
    searchCount.textContent = `Найдено: ${items.length}`;
    for (const item of items) searchResults.appendChild(searchRow(item));
  }

  /* Переход к результату: чат открывается тем же путём, что и список чатов. */
  async function openSearchResult(item) {
    const chatId = Number(item.chat_id);
    const query = searchQuery;
    closeSearch();
    if (!chatId) return;
    const select = qs(screen, "#chat-select");
    let known = false;
    for (const option of [...select.options]) {
      if (Number(option.value) === chatId) known = true;
    }
    if (!known) {
      const list = await loadChats();
      fillSelect(list, chatId);
    } else {
      select.value = String(chatId);
    }
    state.chatId = chatId;
    await openChat(host, composer, chatId);
    highlightMessage(item, query);
  }

  /* Найденное сообщение получает подсветку на пару секунд. */
  function highlightMessage(item, query) {
    const nodes = [...host.querySelectorAll(".msg")];
    const wanted = String(item.content || "");
    let target = null;
    if (wanted) {
      target = nodes.find((node) => {
        const body = node.querySelector(".content");
        if (!body) return false;
        // Текст на экране прошёл разбор markdown: сверяем и сырой вид тоже.
        return body.textContent === wanted ||
          body.textContent === plainText(wanted);
      }) || null;
    }
    if (!target && query) {
      const needle = query.casefold();
      target = nodes.find((node) =>
        node.textContent.casefold().includes(needle)) || null;
    }
    if (!target) return;
    target.scrollIntoView({ block: "center" });
    target.classList.add("hit");
    window.setTimeout(() => target.classList.remove("hit"), 2600);
  }

  searchInput.addEventListener("input", () => {
    if (searchTimer) window.clearTimeout(searchTimer);
    const query = searchInput.value.trim();
    searchTimer = window.setTimeout(() => runSearch(query), 180);
  });
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSearch();
  });
  qs(screen, "#chat-search-close").onclick = closeSearch;
  qs(screen, "#chat-find").onclick = () => {
    if (searchPanel.hidden) {
      searchPanel.hidden = false;
      searchInput.focus();
      const query = searchInput.value.trim();
      if (query) runSearch(query);
    } else {
      closeSearch();
    }
  };

  window.addEventListener("tars:fill", (event) => {
    composer.set(event.detail || "");
  });
  if (state.pendingAsk) {
    composer.set(state.pendingAsk);
    state.pendingAsk = "";
  }

  host.scrollTop = host.scrollHeight;
}
