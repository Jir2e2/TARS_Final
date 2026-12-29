/* Поток событий чата: разбор SSE и передача шагов в интерфейс. */

import { post } from "./api.js";
import { addLiveLine, errorNode,
  thinkBlock, messageNode } from "./chat_cards.js";
import { plainText, richText } from "./text.js";

function parseFrame(frame) {
  const lines = frame.split("\n");
  let payload = "";
  for (const line of lines) {
    if (line.startsWith("data:")) {
      payload += line.slice(5).trim();
    }
  }
  if (!payload) return null;
  try {
    return JSON.parse(payload);
  } catch (error) {
    return null;
  }
}

export function createStream({ host, state, onDone, onError, artifacts, handlers,
  seenText, setBusy, onUsage, onModel, onDepth }) {
  let controller = null;
  let follow = null;
  let buffer = "";
  let answer = "";
  let live = null;
  let think = null;
  // Живой пузырь ответа: текст дописывается по ходу потока одним узлом.
  let streamNode = null;
  // Append-only куски живого текста и размышлений: один текстовый узел
  // растёт через appendData, а не пересобирается на каждый токен.
  let streamTextNode = null;
  let thinkTextNode = null;
  let streamTimer = null;
  let scrollQueued = false;
  // Тексты ответов, которые уже лежат в истории чата: по ним помечаем повтор.
  const shown = seenText || new Set();
  // Чат, в котором начали ход, и признак «события идут из журнала»: после
  // перехода в другой чат события чужого хода не рисуем, иначе ответ одного
  // чата появляется в чужом. Журнал забирает attach(), когда чат открыт.
  let runChatId = null;
  let replay = false;

  function ensureLive() {
    if (live && live.isConnected) return live;
    return ensureBlock("Шаги агента", "live");
  }

  // Одна тихая строка «Шаги агента: N»: число строк внутри свода.
  function refreshLiveSummary() {
    if (!live) return;
    const summary = live.querySelector("summary");
    const lines = live.querySelector(".lines");
    if (!summary || !lines) return;
    const count = lines.querySelectorAll(".line").length;
    summary.textContent = `Шаги агента: ${count}`;
  }

  function ensureBlock(title, kind) {
    // Узел мог уйти с экрана: чат перерисовался, пока шёл ход. Дописывать в
    // отцепленный узел нельзя — текст там не виден, поэтому рисуем заново.
    if (kind === "live" && live && live.isConnected) return live;
    if (kind === "think" && think && think.isConnected) return think;
    const node = document.createElement("details");
    node.className = `msg ${kind}`;
    const summary = document.createElement("summary");
    summary.textContent = title;
    const lines = document.createElement("div");
    lines.className = kind === "think" ? "content" : "lines";
    node.appendChild(summary);
    node.appendChild(lines);
    // Размышления идут раньше шагов: агент сначала думает, потом действует.
    if (kind === "think" && live && live.isConnected) {
      host.insertBefore(node, live);
    } else {
      host.appendChild(node);
    }
    // Свод шагов свёрнут: пользователь раскрывает его сам.
    if (kind === "live") {
      live = node;
      node.removeAttribute("open");
      summary.textContent = `${title}: 0`;
    } else {
      think = node;
    }
    return node;
  }

function step(event) {
    const block = ensureLive();
    addLiveLine(block, `Шаг ${event.step} · ${
      event.mode === "advise" ? "Советуй" : "Сделай"}`);
    refreshLiveSummary();
  }

  // Последняя нарисованная строка свода: с ней сверяем дубликаты вызовов.
  function lastLine(block) {
    const host = block.querySelector(".lines");
    if (!host) return "";
    const items = host.querySelectorAll(".line");
    return items.length ? items[items.length - 1].textContent : "";
  }

  function tool(event) {
    const block = ensureLive();
    const args = event.args ? Object.keys(event.args).join(", ") : "";
    const line = `Инструмент ${event.name}` +
      `${args ? ` (${args})` : ""} · ${event.status || "готово"}`;
    // Одинаковый упавший вызов показываем одной строкой: повтор с тем же
    // инструментом, аргументами и статусом ошибки второй строки не даёт.
    if ((event.status || "") === "error" && lastLine(block) === line) return;
    addLiveLine(block, line, "tool");
    // Вывод инструмента — отдельной строкой свода: видно, что вернула программа.
    const output = String(event.output || "").trim();
if (output) {
      const short = output.length > 400 ? `${output.slice(0, 400)}…` : output;
      addLiveLine(block, short.split("\n").slice(0, 4).join(" "), "out");
    }
    refreshLiveSummary();
  }

  // Поток размышлений: блок «Размышления агента» растёт по ходу ответа.
  function reasoningStream(event) {
    const piece = String(event.text || "");
    if (!piece) return;
    const block = ensureBlock("Размышления агента", "think");
    const content = block.querySelector(".content");
    if (content) {
      if (!thinkTextNode || thinkTextNode.parentNode !== content) {
        thinkTextNode = document.createTextNode(piece);
        content.appendChild(thinkTextNode);
      } else {
        thinkTextNode.appendData(piece);
      }
    }
    scroll();
  }

// Сессия сжалась сама: тихая строка, ход продолжается без вопросов.
  function compact(event) {
    const line = event.text ||
      `Сессия сжата сама: было ${event.before || 0}, стало ${event.after || 0}.`;
    addLiveLine(ensureLive(), line, "compact");
    refreshLiveSummary();
  }

  function reasoning(event) {
    const block = ensureBlock("Размышления агента", "think");
    const content = block.querySelector(".content");
    thinkTextNode = null;
    if (content) content.replaceChildren(richText(event.text || ""));
  }

// Вопрос агенту: без карточки. Агент обычным сообщением спрашивает
  // и перечисляет варианты, следующее сообщение человека уходит ответом хода.
  let waitingQuestion = false;
  let waitingModel = false;
  function question(event) {
    detachFollow();
    const model = event.action === "model";
    const options = (event.options || [])
      .map((item) => item.label || item.value || "")
      .filter(Boolean);
    const optsText = options.length ? `\nВарианты: ${options.join(", ")}.` : "";
    host.appendChild(messageNode("assistant",
      `${event.question || "Что нужно?"}` + optsText +
      " Напишите вариант следующим сообщением в чат.", "ТАРС"));
    if (model) {
      waitingModel = true;
    } else {
      waitingQuestion = true;
    }
    scroll();
  }

  async function answerQuestion(value) {
    waitingQuestion = false;
    await post("/api/chat/answer", {
      chat_id: state.chatId,
      value: String(value || ""),
      kind: "question",
    });
    attach();
  }

  async function answerModel(value) {
    waitingModel = false;
    const modelId = String(value || "").trim();
    await post("/api/models/select", { model_id: modelId });
    if (onModel) onModel(modelId);
  }

// Ключ доступа: без карточки. Агент обычным сообщением просит
  // значение, а следующее сообщение человека уходит ответом хода.
  let waitingSecret = false;
  function secret(event) {
    detachFollow();
    waitingSecret = true;
    const reason = event.reason || event.question ||
      "Вставьте ключ: он сохранится в зашифрованном виде.";
    host.appendChild(messageNode("assistant",
      `Нужен ключ доступа (${event.secret || "ключ"}). ${reason} ` +
      "Напишите значение следующим сообщением в чат.", "ТАРС"));
    scroll();
  }

  async function answerSecret(value) {
    waitingSecret = false;
    await post("/api/chat/answer", {
      chat_id: state.chatId,
      value: String(value || ""),
      kind: "secret",
    });
    attach();
  }

  function message(event) {
    cancelStreamFlush();
    answer = "";
    if (event.reasoning) {
      reasoning({ text: event.reasoning });
    }
    const body = event.content || "";
    // Поток уже показывал текст и пузырь ещё на экране: дополняем тот же
    // узел, второй не рисуем. Узел ушёл с экрана — рисуем сообщение заново.
    const bubble = streamNode && streamNode.isConnected ? streamNode : null;
    streamNode = null;
    if (bubble) {
      const content = bubble.querySelector(".content");
      // Ссылки в финальном тексте тоже кликабельны: разбираем адреса на ходу.
      if (content) content.replaceChildren(richText(body));
      return;
    }
    appendAnswer(body);
  }

  /* Ответ хода: показываем всегда. Одинаковый текст в истории или повторный
     ответ события не повод скрывать сообщение — такое сообщение помечаем
     как повтор, но не удаляем и не скрываем. */
  function appendAnswer(body) {
    const clean = plainText(body);
    const seenBefore = shown.has(clean) ||
      [...host.querySelectorAll(".msg.agent .content")]
        .some((node) => node.textContent === clean);
    shown.add(clean);
    host.appendChild(messageNode("assistant", body,
      seenBefore ? "ТАРС · повтор" : "ТАРС"));
  }

  function cancelStreamFlush() {
    if (streamTimer) {
      clearTimeout(streamTimer);
      streamTimer = null;
    }
    streamTextNode = null;
  }

  // Живой текст растёт одним текстовым узлом; richText со ссылками
  // пересобирается не на каждый токен, а раз в 100 мс по таймеру ниже.
  // Полная пересборка на каждый чанк давала квадратичный рост работы.
  function flushStreamRich() {
    streamTimer = null;
    streamTextNode = null;
    if (!streamNode || !streamNode.isConnected) return;
    const content = streamNode.querySelector(".content");
    if (content) content.replaceChildren(richText(answer));
  }

  function updateStream(piece) {
    // Пузырь ушёл с экрана (чат перерисовался): текст ответа собираем заново,
    // иначе он дописывается в узел, которого не видно.
    let created = false;
    if (!streamNode || !streamNode.isConnected) {
      streamTextNode = null;
      streamNode = messageNode("assistant", "", "ТАРС");
      host.appendChild(streamNode);
      created = true;
    }
    const content = streamNode.querySelector(".content");
    if (content) {
      const text = piece !== undefined ? piece : "";
      if (!streamTextNode || streamTextNode.parentNode !== content) {
        // Новый пузырь: одним узлом кладём весь накопленный текст сразу,
        // иначе первый кусок продублируется поверх созданного пузыря.
        streamTextNode = document.createTextNode(created ? answer : text);
        content.appendChild(streamTextNode);
      } else if (text) {
        streamTextNode.appendData(text);
      }
      if (!streamTimer) {
        streamTimer = setTimeout(flushStreamRich, 100);
      }
    }
    scroll();
  }

  function scroll() {
    // Прокрутка на каждый чанк дёргает layout: не чаще одного кадра.
    if (scrollQueued) return;
    scrollQueued = true;
    const run = () => {
      scrollQueued = false;
      const box = host.closest(".messages") || host;
      box.scrollTop = box.scrollHeight;
    };
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(run);
    } else {
      setTimeout(run, 50);
    }
  }

  function finish() {
    controller = null;
    replay = false;
    detachFollow();
    if (streamTimer) {
      clearTimeout(streamTimer);
      streamTimer = null;
      flushStreamRich();
    }
    if (onDone) onDone();
  }

  // Возврат на экран чата: снимаем шаги идущего хода с журнала сервера.
  function detachFollow() {
    if (follow) {
      follow.abort();
      follow = null;
    }
  }

  /* Нарисованный ход убираем с экрана: журнал переигрываем с начала, иначе
     шаги и текст ответа дублируются. */
  function resetRunView() {
    cancelStreamFlush();
    thinkTextNode = null;
    if (streamNode && streamNode.isConnected) streamNode.remove();
    if (live && live.isConnected) live.remove();
    if (think && think.isConnected) think.remove();
    streamNode = null;
    live = null;
    think = null;
    answer = "";
  }

  /* Связь оборвалась посреди хода: на сервере агент работает дальше, поэтому
     ответ забираем из журнала. Без этого конец сообщения не появится вовсе.
     Возвращает true, если журнал забрали, и false, если ход уже кончился. */
  async function recover() {
    let active = false;
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/runs?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
        });
      active = Boolean((await response.json()).active);
    } catch (error) {
      active = false;
    }
    if (!active) return false;
    resetRunView();
    if (setBusy) setBusy(true);
    await attach();
    return true;
  }

  async function attach() {
    detachFollow();
    replay = true;
    // Узел ответа и свод шагов могли уйти с экрана вместе с прошлым чатом:
    // сбрасываем их, иначе журнал хода дописывается в невидимые узлы.
    if (!streamNode || !streamNode.isConnected) {
      streamNode = null;
      answer = "";
    }
    live = live && live.isConnected ? live : null;
    think = think && think.isConnected ? think : null;
    let status = { active: false, done: true };
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/runs?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
        });
      status = await response.json();
    } catch (error) {
      return false;
    }
    if (!status.active) {
      replay = false;
      return false;
    }
    // Поле ввода в режиме «агент работает»: доступна только кнопка «Стоп».
    if (setBusy) setBusy(true);
    controller = null;
    follow = new AbortController();
    try {
      const token = localStorage.getItem("tars_token") || "";
      const response = await fetch(
        `/api/chat/events?chat_id=${state.chatId}`, {
          headers: { "X-TARS-Token": token },
          credentials: "same-origin",
          signal: follow.signal,
        });
      if (!response.ok || !response.body) {
        finish();
        return true;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop();
        for (const frame of frames) {
          const event = parseFrame(frame);
          if (!event) continue;
          if (event.type === "done") {
            detachFollow();
            await artifacts();
            finish();
            return true;
          }
          handle(event);
        }
      }
      await artifacts();
      finish();
    } catch (error) {
      if (error.name !== "AbortError") finish();
    }
    return true;
  }

