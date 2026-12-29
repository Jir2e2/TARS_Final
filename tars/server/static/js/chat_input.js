/* Поле ввода чата: меню команд по «/», микрофон, вложения, отправка, стоп. */

import { el, qs, clear, info, showError, toast } from "./ui.js";
import { icon } from "./icons.js";
import { post, upload } from "./api.js";
import { saveText, loadText, saveFiles, loadFiles, clearDraft } from "./chat_draft.js";

const SLASH_COMMANDS = [
  { value: "/clear", hint: "очистить чат" },
  { value: "/compact", hint: "сжать длинную сессию" },
  { value: "/help", hint: "справка по командам" },
  { value: "/skills", hint: "навыки" },
  { value: "/model", hint: "сменить модель" },
  { value: "/keys", hint: "ключи доступа" },
  { value: "/connect", hint: "подключить провайдера" },
  { value: "/fast", hint: "быстрый анализ" },
  { value: "/deep", hint: "глубокий анализ" },
  { value: "/do", hint: "режим «Сделай»" },
  { value: "/advise", hint: "режим «Советуй»" },
  { value: "/tenders", hint: "как искать закупки" },
  { value: "/memory", hint: "правила памяти" },
  { value: "/backup", hint: "резервная копия" },
];

/* Свои команды из Настроек стоят в том же меню, что и встроенные. */
function slashItems(commands) {
  const own = (commands || []).map((item) => ({
    value: `/${item.name}`,
    hint: String(item.prompt || "").slice(0, 40),
  }));
  return SLASH_COMMANDS.concat(own);
}

/* Заменяет свою команду её текстом. Дополнительные слова после команды остаются.
   Встроенные команды уходят как есть: их выполняет программа. */
function resolveCommand(value, commands) {
  const match = /^\/([^\s]+)([\s\S]*)$/.exec(value.trim());
  if (!match) return value;
  const name = match[1];
  const rest = match[2].trim();
  if (SLASH_COMMANDS.some((item) => item.value === `/${name.toLowerCase()}`)) {
    return value;
  }
  const saved = (commands || []).find((item) =>
    String(item.name).toLowerCase() === name.toLowerCase());
  if (!saved) return value;
  const prompt = String(saved.prompt || "").trim();
  return rest ? `${prompt} ${rest}` : prompt;
}

const MAX_FILES = 10;
const MAX_TOTAL_BYTES = 50 * 1024 * 1024;

function sizeText(bytes) {
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} КБ`;
  return `${(bytes / 1048576).toFixed(1)} МБ`;
}

/* Адрес программы в браузере: в окне программы microphone может быть закрыт. */
function browserUrl() {
  const port = location.port || "8000";
  return `http://127.0.0.1:${port}/`;
}

