/* Экран «Файлы»: всё, что создала программа, с превью и скачиванием. */

import { get, del } from "./api.js";
import { el, qs, clear, showError, info, modal, closeModal } from "./ui.js";
import { artifactNode } from "./chat_cards.js";
import { icon, iconButton } from "./icons.js";
import { saveFile } from "./save_file.js";

/* Название файла попадает в разметку: кавычки и угловые скобки обезвреживаем. */
function quoted(value) {
  return String(value)
    .replace(/\u0026/g, "\u0026amp;")
    .replace(/</g, "\u003clt;")
    .replace(/>/g, "\u003egt;")
    .replace(/"/g, "\u0022quot;");
}

function item(item, reload) {
  const node = artifactNode(item, {
    preview: (file) => modal(`Превью: ${file.file_name}`,
      `<img src="${file.preview}" alt="превью" style="max-width:100%;
        border-radius:8px;background:#0F172A">`),
    // Скачивание с выбором папки: окно «Сохранить как».
    open: (file) => saveFile(file.download, {
      suggested: file.file_name || "TARS-файл",
      description: "Документ ТАРС",
    }).then((saved) => {
      if (saved) info(`Файл «${saved.name}» сохранён.`);
    }).catch((error) => showError(error, { step: "файлы" })),
  });
  const remove = el(iconButton("trash", "Удалить", "danger"));
  remove.onclick = () => removeFile(item, node, reload);
  qs(node, ".actions").appendChild(remove);
  return node;
}

/* Удаление файла: окно подтверждения, потом запрос и исчезновение карточки. */
async function removeFile(file, node, reload) {
  const name = String(file.title || file.file_name || "файл");
  const box = await modal("Удалить файл",
    `<p class="muted">Удалить файл «${quoted(name)}»?
      Файл исчезнет из списка и с диска.</p>
     <div class="row" data-actions></div>`);
  const row = qs(box, "[data-actions]");
  const remove = el(`<button class="danger">${icon("trash", "icon")}Удалить</button>`);
  remove.onclick = async () => {
    try {
      await del(`/api/artifacts/${file.id}`);
    } catch (error) {
      showError(error, { step: "файлы" });
      return;
    }
    closeModal();
    info("Файл удалён.");
    node.remove();
    if (reload) await reload();
  };
  const cancel = el(`<button class="ghost">Отмена</button>`);
  cancel.onclick = closeModal;
  row.appendChild(remove);
  row.appendChild(cancel);
}

export default async function render(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Файлы</h1>
        <p class="lede">Документы, таблицы и картинки, которые создал ТАРС.
          Файл остаётся на диске даже после закрытия программы.</p>
      </header>
      <div class="row">
        <button id="reload">${icon("refresh", "icon")}Обновить</button>
        <span class="muted" id="count"></span>
      </div>
      <div class="files-list" id="files"></div>
    </section>`));

  const host = qs(screen, "#files");
  const counter = qs(screen, "#count");

  async function load() {
    if (!host || !host.isConnected) return;
    clear(host);
    let data = {};
    try {
      data = await get("/api/artifacts?limit=50");
    } catch (error) {
      showError(error, { step: "файлы" });
      return;
    }
    const items = data.artifacts || [];
    counter.textContent = `всего файлов: ${items.length}`;
    if (!items.length) {
      host.appendChild(el(`<p class="muted">Файлов пока нет. Попросите
        ТАРС в чате составить документ.</p>`));
      return;
    }
    for (const entry of items) {
      const node = item(entry, load);
      host.appendChild(node);
    }
  }

  qs(screen, "#reload").onclick = load;
  await load();
}