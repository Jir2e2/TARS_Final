/* Настройки: РосТендер. Лимиты, шаблоны, поиск и разбор закупки. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info, text } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Тендеры</h1>
      <p class="lede">Поиск закупок и разбор карточек. Программа не подаёт
        заявки: она готовит документы и говорит, брать ли закупку.</p>
    </header>
    <div class="card">
      <h3>Лимиты на сегодня</h3>
      <button class="primary" id="info">Проверить остаток</button>
      <pre class="mono" id="limits"></pre>
    </div>
    <div class="card">
      <h3>Шаблоны поиска</h3>
      <button id="templates">Показать шаблоны</button>
      <p class="muted">Шаблон в личном кабинете означает сохранённый поиск:
        критерии задают один раз на сайте, а площадка сама держит в шаблоне
        все подходящие закупки, включая новые. Закупки в шаблон не добавляют
вручную. Программа читает шаблоны и закупки по ним, но не создаёт
        шаблоны и не добавляет в них закупки: создайте шаблон на РосТендере
        (Профиль → шаблоны). Чтобы следить за новыми закупками по
        шаблону, откройте раздел «Следить за закупками» и укажите там
        номер шаблона.</p>
      <div class="list" id="tpl"></div>
    </div>
    <div class="card">
      <h3>Найти закупки</h3>
      <div class="form-grid">
        <div class="field"><label for="query">Слова</label>
          <input id="query" placeholder="кабель"></div>
        <div class="field"><label for="template">Шаблон</label>
          <input id="template" placeholder="номер шаблона"></div>
      </div>
      <p class="muted">Поиск по шаблону работает всегда. Поиск по словам —
        дополнительная возможность: он срабатывает, если площадка отвечает
        на словесный поиск. Если ответа нет, программа сама покажет закупки
        по шаблону с подходящим названием.</p>
      <button class="primary" id="search">Искать</button>
      <div class="list" id="results"></div>
    </div>
    <div class="card">
      <h3>Разобрать закупку</h3>
      <div class="field"><label for="number">Номер закупки</label>
        <input id="number" placeholder="0770100000326000123"></div>
      <button id="analyze">Разобрать</button>
      <pre class="mono" id="report"></pre>
    </div>
  </section>`;
}

function templateRow(screen, item) {
  const node = el(`<div class="item"><div class="body"></div></div>`);
  const body = qs(node, ".body");
  const title = document.createElement("div");
  title.className = "title";
  title.appendChild(text(item.name || "шаблон"));
  body.appendChild(title);
  const sub = document.createElement("div");
  sub.className = "sub";
  sub.appendChild(text(`шаблон № ${item.id || "—"}`));
  body.appendChild(sub);
  return node;
}

async function showList(host, items, render) {
  if (!host || !host.isConnected) return;
  clear(host);
  if (!items.length) {
    host.appendChild(el(`<p class="muted">Ничего не найдено.</p>`));
    return;
  }
  for (const item of items) {
    host.appendChild(render(item));
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));

  qs(screen, "#info").onclick = async () => {
    try {
      const result = await get("/api/rostender/info");
      qs(screen, "#limits").textContent = result.text;
    } catch (error) {
      showError(error, {
        step: "РосТендер",
        hint: "Проверьте ключ РосТендера в «Настройки → Ключи». Дневной лимит "
          + "сбрасывается в полночь по московскому времени.",
      });
    }
  };

  qs(screen, "#templates").onclick = async () => {
    try {
      const result = await get("/api/rostender/templates");
      await showList(qs(screen, "#tpl"), result.templates || [],
        (item) => templateRow(screen, item));
    } catch (error) {
      showError(error, { step: "РосТендер" });
    }
  };

  qs(screen, "#search").onclick = async () => {
    const params = new URLSearchParams();
    if (qs(screen, "#query").value.trim()) {
      params.set("query", qs(screen, "#query").value.trim());
    }
    if (qs(screen, "#template").value.trim()) {
      params.set("template_id", qs(screen, "#template").value.trim());
    }
    try {
      const result = await get(`/api/rostender/search?${params.toString()}`);
      await showList(qs(screen, "#results"), result.tenders || [], (card) => {
        const node = el(`<div class="item"><div class="body">
          <div class="title"></div><div class="sub"></div></div>
          <div class="row"></div></div>`);
        node.querySelector(".title").append(
          document.createTextNode(card.title || card.number || "закупка"));
        node.querySelector(".sub").append(document.createTextNode(
          `№ ${card.number || "—"} · ${card.stage || ""}`));
        const rowHost = qs(node, ".row");
        const open = el(`<button>${icon("external", "icon")}Карточка</button>`);
        open.onclick = async () => {
          const fresh = await get(`/api/rostender/tender/${card.number}`);
          info(fresh.text.slice(0, 400));
        };
        const ask = el(`<button class="primary">Разобрать</button>`);
        ask.onclick = async () => {
          const result2 = await post("/api/tenders/analyze",
            { number: card.number });
          qs(screen, "#report").textContent = result2.text;
        };
        rowHost.appendChild(open);
        rowHost.appendChild(ask);
        return node;
      });
    } catch (error) {
      showError(error, { step: "РосТендер" });
    }
  };

  qs(screen, "#analyze").onclick = async () => {
    const number = qs(screen, "#number").value.trim();
    if (!number) {
      showError(new Error("Укажите номер закупки."), { step: "РосТендер" });
      return;
    }
    try {
      const result = await post("/api/tenders/analyze", { number });
      qs(screen, "#report").textContent = result.text;
    } catch (error) {
      showError(error, { step: "разбор закупки" });
    }
  };
}