export function createComposer({ host, state, onSend, onStop, commands }) {
  const node = el(`
    <div class="composer">
      <div class="attachments" data-attachments hidden></div>
      <div class="composer-wrap">
        <div class="suggest" data-suggest hidden></div>
        <div class="line">
          <button class="side" data-attach aria-label="Прикрепить файл">
            ${icon("plus", "icon")}
          </button>
          <textarea data-text rows="1" placeholder="Напишите запрос или /help"
            aria-label="Сообщение"></textarea>
          <button class="side" data-mic aria-label="Голосовой ввод">${icon("mic", "icon")}</button>
          <button class="primary send" data-send aria-label="Отправить">
            ${icon("send", "icon")}
          </button>
          <button class="side stop" data-stop aria-label="Остановить" hidden>
            ${icon("stop", "icon")}
          </button>
        </div>
      </div>
    </div>`);
  host.appendChild(node);

  const area = qs(node, "[data-text]");
  const suggest = qs(node, "[data-suggest]");
  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.hidden = true;
  node.appendChild(fileInput);

  qs(node, "[data-attach]").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    for (const file of fileInput.files) {
      addAttachment(file);
    }
    fileInput.value = "";
  };

  // Перетаскивание файлов в чат: панель подсвечивается, файлы
  // прикрепляются так же, как через кнопку «+».
  let dragDepth = 0;
  node.addEventListener("dragenter", (event) => {
    if (!event.dataTransfer?.types?.includes("Files")) return;
    dragDepth += 1;
    node.classList.add("drag-over");
  });
  node.addEventListener("dragover", (event) => {
    if (event.dataTransfer?.types?.includes("Files")) {
      event.preventDefault();
      node.classList.add("drag-over");
    }
  });
  node.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) node.classList.remove("drag-over");
  });
  node.addEventListener("drop", (event) => {
    const files = Array.from(event.dataTransfer?.files || []);
    if (!files.length) return;
    event.preventDefault();
    dragDepth = 0;
    node.classList.remove("drag-over");
    for (const file of files) addAttachment(file);
    if (files.length) info("Файлы прикреплены. Нажмите «Отправить».");
  });
  // Браузер не должен открывать файл вместо страницы при промахе мимо поля.
  const stopBrowserOpen = (event) => event.preventDefault();
  window.addEventListener("dragover", stopBrowserOpen);
  window.addEventListener("drop", stopBrowserOpen);

  // Вставка из буфера обмена (Ctrl+V): скриншот PrintScreen или
  // Win+Shift+S прикрепляется как вложение, а не вставляется ссылкой.
  let pastedCount = 0;
  area.addEventListener("paste", (event) => {
    const items = Array.from(event.clipboardData?.files || []);
    if (!items.length) return;
    event.preventDefault();
    for (const file of items) {
      let ready = file;
      if (!file.name || file.name === "blob") {
        pastedCount += 1;
        const ext = (file.type.split("/")[1] || "png").replace("jpeg", "jpg");
        ready = new File([file], `скриншот-${pastedCount}.${ext}`,
          { type: file.type });
      }
      addAttachment(ready);
    }
    info("Скриншот прикреплён. Нажмите «Отправить».");
  });

  let attached = [];

  function totalSize() {
    return attached.reduce((sum, item) => sum + item.size, 0);
  }

  function persistAttachments() {
    saveFiles(state.chatId, attached);
  }

  function addAttachment(file, persist = true) {
    if (attached.length >= MAX_FILES) {
      showError(new Error(`Можно прикрепить не больше ${MAX_FILES} файлов.`), {
        step: "вложения",
        hint: "Уберите лишние файлы кнопкой на чипе или отправьте их отдельным сообщением.",
      });
      return;
    }
    if (totalSize() + file.size > MAX_TOTAL_BYTES) {
      showError(
        new Error("Файлы занимают больше 50 МБ. Отправьте их частями."), {
          step: "вложения",
        }
      );
      return;
    }
    attached.push(file);
    const holder = qs(node, "[data-attachments]");
    const chip = el(`<span class="chip"><span class="name"></span></span>`);
    chip.querySelector(".name").append(document.createTextNode(
      `${file.name} (${sizeText(file.size)})`));
    const remove = el(`<button aria-label="Убрать вложение">${icon("close", "icon sm")}</button>`);
    remove.onclick = () => {
      attached = attached.filter((item) => item !== file);
      chip.remove();
      if (!holder.children.length) holder.hidden = true;
      persistAttachments();
    };
    chip.appendChild(remove);
    holder.appendChild(chip);
    holder.hidden = false;
    if (persist) persistAttachments();
  }

  function clearAttachments() {
    attached = [];
    const holder = qs(node, "[data-attachments]");
    clear(holder);
    holder.hidden = true;
  }

  function autoGrow() {
    area.style.height = "auto";
    area.style.height = Math.min(area.scrollHeight, 180) + "px";
  }
  area.addEventListener("input", () => {
    autoGrow();
    updateSuggest();
    saveText(state.chatId, area.value);
  });

  let items = [];
  let activeIndex = 0;

  function updateSuggest() {
    const value = area.value;
    const head = value.slice(0, area.selectionStart);
    const match = /(^|\s)\/([\wА-Яа-яЁё]*)$/.exec(head);
    if (!match) {
      closeSuggest();
      return;
    }
    const query = match[2].toLowerCase();
    const source = slashItems(commands);
    items = source.filter((item) =>
      item.value.toLowerCase().includes(query)).slice(0, 6);
    if (!items.length) {
      closeSuggest();
      return;
    }
    activeIndex = 0;
    clear(suggest);
    suggest.hidden = false;
    items.forEach((item, index) => {
      const row = el(`<div class="item"><span class="value"></span>
        <span class="hint"></span></div>`);
      row.querySelector(".value").append(document.createTextNode(item.value));
      row.querySelector(".hint").append(document.createTextNode(item.hint || ""));
      if (index === 0) row.classList.add("active");
      row.onclick = () => apply(index);
      suggest.appendChild(row);
    });
  }

  function apply(index) {
    const item = items[index];
    if (!item) return;
    const start = area.value.lastIndexOf(item.value[0], area.selectionStart - 1);
    if (start < 0) return;
    area.value = area.value.slice(0, start) + item.value + " " +
      area.value.slice(area.selectionStart);
    area.focus();
    closeSuggest();
    autoGrow();
  }

  function closeSuggest() {
    suggest.hidden = true;
    clear(suggest);
    items = [];
  }

  area.addEventListener("keydown", (event) => {
    if (!suggest.hidden && items.length) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        activeIndex = (activeIndex + 1) % items.length;
        markActive();
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        activeIndex = (activeIndex - 1 + items.length) % items.length;
        markActive();
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        event.preventDefault();
        apply(activeIndex);
        return;
      }
      if (event.key === "Escape") {
        closeSuggest();
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  });

  function markActive() {
    [...suggest.children].forEach((row, index) => {
      row.classList.toggle("active", index === activeIndex);
    });
  }

  function submit() {
    const text = area.value.trim();
    if (!text && !attached.length) return;
    const files = attached.slice();
    const payload = resolveCommand(text, commands);
    const chatId = state.chatId;
    clearAttachments();
    clearDraft(chatId);
    // Поле показывает текст запроса: видно, что уйдёт агенту вместо команды.
    area.value = payload;
    autoGrow();
    area.value = "";
    autoGrow();
    closeSuggest();
    onSend(payload, files);
  }

  qs(node, "[data-send]").onclick = submit;
  qs(node, "[data-stop]").onclick = () => onStop();

  let recognition = null;
  let recorder = null;
  let recordChunks = [];
  let voiceStream = null;
  let transcript = "";
  let interim = "";
  let voiceMode = "off";
  let voiceId = 0;
  let voiceTick = 0;
  let voiceGuard = 0;
  let voiceFrame = 0;
  let bars = [];
  // Запись идёт, пока пользователь не нажмёт «Стоп»: признак остановки ручной.
  let voiceStopping = false;
  let voiceStart = 0;
  // Запись завершается один раз: и от «onend», и по таймеру страховки.
  let voiceFinishId = 0;

  // Поток микрофона живёт всю запись: полоски берут настоящую громкость.
  let meterStream = null;
  let meterContext = null;
  let meterAnalyser = null;
  let meterData = null;
  let meterValue = 0;

  const VOICE_BARS = 40;
  const VOICE_MIN = 4;
  const VOICE_MAX = 30;
  const VOICE_STEP = 14.5;
  // Минимальная видимая высота: по молчащему микрофону полоски не гаснут.
  const VOICE_FLOOR = 0.07;
  const NO_SPEECH_TEXT = "Микрофон ничего не расслышал. Проверьте, что "
    + "микрофон разрешён, и нажмите «Стоп» ещё раз.";

  const voicePanel = el(`
    <div class="voice" data-voice hidden>
      <div class="voice-live" data-voice-live>
        <span class="voice-side">
          ${icon("mic", "icon")}
          <span class="voice-timer" data-voice-timer></span>
        </span>
        <div class="voice-bars" data-voice-bars aria-hidden="true"></div>
        <span class="voice-note" data-voice-note hidden>распознаю…</span>
        <span class="voice-buttons">
          <button class="voice-btn pill stop" data-voice-stop aria-label="Остановить запись">
            ${icon("stop", "icon")}<span class="voice-label">Стоп</span>
          </button>
          <button class="voice-btn pill danger" data-voice-cancel aria-label="Отменить запись">
            ${icon("close", "icon")}<span class="voice-label">Отмена</span>
          </button>
        </span>
      </div>
      <div class="voice-done" data-voice-done hidden>
        <div class="voice-result" data-voice-text></div>
        <span class="voice-buttons">
          <button class="voice-btn send" data-voice-send aria-label="Отправить текст">
            ${icon("send", "icon")}<span class="voice-label">Отправить</span>
          </button>
          <button class="voice-btn text" data-voice-drop aria-label="Отменить запись">
            Отмена
          </button>
        </span>
      </div>
    </div>`);
  node.appendChild(voicePanel);
  const voiceLine = qs(node, ".line");
  const micButton = qs(node, "[data-mic]");

  function voiceBox(selector) {
    return qs(voicePanel, selector);
  }

  function timeText(seconds) {
    const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
    const rest = String(seconds % 60).padStart(2, "0");
    return `${minutes}:${rest}`;
  }

  function showVoice(mode) {
    voiceMode = mode;
    const live = mode === "recording" || mode === "thinking";
    voicePanel.hidden = false;
    voiceLine.hidden = true;
    voiceBox("[data-voice-live]").hidden = !live;
    voiceBox("[data-voice-done]").hidden = mode !== "result";
    voiceBox("[data-voice-drop]").hidden = mode !== "result";
    voiceBox("[data-voice-bars]").hidden = mode !== "recording";
    voiceBox("[data-voice-note]").hidden = mode !== "thinking";
    voiceBox("[data-voice-stop]").hidden = mode !== "recording";
    voiceBox("[data-voice-send]").hidden = mode !== "result";
  }

  function hideVoice() {
    voiceMode = "off";
    voicePanel.hidden = true;
    voiceLine.hidden = false;
    stopTimer();
    stopBars();
    stopMeter();
  }

  function startTimer() {
    stopTimer();
    const started = Date.now();
    const box = voiceBox("[data-voice-timer]");
    box.textContent = timeText(0);
    voiceTick = setInterval(() => {
      box.textContent = timeText(Math.floor((Date.now() - started) / 1000));
    }, 1000);
  }

  function stopTimer() {
    if (voiceTick) clearInterval(voiceTick);
    voiceTick = 0;
  }

  function buildBars() {
    const host = voiceBox("[data-voice-bars]");
    clear(host);
    bars = [];
    for (let index = 0; index < VOICE_BARS; index += 1) {
      const bar = document.createElement("span");
      bar.style.backgroundPosition = `${-(index * VOICE_STEP)}px 0`;
      bar.style.height = `${VOICE_MIN}px`;
      host.appendChild(bar);
      bars.push(bar);
    }
  }

  /* Громкость с микрофона: RMS по времени, без спектра. */
  function meterLevel() {
    if (!meterAnalyser || !meterData) return 0;
    meterAnalyser.getByteTimeDomainData(meterData);
    let sum = 0;
    for (let index = 0; index < meterData.length; index += 1) {
      const value = (meterData[index] - 128) / 128;
      sum += value * value;
    }
    const rms = Math.sqrt(sum / meterData.length);
    return Math.min(1, rms * 4.5);
  }

  /* Атака быстрая, спад медленный: всплеск речи виден, тишина не дрожит. */
  function smoothLevel(target) {
    const step = target > meterValue ? 0.45 : 0.12;
    meterValue += (target - meterValue) * step;
    return meterValue;
  }

  function drawBars(now) {
    const time = now / 1000;
    const live = meterAnalyser !== null;
    const level = live
      ? VOICE_FLOOR + (1 - VOICE_FLOOR) * smoothLevel(meterLevel())
      : 0;
    for (let index = 0; index < bars.length; index += 1) {
      const bar = bars[index];
      let wave;
      if (live) {
        // Речь идёт в середину диапазона: центр громче краёв.
        const middle = 1 - Math.abs(index - (bars.length - 1) / 2)
          / ((bars.length - 1) / 2);
        const shake = 0.82 + 0.18 * Math.sin(time * 9 + index * 0.9);
        wave = Math.max(0, Math.min(1, level * (0.45 + 0.55 * middle) * shake));
      } else {
        // Микрофона нет: панель всё равно дышит, чтобы было видно запись.
        const phase = index * 0.37;
        wave = Math.min(1, Math.max(0, 0.55
          + 0.28 * Math.sin(time * 2.3 + phase)
          + 0.12 * Math.sin(time * 4.1 + phase * 1.7)
          + 0.05 * Math.sin(time * 7.7 + phase * 0.6)));
      }
      bar.style.height =
        `${Math.round(VOICE_MIN + (VOICE_MAX - VOICE_MIN) * wave)}px`;
    }
    voiceFrame = requestAnimationFrame(drawBars);
  }

  function startBars() {
    if (!bars.length) buildBars();
    if (!voiceFrame) voiceFrame = requestAnimationFrame(drawBars);
  }

  function stopBars() {
    if (voiceFrame) cancelAnimationFrame(voiceFrame);
    voiceFrame = 0;
  }

  /* Доступ к микрофону: браузер может отказать, тогда полоски остаются синусом. */
  async function startMeter(id) {
    const media = navigator.mediaDevices;
    if (!media || !media.getUserMedia) return;
    let stream = null;
    try {
      stream = await media.getUserMedia({ audio: true });
    } catch (error) {
      return;
    }
    // Запись могла закончиться, пока браузер спрашивал про микрофон.
    if (id !== voiceId) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    let context = null;
    try {
      context = new Context();
      const analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      context.createMediaStreamSource(stream).connect(analyser);
      if (id !== voiceId) {
        context.close();
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      meterStream = stream;
      meterContext = context;
      meterAnalyser = analyser;
      meterData = new Uint8Array(analyser.fftSize);
      meterValue = 0;
    } catch (error) {
      if (context) context.close().catch(() => {});
      stream.getTracks().forEach((track) => track.stop());
    }
  }

  function stopMeter() {
    meterAnalyser = null;
    meterData = null;
    meterValue = 0;
    if (meterContext) {
      meterContext.close().catch(() => {});
      meterContext = null;
    }
    if (meterStream) {
      meterStream.getTracks().forEach((track) => track.stop());
      meterStream = null;
    }
  }

  function renderResult() {
    const box = voiceBox("[data-voice-text]");
    clear(box);
    const main = el(`<div class="voice-main"></div>`);
    main.append(document.createTextNode(transcript));
    box.appendChild(main);
    if (interim) {
      const ghost = el(`<div class="voice-interim"></div>`);
      ghost.append(document.createTextNode(interim));
      box.appendChild(ghost);
    }
    box.scrollTop = box.scrollHeight;
  }

  function voiceText() {
    return `${transcript} ${interim}`.replace(/\s+/g, " ").trim();
  }

  function speechMessage(code) {
    if (code === "audio-capture") return "Микрофон не найден. Проверьте микрофон в системе.";
    if (code === "network") return "Нет связи со службой распознавания. Проверьте интернет.";
    return "Не получилось распознать речь в браузере.";
  }

  function dropSpeech() {
    if (!recognition) return;
    const item = recognition;
    recognition = null;
    item.onresult = null;
    item.onerror = null;
    item.onend = null;
    try {
      item.abort();
    } catch (error) {
      /* Браузер уже закрыл распознавание. */
    }
  }

  function releaseStream() {
    if (!voiceStream) return;
    voiceStream.getTracks().forEach((track) => track.stop());
    voiceStream = null;
  }

  function startSpeech(Speech, id) {
    voiceStart = Date.now();
    let item;
    try {
      item = new Speech();
    } catch (error) {
      startMedia(id);
      return;
    }
    recognition = item;
    item.lang = "ru-RU";
    item.interimResults = true;
    item.onresult = (event) => {
      if (id !== voiceId) return;
      let ghost = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const piece = event.results[index];
        if (piece.isFinal) {
          transcript = `${transcript} ${piece[0].transcript}`.trim();
        } else {
          ghost += piece[0].transcript;
        }
      }
      interim = ghost.trim();
      renderResult();
      if (voiceMode !== "off") showVoice(voiceMode);
    };
    item.onerror = (event) => {
      if (id !== voiceId) return;
      const code = String((event && event.error) || "");
      if (code === "aborted") return;
      dropSpeech();
      if (voiceMode === "off") return;
      // Панель остаётся открытой в режиме записи: человек говорит снова,
      // жмёт «Стоп» или набирает текст с клавиатуры.
      showVoice("recording");
      startBars();
      // Служба распознавания браузера недоступна (нет интернета, нет прав,
      // WebView2 без службы): переходим на запись звука с распознаванием
      // на сервере. Панель остаётся в режиме записи.
      const fallback = code === "not-allowed" || code === "service-not-allowed"
        || code === "network" || code === "audio-capture"
        || code === "language-not-supported";
      if (fallback) {
        const media = navigator.mediaDevices;
        if (media && media.getUserMedia && typeof MediaRecorder !== "undefined") {
          info("Браузер не распознаёт речь. Записываю голос и отправлю на "
            + "распознавание: нажмите «Стоп», когда договорите.");
          startMedia(id);
          return;
        }
        // Записать тоже нельзя: закрываем панель, пользователь набирает текст.
        cancelVoice();
        showError(new Error(speechMessage(code)), {
          step: "микрофон",
          hint: "Наберите текст с клавиатуры и отправьте.",
        });
        return;
      }
      if (code === "no-speech") {
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      showError(new Error(speechMessage(code)), {
        step: "микрофон",
        hint: "Введите текст с клавиатуры и повторите.",
      });
    };
    item.onend = () => {
      if (id !== voiceId) return;
      const stopped = voiceStopping || voiceMode !== "recording";
      // Слушаем дальше, только если распознавание прожило больше двух секунд:
      // иначе браузер закрывает его сразу и получился бы цикл перезапусков.
      const alive = Date.now() - voiceStart > 2000;
      recognition = null;
      if (stopped || !alive) {
        finishVoice(id);
        return;
      }
      // Распознавание закрылось само (тишина, сбой сети): слушаем дальше.
      startSpeech(item.constructor, id);
    };
    try {
      item.start();
    } catch (error) {
      dropSpeech();
      startMedia(id);
    }
  }

  function startMedia(id) {
    const media = navigator.mediaDevices;
    if (!media || !media.getUserMedia || typeof MediaRecorder === "undefined") {
      // Без микрофона панель остаётся открытой: текст можно набрать с клавиатуры.
      if (voiceMode !== "off") showVoice("recording");
      startBars();
      info("Браузер не отдаёт микрофон. Запись идёт без звука: "
        + "наберите текст с клавиатуры или нажмите «Отмена». "
        + "Голос работает в браузере: " + browserUrl() + " (кнопка «Открыть в браузере» на экране «Диагностика»).");
      return;
    }
    media.getUserMedia({ audio: true }).then((stream) => {
      if (id !== voiceId) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      voiceStream = stream;
      const kinds = ["audio/webm", "audio/ogg", "audio/mp4"];
      const kind = kinds.find((item) => MediaRecorder.isTypeSupported(item)) || "";
      try {
        recorder = kind
          ? new MediaRecorder(stream, { mimeType: kind })
          : new MediaRecorder(stream);
      } catch (error) {
        releaseStream();
        if (voiceMode !== "off") showVoice("recording");
        startBars();
        showError(error, {
          step: "микрофон",
          hint: "Введите текст с клавиатуры.",
        });
        return;
      }
      recordChunks = [];
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) recordChunks.push(event.data);
      };
      recorder.onstop = () => sendAudio(id);
      recorder.start();
    }).catch(() => {
      if (id !== voiceId) return;
      // Нет доступа к микрофону: панель продолжает жить на синусе.
      if (voiceMode !== "off") showVoice("recording");
      startBars();
      info("Микрофон недоступен. Запись идёт без звука: разрешите доступ "
        + "к микрофону и нажмите микрофон снова или введите текст с клавиатуры. "
        + "Голос работает в браузере: " + browserUrl() + ".");
    });
  }

  async function sendAudio(id) {
    const kind = (recorder && recorder.mimeType) || "audio/webm";
    const blob = new Blob(recordChunks, { type: kind });
    recordChunks = [];
    releaseStream();
    recorder = null;
    if (id !== voiceId || !blob.size) {
      if (id === voiceId) {
        showVoice("recording");
        startBars();
        startTimer();
        toast("Запись не получилась. Нажмите «Стоп» ещё раз.", "warn");
      }
      return;
    }
    showVoice("thinking");
    const form = new FormData();
    form.append("file", blob, `voice.${kind.split("/")[1] || "webm"}`);
    try {
      const answer = await upload("/api/transcribe", form);
      if (id !== voiceId) return;
      transcript = String((answer && answer.text) || "").trim();
      interim = "";
      renderResult();
      if (!transcript) {
        showVoice("recording");
        startBars();
        startTimer();
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      showVoice("result");
    } catch (error) {
      if (id !== voiceId) return;
      showVoice("recording");
      startBars();
      showError(error, {
        step: "распознавание речи",
        hint: "Скажите фразу короче или введите текст с клавиатуры.",
      });
    }
  }

  function finishVoice(id) {
    if (id !== voiceId || voiceFinishId === id) return;
    voiceFinishId = id;
    stopBars();
    stopTimer();
    if (voiceGuard) clearTimeout(voiceGuard);
    voiceGuard = 0;
    voiceStopping = false;
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    const text = voiceText();
    voiceFinishId = 0;
    if (!text) {
      // Запись ещё идёт: слушаем дальше до «Стоп».
      if (recognition || recorder) {
        showVoice("recording");
        startBars();
        startTimer();
        toast(NO_SPEECH_TEXT, "error");
        return;
      }
      // Ничего не записывается: панель закрывается, иначе кнопки залипают.
      cancelVoice();
      toast(NO_SPEECH_TEXT, "error");
      return;
    }
    showVoice("result");
  }

  function cancelVoice() {
    voiceId += 1;
    voiceStopping = false;
    dropSpeech();
    if (recorder && recorder.state === "recording") {
      recorder.onstop = null;
      recorder.stop();
    }
    releaseStream();
    recorder = null;
    recordChunks = [];
    transcript = "";
    interim = "";
    if (voiceGuard) clearTimeout(voiceGuard);
    voiceGuard = 0;
    hideVoice();
    closeSuggest();
  }

  micButton.onclick = () => {
    if (!voicePanel.hidden) {
      cancelVoice();
      return;
    }
    voiceId += 1;
    const id = voiceId;
    voiceStopping = false;
    transcript = "";
    interim = "";
    buildBars();
    renderResult();
    showVoice("recording");
    startTimer();
    startBars();
    // Полоски сразу идут по синусу, а как откроют микрофон, переходят на громкость.
    startMeter(id);
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (Speech) {
      startSpeech(Speech, id);
      return;
    }
    startMedia(id);
  };

  voiceBox("[data-voice-stop]").onclick = () => {
    const id = voiceId;
    voiceStopping = true;
    stopTimer();
    stopBars();
    if (recognition) {
      recognition.stop();
      voiceGuard = setTimeout(() => finishVoice(id), 2500);
      return;
    }
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    finishVoice(id);
  };

  voiceBox("[data-voice-cancel]").onclick = () => cancelVoice();
  voiceBox("[data-voice-drop]").onclick = () => cancelVoice();

  voiceBox("[data-voice-send]").onclick = () => {
    const text = voiceText();
    cancelVoice();
    applyValue(text);
  };

  function applyValue(value) {
    area.value = value;
    autoGrow();
    area.focus();
    saveText(state.chatId, area.value);
  }

  /* Возврат в чат или переключение чата: поднимаем его черновик. */
  async function loadDraft(chatId) {
    area.value = loadText(chatId);
    autoGrow();
    closeSuggest();
    clearAttachments();
    const files = await loadFiles(chatId);
    for (const file of files) addAttachment(file, false);
  }

  return {
    node,
    value: () => area.value,
    set: applyValue,
    setStreaming: (running) => {
      // Пока идёт поток вместо «Отправить» показываем «Остановить».
      const send = qs(node, "[data-send]");
      const stop = qs(node, "[data-stop]");
      if (stop) stop.hidden = !running;
      if (send) send.hidden = running;
    },
    focus: () => area.focus(),
    attachments: () => attached.slice(),
    clearAttachments,
    loadDraft,
  };
}

export { post };