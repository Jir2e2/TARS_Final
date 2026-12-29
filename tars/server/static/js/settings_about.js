/* Настройки: о программе. Версия, порт, папка данных, журнал ошибок. */

import { get, post } from "./api.js";
import { el, qs, showError, copy, info } from "./ui.js";
import { icon } from "./icons.js";

function line(key, value) {
  return `<div class="item"><div class="body">
    <div class="title">${key}</div><div class="sub"></div></div></div>`;
}

export default async function render(screen) {
  let health = {};
  let settings = {};
  try {
    health = await get("/api/health");
    settings = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "о программе" });
    return;
  }
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>О программе</h1>
        <p class="lede">ТАРС работает на этом компьютере. Все данные лежат
          в папке Data рядом с программой: база, печать, файлы, ключи, журнал.</p>
      </header>
      <div class="list" id="facts"></div>
      <div class="card">
        <h3>Журнал ошибок</h3>
        <p class="muted">Последние строки Data/tars_error.log.
          Значения ключей в журнал не попадают.</p>
        <button id="errors">Показать журнал</button>
        <button id="copy-log">Скопировать</button>
        <pre class="mono" id="log"></pre>
      </div>
      <div class="card">
        <h3>Справка</h3>
        <p class="muted">Раздел «Как пользоваться» открывается отдельным
          экраном с примерами запросов.</p>
        <button id="guide">Открыть справку</button>
        <button id="diag">Открыть диагностику</button>
      </div>
      <div class="card">
        <h3>Первая настройка</h3>
        <p class="muted">Мастер настройки проведёт по шагам заново: связь, ключи,
          модель, реквизиты. Настройки, печать и файлы остаются на месте.</p>
        <button id="wizard-again">Пройти настройку заново</button>
      </div>
    </section>`));

  const facts = qs(screen, "#facts");
  const rows = [
    [`${icon("spark", "icon")} Версия`, `${health.version} (этап ${health.stage})`],
    [`${icon("wifi", "icon")} Порт`, String(health.port || "—")],
    [`${icon("box", "icon")} Папка данных`, settings.settings ? settings.settings.data_dir : ""],
    [`${icon("search", "icon")} Модель`, settings.settings ? settings.settings.model_id : ""],
    ["Правила и агенты", `правил ${health.memory_rules}`],
    ["База данных", health.db ? "на месте" : "не найдена"],
  ];
  for (const [key, value] of rows) {
    const node = el(line(key, value));
    node.querySelector(".sub").append(document.createTextNode(value));
    facts.appendChild(node);
  }

  let lastText = "";
  qs(screen, "#errors").onclick = async () => {
    try {
      const result = await get("/api/errors?limit=50");
      lastText = (result.lines || []).join("\n");
      qs(screen, "#log").textContent = lastText || "Журнал пуст.";
    } catch (error) {
      showError(error, { step: "журнал" });
    }
  };
  qs(screen, "#copy-log").onclick = async () => {
    const done = await copy(lastText);
    info(done ? "Журнал скопирован."
      : "Не получилось скопировать журнал. Скопируйте текст выделением.");
  };
  qs(screen, "#guide").onclick = () => { location.hash = "#/guide"; };
  qs(screen, "#diag").onclick = () => { location.hash = "#/diag"; };
  qs(screen, "#wizard-again").onclick = async () => {
    try {
      await post("/api/setup/onboarding", { done: false });
      info("Мастер настройки открывается заново.");
      location.hash = "#/onboarding";
    } catch (error) {
      showError(error, { step: "первая настройка" });
    }
  };
}