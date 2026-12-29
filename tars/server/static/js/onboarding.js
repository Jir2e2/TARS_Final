/* Мастер настройки при первом запуске: шаги, проверки, что делать. */

import { get, post, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

const STEPS = [
  {
    id: "keys",
    title: "Связь и ключи",
    what: "Проверим интернет, ключ провайдера, список моделей, ключ РосТендера "
      + "и почту. Каждая проверка говорит, что делать, если что-то не так.",
    checks: ["internet", "provider", "rostender", "mail"],
  },
  {
    id: "model",
    title: "Модель",
    what: "Выберите модель, которой программа отвечает по умолчанию. "
      + "Модель меняется в любой момент в настройках.",
    checks: ["model"],
  },
  {
    id: "org",
    title: "Организация и печать",
    what: "Реквизиты и картинки для документов. Шаг необязательный: "
      + "вернуться к нему можно позже из настроек.",
    checks: ["org", "stamps"],
  },
  {
    id: "ready",
    title: "Готово",
    what: "Итог проверок и переход к работе.",
    checks: [],
  },
];

const ORG_FIELDS = ["inn", "ogrnip", "address", "phone", "email",
  "bank_account", "bank_name", "bik", "corr_account", "tax_system"];

function shell(step) {
  const items = STEPS.map((item, index) => {
    const state = index < step ? "done" : index === step ? "current" : "";
    return `<li class="wiz-step ${state}" data-step="${index}">
      <span class="wiz-num">${index + 1}</span>
      <span class="wiz-step-title"></span>
    </li>`;
  }).join("");
  return `<section class="panel">
    <header>
      <h1>Настройка ТАРС</h1>
      <p class="lede">Мастер настройки проводит по шагам: связь, ключи, модель,
        реквизиты. Если хотите разобраться позже, нажмите «Пропустить»:
        программа откроется и будет ждать.</p>
    </header>
    <ol class="wiz-steps" id="steps">${items}</ol>
    <div class="card" id="wizard-body"></div>
    <div class="row" style="margin-top:14px">
      <button class="ghost" id="skip">Пропустить</button>
      <span class="spacer" style="margin-left:auto"></span>
      <button class="ghost" id="back">Назад</button>
      <button class="primary" id="next">Далее</button>
    </div>
  </section>`;
}

function levelIcon(level) {
  return level === "ok" ? "check" : "alert";
}

function levelBadge(level) {
  if (level === "ok") {
    return '<span class="badge ok">Готово</span>';
  }
  if (level === "warn") {
    return '<span class="badge warn">Не мешает работе</span>';
  }
  return '<span class="badge bad">Нужно исправить</span>';
}

function checkCard(check) {
  const node = el(`<div class="wiz-check ${check.level}">
    <div class="row">
      ${icon(levelIcon(check.level), "icon")}
      <div class="wiz-check-title" style="font-weight:500"></div>
      <span class="spacer" style="margin-left:auto"></span>
      ${levelBadge(check.level)}
    </div>
    <p class="muted"></p>
    <div class="wiz-fix" hidden><span class="wiz-fix-label">Что делать:</span>
      <span class="wiz-fix-text"></span></div>
    <div class="row wiz-actions"></div>
  </div>`);
  const title = qs(node, ".wiz-check-title");
  title.textContent = check.title || "";
  const line = qs(node, "p.muted");
  line.textContent = check.message || "";
  if (check.fix) {
    const box = qs(node, ".wiz-fix");
    box.hidden = false;
    qs(box, ".wiz-fix-text").textContent = check.fix;
  }
  const actions = qs(node, ".wiz-actions");
  if (check.link) {
    actions.appendChild(el(
      `<a class="ghost" href="${check.link}">Открыть: ${check.link_title}</a>`));
  }
  return node;
}

async function runCheck(host, checkId) {
  if (!host || !host.isConnected) {
    return null;
  }
  const old = qs(host, `[data-check="${checkId}"]`);
  const waiting = checkCard({
    id: checkId,
    title: "Проверяю…",
    level: "warn",
    message: "Проверка идёт, это займёт пару секунд.",
  });
  // Метка нужна, чтобы готовая карточка заменила заглушку, а не встала рядом.
  waiting.dataset.check = checkId;
  if (old) {
    old.replaceWith(waiting);
  } else {
    host.appendChild(waiting);
  }
  let fresh = {};
  try {
    fresh = await get(`/api/setup/checks?id=${encodeURIComponent(checkId)}`);
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    waiting.replaceWith(checkCard({
      id: checkId,
      title: "Проверка не удалась",
      level: "error",
      message: error.message || "Программа не ответила.",
      fix: "Нажмите «Проверить» ещё раз.",
    }));
    return null;
  }
  if (!host.isConnected) {
    return null;
  }
  const item = (fresh.checks || [])[0] || {};
  item.id = checkId;
  const card = checkCard(item);
  const current = qs(host, `[data-check="${checkId}"]`);
  if (current) {
    current.replaceWith(card);
  } else {
    host.appendChild(card);
  }
  bindCheck(host, card, item);
  return item;
}

function bindCheck(host, card, check) {
  card.dataset.check = check.id;
  const actions = qs(card, ".wiz-actions");
  if (check.id === "rostender") {
    // Лимит РосТендера тратится только по кнопке пользователя.
    const button = el(`<button>Проверить лимит</button>`);
    button.onclick = async () => {
      button.disabled = true;
      try {
        const limits = await get("/api/rostender/info");
        const line = qs(card, "p.muted");
        line.textContent = `Ключ сохранён. ` +
          (limits.text || "Лимит неизвестен.").split("\n").slice(0, 4).join(" ");
      } catch (error) {
        showError(error, {
          step: "лимит РосТендера",
          hint: "Проверьте ключ РосТендера в «Настройки → Ключи». "
            + "Мастер не тратит лимит сам.",
        });
      } finally {
        button.disabled = false;
      }
    };
    actions.appendChild(button);
    return;
  }
  const button = el(`<button>Проверить</button>`);
  button.onclick = async () => {
    button.disabled = true;
    try {
      await runCheck(host, check.id);
    } finally {
      button.disabled = false;
    }
  };
  actions.appendChild(button);
}

async function drawChecks(body, ids) {
  body.appendChild(el(`<div class="wiz-group" id="checks"></div>`));
  const host = qs(body, "#checks");
  host.appendChild(el(`<p class="muted">Проверяю…</p>`));
  let data = {};
  try {
    data = await get("/api/setup/checks");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    clear(host);
    host.appendChild(el(
      `<p class="muted">Проверки не выполнились. Нажмите «Проверить» повторно.</p>`));
    return host;
  }
  clear(host);
  const all = {};
  for (const check of data.checks || []) {
    all[check.id] = check;
  }
  for (const checkId of ids) {
    const check = all[checkId] || {
      id: checkId,
      title: "Проверка",
      level: "warn",
      message: "Нет данных. Нажмите «Проверить».",
    };
    const card = checkCard(check);
    bindCheck(host, card, check);
    host.appendChild(card);
  }
  return host;
}

async function stepKeys(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[0].what;
  await drawChecks(body, STEPS[0].checks);
  body.appendChild(el(`<div class="card">
    <h3>Ключ можно ввести в чате</h3>
    <p class="muted">Ключ можно не вводить тут: вставьте его следующим
      сообщением в чат, агент сам сохранит.</p>
  </div>`));
  body.appendChild(el(`<div class="card">
    <h3>Если что-то не так</h3>
    <p class="muted">Ключи и пароль приложения хранятся зашифрованными.
      Программа показывает только маску. Добавить их можно в любой момент:
      вставьте ключ в Настройки → Ключи и нажмите «Сохранить ключ».</p>
  </div>`));
}

async function stepModel(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[1].what;
  await drawChecks(body, STEPS[1].checks);
  body.appendChild(el(`<div class="card">
    <h3>Модель</h3>
    <p class="muted">Список моделей загружается от провайдера.</p>
    <div class="form-grid">
      <div class="field"><label for="model">Модель по умолчанию</label>
        <input id="model" placeholder="deepseek/deepseek-v4.1-flash"></div>
      <div class="field"><label for="pick">Или выберите из списка</label>
        <select id="pick"><option value="">—</option></select></div>
    </div>
    <button class="primary" id="apply">Выбрать модель</button>
  </div>`));
  const pick = qs(body, "#pick");
  try {
    const data = await get("/api/models");
    for (const item of (data.models || []).slice(0, 200)) {
      pick.appendChild(el(
        `<option value="${item.model_id}">${item.name || item.model_id}</option>`));
    }
  } catch (error) {
    showError(error, { step: "список моделей" });
  }
  pick.onchange = () => {
    qs(body, "#model").value = pick.value;
  };
  const current = await get("/api/model/current").catch(() => ({}));
  if (current.model_id) {
    qs(body, "#model").value = current.model_id;
  }
  qs(body, "#apply").onclick = async () => {
    const model = qs(body, "#model").value.trim();
    if (!model) {
      showError(new Error("Укажите модель."), {
        step: "модель",
        hint: "Выберите модель из списка или вставьте название вручную.",
      });
      return;
    }
    try {
      await post("/api/models/select", { model_id: model });
      info("Модель выбрана.");
      await runCheck(qs(body, "#checks"), "model");
    } catch (error) {
      showError(error, { step: "модель" });
    }
  };
}

async function stepOrg(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[2].what;
  await drawChecks(body, STEPS[2].checks);
  body.appendChild(el(`<div class="card">
    <h3>Реквизиты организации</h3>
    <p class="muted">Программа подставляет реквизиты в документы сама.
      Достаточно заполнить ИНН, остальное допишете позже.</p>
    <div class="form-grid" id="org-fields"></div>
    <button class="primary" id="org-save">Сохранить реквизиты</button>
  </div>`));
  const org = (await get("/api/org").catch(() => ({}))) || {};
  const labels = org.labels || {};
  const fields = qs(body, "#org-fields");
  for (const key of ORG_FIELDS) {
    const value = String((org.org || {})[key] || "").replace(/"/g, "");
    fields.appendChild(el(`<div class="field">
      <label for="o-${key}">${labels[key] || key}</label>
      <input id="o-${key}" value="${value}"></div>`));
  }
  qs(body, "#org-save").onclick = async () => {
    const payload = {};
    for (const key of ORG_FIELDS) {
      const input = qs(body, `#o-${key}`);
      if (input && input.value.trim()) {
        payload[key] = input.value.trim();
      }
    }
    try {
      await post("/api/org", payload);
      info("Реквизиты сохранены.");
      await runCheck(qs(body, "#checks"), "org");
    } catch (error) {
      showError(error, { step: "реквизиты" });
    }
  };

  body.appendChild(el(`<div class="card">
    <h3>Печать и подпись</h3>
    <p class="muted">Подходит фото скана: PNG, JPG, WEBP, BMP, PDF (первая
      страница) или DOCX с картинкой. Белый фон бумаги программа убирает сама,
      наклон выравнивает.</p>
    <div class="form-grid">
      <div class="field"><label for="stamp">Печать</label>
        <input id="stamp" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
      <div class="field"><label for="sign">Подпись</label>
        <input id="sign" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
    </div>
    <button id="upload">Загрузить печать и подпись</button>
    <p class="muted" id="stamp-state"></p>
  </div>`));
  await paintStamps(body);
  qs(body, "#upload").onclick = async () => {
    const pairs = [["stamp", qs(body, "#stamp").files[0]],
      ["signature", qs(body, "#sign").files[0]]];
    let uploaded = 0;
    for (const [kind, file] of pairs) {
      if (!file) continue;
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      try {
        await upload("/api/stamps", form);
        uploaded += 1;
      } catch (error) {
        showError(error, { step: "печать и подпись" });
      }
    }
    info(uploaded ? "Файлы загружены."
      : "Файлы не выбраны: печать и подпись можно добавить позже в Настройках.");
    await paintStamps(body);
    await runCheck(qs(body, "#checks"), "stamps");
  };
}

async function paintStamps(body) {
  const line = qs(body, "#stamp-state");
  if (!line) return;
  let state = {};
  try {
    state = (await get("/api/stamps")) || {};
  } catch (error) {
    showError(error, { step: "печать и подпись" });
    return;
  }
  const saved = state.stamps || {};
  const parts = [];
  if (saved.stamp || saved.both) parts.push("печать загружена");
  if (saved.signature || saved.both) parts.push("подпись загружена");
  line.textContent = parts.length
    ? "Сохранено: " + parts.join(", ") + "."
    : "Файлов пока нет. Документы собираются без печати.";
}

async function stepReady(body) {
  body.appendChild(el(`<div class="card">
    <h3>Что проверяем</h3>
    <p class="muted"></p>
  </div>`));
  qs(body, "p.muted").textContent = STEPS[3].what;
  let data = {};
  try {
    data = await get("/api/setup/checks");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
  }
  const checks = data.checks || [];
  const host = el(`<div class="wiz-group" id="ready-checks"></div>`);
  body.appendChild(host);
  for (const check of checks) {
    const card = checkCard(check);
    bindCheck(host, card, check);
    host.appendChild(card);
  }
  const missing = data.missing || [];
  const title = el(`<div class="card" id="ready-summary">
    <h3></h3><p class="muted"></p><div class="row"></div></div>`);
  const heading = qs(title, "h3");
  const text = qs(title, "p.muted");
  const row = qs(title, ".row");
  if (data.ready) {
    heading.textContent = "Готово к работе";
    text.textContent = missing.length
      ? "Основное настроено. Можно дописать: " +
        missing.map((item) => item.title).join(", ") + "."
      : "Все проверки пройдены. Программа отвечает, ищет закупки и собирает документы.";
  } else {
    heading.textContent = "Осталось: " + missing.map((item) => item.title).join(", ");
    text.textContent = "Вернитесь на шаг 1 и нажмите «Проверить»: " +
      "в каждой проверке написано, что делать. Либо нажмите «Пропустить» " +
      "и настройте позже.";
  }
  const open = el(`<button class="primary">Перейти к работе</button>`);
  open.onclick = () => finish();
  row.appendChild(open);
  body.appendChild(title);
}

export default async function render(screen) {
  let step = 0;

  async function draw() {
    const body = qs(screen, "#wizard-body");
    clear(body);
    if (step === 0) await stepKeys(body);
    if (step === 1) await stepModel(body);
    if (step === 2) await stepOrg(body);
    if (step === 3) await stepReady(body);
  }

  function paint(step) {
    clear(screen);
    screen.appendChild(el(shell(step)));
    const items = screen.querySelectorAll(".wiz-step");
    items.forEach((node, index) => {
      qs(node, ".wiz-step-title").textContent = STEPS[index].title;
      node.onclick = () => go(index);
    });
    const next = qs(screen, "#next");
    const back = qs(screen, "#back");
    const skip = qs(screen, "#skip");
    if (next) {
      next.textContent = step === STEPS.length - 1 ? "Готово" : "Далее";
      next.onclick = () => advance();
    }
    if (back) back.onclick = () => stepBack();
    if (skip) skip.onclick = () => finish();
  }

  async function go(index) {
    step = Math.min(STEPS.length - 1, Math.max(0, index));
    paint(step);
    await draw();
  }

  async function advance() {
    if (step < STEPS.length - 1) {
      await go(step + 1);
      return;
    }
    await finish();
  }

  function stepBack() {
    if (step > 0) {
      go(step - 1);
    }
  }

  paint(step);
  await draw();
}

async function finish() {
  try {
    await post("/api/setup/wizard-done");
  } catch (error) {
    showError(error, { step: "мастер настройки" });
    return;
  }
  location.hash = "#/chat";
  window.dispatchEvent(new Event("tars:authorized"));
}