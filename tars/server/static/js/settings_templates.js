/* Настройки: свои шаблоны документов. Бланк загружается один раз,
   дальше программа заполняет по нему документы. */

import { get, post, del, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Шаблоны документов</h1>
        <p class="lede">Загрузите свой бланк один раз: шапку, логотип и
          постоянные поля программа оставляет как есть. Метки вида
          {{counterparty_name}} в бланке она заменяет на значения от модели.
          Если меток нет, программа дописывает разделы под вашим титулом.</p>
      </header>
      <div class="card">
        <h3>Новый шаблон</h3>
        <div class="field"><label for="t-name">Название шаблона</label>
          <input id="t-name" placeholder="Мой договор"></div>
        <div class="field"><label for="t-file">Файл бланка (DOCX)</label>
          <input id="t-file" type="file" accept=".docx"></div>
        <button class="primary" id="t-add">Загрузить шаблон</button>
        <p class="muted">PDF как шаблон программа не поддерживает: сохраните
          бланк в Word в формате DOCX. Метки пишите в бланке двойными фигурными
          скобками, например {{amount}}.</p>
      </div>
      <h2 style="margin:16px 0 8px">Мои шаблоны</h2>
      <div class="list" id="templates"></div>
    </section>`;
}

async function loadTemplates(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/templates");
  } catch (error) {
    showError(error, { step: "шаблоны" });
    return;
  }
  if (!data.templates.length) {
    host.appendChild(el(`<p class="muted">Шаблонов пока нет. Загрузите первый.</p>`));
    return;
  }
  for (const item of data.templates) {
    const fields = item.placeholders.length
      ? `поля: ${item.placeholders.join(", ")}`
      : "поля не заданы: разделы допишутся под титулом";
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
      <div class="sub">${fields} · ${item.created_at || ""}</div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(item.name));
    const row = qs(node, ".row");
    const make = el(`<button class="primary">${icon("file", "icon")}Создать документ</button>`);
    make.onclick = () => openFill(item);
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      try {
        await del(`/api/templates/${item.id}`);
        info("Шаблон удалён.");
        await loadTemplates(host);
      } catch (error) {
        showError(error, { step: "шаблоны" });
      }
    };
    row.appendChild(make);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function openFill(item) {
  const { modal } = await import("./ui.js");
  const box = await modal(
    `Документ по шаблону «${item.name}»`,
    `<div class="field"><label for="fill-task">Что за документ и по каким данным</label>
      <textarea id="fill-task" rows="4"
        placeholder="договор на кабель 100 м по 250 рублей"></textarea></div>
     <p class="muted">Неизвестные контрагент, даты и номера программа оставит
       пустыми местами «________».</p>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const run = el(`<button class="primary">Создать</button>`);
  run.onclick = async () => {
    const task = qs(box, "#fill-task").value.trim();
    if (!task) {
      showError(new Error("Опишите, какой документ нужен."), { step: "шаблоны" });
      return;
    }
    run.disabled = true;
    try {
      const data = await post(`/api/templates/${item.id}/fill`, { task });
      const file = data.item || {};
      document.getElementById("modal").hidden = true;
      const done = await modal(
        "Документ готов",
        `<p>${data.message || "Документ собран."}</p>
         <div class="row"><button class="primary" id="dl">Скачать DOCX</button></div>
         <p class="muted">Файл появился в списке файлов и в чате.</p>`
      );
      const button = qs(done, "#dl");
      if (button) {
        button.onclick = () => window.open(file.download || "/api/artifacts", "_blank");
      }
    } catch (error) {
      run.disabled = false;
      showError(error, { step: "шаблоны" });
    }
  };
  row.appendChild(run);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#templates");
  await loadTemplates(host);

  qs(screen, "#t-add").onclick = async () => {
    const name = qs(screen, "#t-name").value.trim();
    const file = qs(screen, "#t-file").files[0];
    if (!file) {
      showError(new Error("Выберите файл бланка DOCX."), { step: "шаблоны" });
      return;
    }
    const form = new FormData();
    form.append("name", name);
    form.append("file", file);
    try {
      const data = await upload("/api/templates", form);
      info(data.message || "Шаблон загружен.");
      qs(screen, "#t-name").value = "";
      qs(screen, "#t-file").value = "";
      await loadTemplates(host);
    } catch (error) {
      showError(error, { step: "шаблоны" });
    }
  };
}