/* Экран «Диагностика»: интернет, порт, база, ключи, Tailscale. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function checkCard(check) {
  const node = el(`<div class="check ${check.level}">
    <div class="icon">${icon(levelIcon(check.level), "icon")}</div>
    <div class="body">
      <div class="title"></div>
      <div class="sub"></div>
      <div class="hint"></div>
    </div>
    <div class="actions"></div>
  </div>`);
  node.querySelector(".title").append(document.createTextNode(check.title));
  node.querySelector(".sub").append(document.createTextNode(check.message));
  node.querySelector(".hint").append(document.createTextNode(check.hint || ""));
  return node;
}

function watchCard(state) {
  /* Строка состояния API-ключа: цифры из последней проверки программы. */
  const level = state.level === "ok" ? "ok"
    : (state.level === "error" ? "error" : "warn");
  return checkCard({
    level,
    title: `API-ключ провайдера${state.name ? ` «${state.name}»` : ""}`,
    message: state.message || "Состояние ключа неизвестно.",
    hint: state.digits || "",
  });
}

function levelIcon(level) {
  if (level === "ok") return "check";
  if (level === "warn") return "alert";
  return "alert";
}

export default async function render(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Диагностика</h1>
        <p class="lede">Проверка занимает пару секунд. Если проверка не
          прошла, экран скажет, что сделать.</p>
      </header>
      <div class="row">
        <button class="primary" id="run">Проверить заново</button>
        <button id="port">Найти свободный порт</button>
        <button id="browser">Открыть в браузере</button>
      </div>
      <div class="list" id="checks" style="margin-top:12px"></div>
    </section>`));

  const host = qs(screen, "#checks");

  function paint(data) {
    clear(host);
    for (const check of data.checks || []) {
      host.appendChild(checkCard(check));
    }
    if (data.key_watch) {
      host.appendChild(watchCard(data.key_watch));
    }
    const summary = el(`<div class="card"><h3>Итог</h3>
      <p class="muted"></p></div>`);
    summary.querySelector(".muted").append(document.createTextNode(
      `${data.message} Версия ${data.version}, порт ${data.port}.`));
    host.appendChild(summary);
  }

  async function run() {
    if (!host || !host.isConnected) return;
    clear(host);
    host.appendChild(el(`<p class="muted">Проверяю…</p>`));
    let data = {};
    try {
      data = await get("/api/diagnostics");
    } catch (error) {
      // Программа отвечает ok:false, когда проверка нашла проблемы.
      // Это результат проверки, а не сбой: показываем список проверок.
      const details = (error && error.details) || {};
      if (Array.isArray(details.checks)) {
        paint(details);
        return;
      }
      clear(host);
      showError(error, { step: "диагностика" });
      return;
    }
    paint(data);
  }

  qs(screen, "#run").onclick = run;

  qs(screen, "#port").onclick = async () => {
    try {
      const result = await post("/api/diagnostics/port", {});
      info(result.message);
    } catch (error) {
      showError(error, {
        step: "порты",
        hint: "Закройте другую копию ТАРС и нажмите «Проверить заново».",
      });
    }
  };

  qs(screen, "#browser").onclick = () => {
    const url = `http://127.0.0.1:${location.port || "8000"}/`;
    window.open(url, "_blank");
    info("Программа открыта в браузере. В браузере работает микрофон.");
  };

  await run();
}