async function read(path, payload) {
    const token = localStorage.getItem("tars_token") || "";
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-TARS-Token": token,
      },
      body: payload,
      signal: controller.signal,
      credentials: "same-origin",
    });
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.message || "Программа не смогла ответить.");
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop();
      for (const frame of frames) {
        const event = parseFrame(frame);
        if (!event) continue;
        handle(event);
      }
    }
    await artifacts();
    finish();
  }

  function handle(event) {
    // Ушли в другой чат посреди хода: события чужого хода не рисуем.
    if (!replay && runChatId !== null && state.chatId !== runChatId) return;
    switch (event.type) {
      case "step": step(event); break;
      case "tool": tool(event); break;
case "compact": compact(event); break;
      case "reasoning_full": reasoning(event); break;
      case "delta": answer += event.text || ""; updateStream(event.text || ""); break;
      case "reasoning": reasoningStream(event); break;
case "question": question(event); break;
      case "secret": secret(event); break;
      case "waiting": host.appendChild(messageNode("assistant",
        "Жду вашего ответа.", "ТАРС")); break;
      case "message": message(event); break;
      // Глубина размышлений хода: {"depth": "deep", "reason": "...",
      // "auto": true}. Подпись в панели управления обновляется сразу.
      case "depth": if (onDepth) onDepth(event); break;
      // Токены хода: индикатор контекста обновляется сразу, без запроса к базе.
      case "usage": if (onUsage) onUsage(event); break;
      case "rule": addLiveLine(ensureLive(), event.text); refreshLiveSummary(); break;
      case "error": host.appendChild(errorNode(event.message)); break;
      default: break;
    }
    scroll();
  }

  return {
    start(text, payload = {}) {
      controller = new AbortController();
      cancelStreamFlush();
      thinkTextNode = null;
      answer = "";
      streamNode = null;
      runChatId = state.chatId;
      replay = false;
      const body = JSON.stringify({ chat_id: state.chatId, text, ...payload });
      read("/api/chat/stream", body).catch((error) => {
        if (error.name === "AbortError") {
          finish();
          return;
        }
        // Поток оборвался: на сервере ход живёт дальше, поэтому ответ
        // забираем из журнала. Ошибку показываем, только если ход кончился.
        recover().then((recovered) => {
          if (recovered) return;
          if (onError) onError(error);
          host.appendChild(errorNode(
            error.message || "Не получилось получить ответ."));
          finish();
        }).catch(() => finish());
      });
    },
    stop() {
      if (controller) controller.abort();
      detachFollow();
    },
attach,
    shown,
    get waitingSecret() { return waitingSecret; },
    get waitingQuestion() { return waitingQuestion; },
    get waitingModel() { return waitingModel; },
    answerSecret,
    answerQuestion,
    answerModel,
  };
}

export { post };