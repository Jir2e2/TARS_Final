/* Настройки: ключи. Поле ввода и сохранение, значения остаются скрытыми. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";

const LABELS = {
  ROUTERAI_API_KEY: "Ключ RouterAI",
  ROSTENDER_API_KEY: "Ключ РосТендера",
  YANDEX_EMAIL: "Адрес Яндекс.Почты",
  YANDEX_APP_PASSWORD: "Пароль приложения Яндекс.Почты",
};

function shell() {
  return `<section class="panel">
    <header>
      <h1>Ключи</h1>
      <p class="lede">Ключ хранится зашифрованным. Программа показывает только
        маску, само значение она никому не отдаёт.</p>
    </header>
    <div class="card">
      <h3>Сохранённые ключи</h3>
      <div class="list" id="keys"></div>
    </div>
    <div class="card">
      <h3>Состояние ключа провайдера</h3>
      <div class="list" id="key-watch"></div>
    </div>
    <div class="card">
      <h3>Новый ключ</h3>
      <div class="form-grid">
        <div class="field"><label for="key-name">Какой ключ</label>
          <select id="key-name"></select></div>
        <div class="field"><label for="key-value">Значение</label>
          <input id="key-value" type="password"
            placeholder="вставьте ключ"></div>
      </div>
      <button class="primary" id="key-save">Сохранить ключ</button>
    </div>
  </section>`;
}

async function loadKeys(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "ключи" });
    return;
  }
  const items = (data.settings ? data.settings.keys : []) || [];
  for (const item of items) {
    const name = document.createTextNode(
      `${LABELS[item.name] || item.name} (${item.name})`);
    const state = el(item.filled
      ? `<span class="badge ok"></span>`
      : `<span class="badge bad">не задан</span>`);
    if (item.filled) {
      state.append(document.createTextNode(item.mask));
    }
    const node = el(`<div class="item"><div class="body">
      <div class="title"></div></div></div>`);
    qs(node, ".title").append(name);
    qs(node, ".body").append(state);
    host.appendChild(node);
  }
}

const WATCH_BADGE = {
  ok: `<span class="badge ok">в порядке</span>`,
  warn: `<span class="badge warn">внимание</span>`,
  error: `<span class="badge bad">баланс израсходован</span>`,
  unknown: `<span class="badge">проверка…</span>`,
};

async function loadWatch(host, fresh) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(fresh ? "/api/keys/watch?force=1" : "/api/keys/watch");
  } catch (error) {
    host.appendChild(el(
      `<p class="muted">Состояние ключа недоступно: программа не ответила.</p>`));
    return;
  }
  const state = data.key_watch || {};
  const level = WATCH_BADGE[state.level] ? state.level : "unknown";
  const node = el(`<div class="item"><div class="body">
    <div class="title"></div>
    <div class="sub"></div></div></div>`);
  const title = qs(node, ".title");
  title.append(document.createTextNode(
    (state.name || state.provider || "API-ключ провайдера") + ": "));
  title.append(el(WATCH_BADGE[level]));
  const line = level === "ok"
    ? `ключ в порядке: ${state.digits || "цифр нет"}`
    : `${state.message || "состояние ключа неизвестно"}`;
  const extra = level === "ok" || !state.digits
    ? ""
    : ` (${state.digits})`;
  qs(node, ".sub").append(document.createTextNode(line + extra));
  host.appendChild(node);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#keys");
  const watch = qs(screen, "#key-watch");
  const select = qs(screen, "#key-name");
  for (const name of Object.keys(LABELS)) {
    select.appendChild(el(
      `<option value="${name}">${LABELS[name]}</option>`));
  }
  await loadKeys(host);
  await loadWatch(watch);

  qs(screen, "#key-save").onclick = async () => {
    const name = select.value;
    const value = qs(screen, "#key-value").value.trim();
    if (!value) {
      showError(new Error("Введите значение ключа."), {
        step: "ключи",
        hint: "Поле значения пустое. Скопируйте ключ из личного кабинета.",
      });
      return;
    }
    const button = qs(screen, "#key-save");
    button.disabled = true;
    try {
      await post("/api/secrets", { name, value });
      qs(screen, "#key-value").value = "";
      info("Ключ сохранён.");
      await loadKeys(host);
      // Ключ новый, поэтому цифры перечитываем у провайдера, не из кэша.
      await loadWatch(watch, true);
    } catch (error) {
      showError(error, { step: "ключи" });
    } finally {
      button.disabled = false;
    }
  };
}