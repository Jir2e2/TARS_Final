/* Настройки: склад расходников и сверка со сметами. */

import { get, post, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Склад</h1>
      <p class="lede">Остатки держите здесь, тогда ТАРС сверяет их
        со сметой и говорит, что докупить.</p>
    </header>
    <div class="card">
      <h3>Новая позиция</h3>
      <div class="form-grid">
        <div class="field"><label for="n-name">Название</label>
          <input id="n-name" placeholder="Кабель ВВГнг 3х2,5"></div>
        <div class="field"><label for="n-unit">Единица</label>
          <input id="n-unit" value="шт"></div>
        <div class="field"><label for="n-qty">Остаток</label>
          <input id="n-qty" type="number" value="0"></div>
        <div class="field"><label for="n-min">Минимум</label>
          <input id="n-min" type="number" value="0"></div>
      </div>
      <button class="primary" id="add">Добавить</button>
    </div>
    <div class="row" style="margin:12px 0">
      <input id="q" placeholder="поиск по названию" aria-label="Поиск">
      <button id="find">Найти</button>
    </div>
    <div class="list" id="items"></div>
    <div class="card"><h3>Сверка со сметой</h3>
      <p class="muted">Попросите в чате «сверь остатки со сметой» приложив
        xlsx-файл, или вставьте позиции вручную:</p>
      <div class="field"><label for="check">Позиции через запятую</label>
        <textarea id="check" placeholder="Кабель ВВГнг 20 м, Автовышка 1 смена"></textarea></div>
      <button id="run">Сверить</button>
      <pre class="mono" id="out"></pre>
    </div>
  </section>`;
}

async function load(host, query = "") {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(`/api/warehouse?q=${encodeURIComponent(query)}`);
  } catch (error) {
    showError(error, { step: "склад" });
    return;
  }
  if (!data.items.length) {
    host.appendChild(el(`<p class="muted">Позиций нет.</p>`));
    return;
  }
  for (const item of data.items) {
    const low = item.quantity <= item.min_quantity;
    const node = el(`<div class="item">
      <div class="body"><div class="title">${item.name}
        ${low ? '<span class="badge warn">мало</span>' : ""}</div>
      <div class="sub">остаток ${item.quantity} ${item.unit} · минимум ${item.min_quantity}</div></div>
      <div class="row"></div></div>`);
    const rowHost = qs(node, ".row");
    const minus = el(`<button>−1</button>`);
    minus.onclick = async () => {
      await post(`/api/warehouse/${item.id}/move`, { delta: -1 });
      await load(host, query);
    };
    const plus = el(`<button>+1</button>`);
    plus.onclick = async () => {
      await post(`/api/warehouse/${item.id}/move`, { delta: 1 });
      await load(host, query);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
    remove.onclick = async () => {
      await del(`/api/warehouse/${item.id}`);
      await load(host, query);
    };
    rowHost.appendChild(minus);
    rowHost.appendChild(plus);
    rowHost.appendChild(remove);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#items");
  await load(host);
  qs(screen, "#find").onclick = () => load(host, qs(screen, "#q").value);
  qs(screen, "#add").onclick = async () => {
    const name = qs(screen, "#n-name").value.trim();
    if (!name) {
      showError(new Error("Укажите название позиции."), { step: "склад" });
      return;
    }
    try {
      await post("/api/warehouse", {
        name,
        unit: qs(screen, "#n-unit").value.trim() || "шт",
        quantity: Number(qs(screen, "#n-qty").value || 0),
        min_quantity: Number(qs(screen, "#n-min").value || 0),
      });
      qs(screen, "#n-name").value = "";
      info("Позиция добавлена.");
      await load(host);
    } catch (error) {
      showError(error, { step: "склад" });
    }
  };
  qs(screen, "#run").onclick = async () => {
    const text = qs(screen, "#check").value.trim();
    const items = text ? text.split(",").map((part) => ({
      name: part.trim(),
      quantity: Number(String((part.match(/(\d+[\.,]?\d*)/) || [])[1] || "0").replace(",", ".")),
    })).filter((item) => item.name) : [];
    if (!items.length) {
      showError(new Error("Введите хотя бы одну позицию."), { step: "сверка" });
      return;
    }
    try {
      const result = await post("/api/warehouse/check", { items });
      qs(screen, "#out").textContent = result.text;
    } catch (error) {
      showError(error, { step: "сверка" });
    }
  };
}