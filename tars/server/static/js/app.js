/* Каркас программы: маршруты экранов, PIN-экран, онбординг, статус связи. */

import { get, post, onNeedPin } from "./api.js";
import { el, qs, clear, showError, markNav, closeModal } from "./ui.js";

const state = {
  health: null,
  onboardingDone: true,
  chatId: null,
  currentRoute: "chat",
};

// Счётчик отрисовок защищает незавершённый экран: пока маршрут
// рисуется, другой маршрут его не подменяет и PIN-экран не показываем.
let renderToken = 0;
let rendering = 0;
let gatePending = false;

export function context() {
  return state;
}

function setStatus(text, level = "ok") {
  const dot = document.getElementById("dot");
  const status = document.getElementById("status");
  dot.className = "dot" + (level === "ok" ? "" : level === "wait" ? " wait" : " bad");
  status.textContent = text;
}

async function bootStatus() {
  try {
    const health = await get("/api/health");
    state.health = health;
    const parts = [
      `версия ${health.version}`,
      `этап ${health.stage}`,
      `правил: ${health.memory_rules}`,
    ];
    if (health.port) parts.push(`порт ${health.port}`);
    setStatus(parts.join(" · "));
  } catch (error) {
    state.health = null;
    setStatus("нет связи с ядром", "bad");
    showError(error, { step: "проверка связи", hint: "Запустите ТАРС заново." });
  }
}

function pinGate() {
  // Пока идёт отрисовка экрана, PIN-экран её не трогаем: очистка
  // посреди отрисовки оставляет незавершённый модуль без элементов
  // и он падает. Ждём конца отрисовки и показываем вход.
  if (rendering > 0) {
    gatePending = true;
    return;
  }
  const screen = document.getElementById("screen");
  clear(screen);
  screen.classList.remove("screen-chat");
  const local = Boolean(state.localMode);
  screen.appendChild(el(`
    <section class="gate card">
      <h1>Вход по PIN</h1>
      <p class="muted">Введите четыре цифры с экрана компьютера.
        Телефон получит доступ к той же базе и настройкам.</p>
      <div class="field">
        <input id="pin" inputmode="numeric" maxlength="4" autocomplete="off"
               aria-label="PIN-код" placeholder="••••">
      </div>
      <button class="primary" id="pin-go">Подключить</button>
      <p class="muted" id="pin-msg"></p>
    </section>`));
  const input = qs(screen, "#pin");
  const message = qs(screen, "#pin-msg");
  const submit = async () => {
    const code = input.value.trim();
    if (code.length !== 4) {
      message.textContent = "PIN состоит ровно из четырёх цифр.";
      return;
    }
    try {
      const result = await post("/api/connect/pin/login", { code });
      if (result.token) {
        localStorage.setItem("tars_token", result.token);
        window.dispatchEvent(new Event("tars:authorized"));
      }
      window.dispatchEvent(new Event("tars:authorized"));
      start();
    } catch (error) {
      message.textContent = error.message ||
        "PIN не подошёл. Проверьте четыре цифры.";
      input.value = "";
    }
  };
  qs(screen, "#pin-go").onclick = submit;
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") submit();
  });
  input.focus();
}

const SCREENS = {
  chat: () => import("./chat.js"),
  files: () => import("./files.js"),
  settings: () => import("./settings.js"),
  guide: () => import("./guide.js"),
  diag: () => import("./diag.js"),
  onboarding: () => import("./onboarding.js"),
};

async function renderRoute() {
  const hash = location.hash.replace(/^#\/?/, "") || "chat";
  const route = hash.split("/")[0];
  state.currentRoute = SCREENS[route] ? route : "chat";
  markNav(state.currentRoute);
  // Без этого фон оставленного окна перехватывает клики на новом экране.
  closeModal();
  rendering += 1;
  try {
    const module = await SCREENS[state.currentRoute]();
    // Старый экран сносим только после загрузки модуля: пока идёт загрузка,
    // на экране остаётся прежний живой экран, а не пустой тёмный узел.
    // Новый узел на каждый рендер: запаздывающий экран уйдёт в отцепленный
    // узел, и в чате не появятся два композера.
    const screen = freshScreen();
    screen.classList.toggle("screen-chat", state.currentRoute === "chat");
    renderToken += 1;
    screen.dataset.renderToken = String(renderToken);
  if (typeof module.default === "function") {
    await module.default(screen, context());
  } else {
    await module.render(screen, context());
  }
  } finally {
    rendering -= 1;
    if (gatePending && rendering === 0) {
      gatePending = false;
      pinGate();
    }
  }
}

function freshScreen() {
  const old = document.getElementById("screen");
  const fresh = old.cloneNode(false);
  old.replaceWith(fresh);
  return fresh;
}

function routeFromHash() {
  return (location.hash.replace(/^#\/?/, "") || "chat").split("/")[0];
}

async function start() {
  await bootStatus();
  await renderRoute();
}

async function checkAccess() {
  try {
    const result = await get("/api/connect/pin");
    state.localMode = result.local;
    if (result.pin) {
      state.pin = result.pin;
    }
    return true;
  } catch (error) {
    if (error.need_pin) {
      return false;
    }
    return true;
  }
}

async function checkOnboarding() {
  try {
    const result = await get("/api/setup/onboarding");
    state.onboardingDone = result.done;
    return Boolean(result.done);
  } catch (error) {
    return true;
  }
}

async function main() {
  onNeedPin(() => {
    if (routeFromHash() !== "chat") {
      location.hash = "#/chat";
    }
    pinGate();
  });
  window.addEventListener("hashchange", async () => {
    // Уходим с чата: сначала гасим его поток событий, иначе открытые
    // соединения SSE займут лимит браузера и запросы встанут в очередь.
    const nextRoute = (location.hash.replace(/^#\/?/, "") || "chat").split("/")[0];
    if (state.currentRoute === "chat" && nextRoute !== "chat") {
      window.dispatchEvent(new CustomEvent("tars:leave-chat"));
    }
    if (await checkAccess()) {
      await renderRoute();
    } else {
      pinGate();
    }
  });
  window.addEventListener("tars:authorized", async () => {
    await start();
  });
  window.tarsAsk = (value) => {
    if (state.currentRoute === "chat") {
      window.dispatchEvent(new CustomEvent("tars:fill", { detail: value }));
      return;
    }
    state.pendingAsk = value;
    location.hash = "#/chat";
  };

  if (!(await checkAccess())) {
    pinGate();
    return;
  }
  if (!(await checkOnboarding())) {
    location.hash = "#/onboarding";
  }
  await start();
  if (!state.onboardingDone && routeFromHash() === "onboarding") {
    await renderRoute();
  }
}

document.getElementById("modal").addEventListener("click", (event) => {
  if (event.target.id === "modal") {
    document.getElementById("modal").hidden = true;
  }
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

main();