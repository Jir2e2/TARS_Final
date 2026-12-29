/* Настройки: реквизиты ИП, сотрудники, печать и подпись. */

import { get, post, del, upload } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function page(title, lede, body) {
  return `<section class="panel">
    <header><h1>${title}</h1><p class="lede">${lede}</p></header>
    ${body}</section>`;
}

function row(label, name, value = "", type = "text") {
  return `<div class="field"><label for="o-${name}">${label}</label>
    <input id="o-${name}" name="${name}" type="${type}" value="${value}"></div>`;
}

export async function org(screen) {
  let data = {};
  try {
    data = await get("/api/org");
  } catch (error) {
    showError(error, { step: "реквизиты" });
    return;
  }
  const org = data.org || {};
  const labels = data.labels || {};
  // Файлы организации, включая выписку ЕГРИП, живут в карточке документов
  // с загрузкой, а не текстовыми полями в общей сетке реквизитов.
  const fields = Object.keys(labels).filter(
    (key) => key !== "egrip_file" && key !== "egrip_expires");
  const inputs = fields.map((key) => row(labels[key], key,
    String(org[key] || "").replace(/"/g, ""))).join("");
  screen.appendChild(el(page("Организация",
    "Реквизиты ИП программа вставляет в документы сама. " +
    "Заполните один раз, дальше она помнит их.", `
    <div class="card"><div class="form-grid">${inputs}</div>
      <button class="primary" id="save">Сохранить реквизиты</button>
      <button class="ghost" id="cancel">Отменить изменения</button>
    </div>
    <div class="card"><h3>Документы организации</h3>
      <p class="muted">Выписка ЕГРИП, устав, свидетельства, лицензии и прочие файлы.
        Агент видит этот список и сможет приложить нужный файл к письму.</p>
      <div id="org-files"></div>
      <div class="field"><label for="org-file">Файл документа</label>
        <input id="org-file" type="file"></div>
      <button class="primary" id="org-upload">Прикрепить документ</button>
      <div class="field"><label for="egrip-expires">Выписка ЕГРИП действует до</label>
        <input id="egrip-expires" type="text" placeholder="например, 28.05.2026"></div>
      <button id="egrip-save-date">Сохранить срок</button></div>`)));
  const expiresInput = qs(screen, "#egrip-expires");
  if (expiresInput) expiresInput.value = org.egrip_expires || "";
  qs(screen, "#egrip-save-date").onclick = async () => {
    try {
      await post("/api/org", {
        egrip_expires: qs(screen, "#egrip-expires").value.trim(),
      });
      info("Срок выписки сохранён.");
    } catch (error) {
      showError(error, { step: "выписка ЕГРИП" });
    }
  };
  const paintOrgFiles = (items) => {
    const host = qs(screen, "#org-files");
    if (!host) return;
    clear(host);
    if (!items || !items.length) {
      host.appendChild(el(`<p class="muted">Документов пока нет.</p>`));
      return;
    }
    for (const item of items) {
      const sizeKb = Math.max(1, Math.round((item.size || 0) / 1024));
      host.appendChild(el(`<p>${item.name} <span class="muted">· ${sizeKb} КБ</span></p>`));
    }
  };
  get("/api/org/files").then((data) => paintOrgFiles(data.files || []))
    .catch(() => paintOrgFiles([]));
  qs(screen, "#org-upload").onclick = async () => {
    const file = qs(screen, "#org-file").files[0];
    if (!file) {
      showError(new Error("Выберите файл документа."), { step: "документы организации" });
      return;
    }
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await upload("/api/org/files", form);
      paintOrgFiles(result.files || []);
      info("Документ прикреплён к организации.");
    } catch (error) {
      showError(error, { step: "документы организации" });
    }
  };
  const cancel = qs(screen, "#cancel");
  cancel.onclick = async () => {
    const fresh = await get("/api/org");
    for (const key of Object.keys(fresh.labels || {})) {
      const input = qs(screen, `#o-${key}`);
      if (input) input.value = fresh.org[key] || "";
    }
    info("Изменения отменены.");
  };
  qs(screen, "#save").onclick = async () => {
    const payload = {};
    for (const key of fields) {
      const input = qs(screen, `#o-${key}`);
      payload[key] = input.value.trim();
    }
    try {
      await post("/api/org", payload);
      info("Реквизиты сохранены.");
    } catch (error) {
      showError(error, { step: "реквизиты" });
    }
  };
}

export async function staff(screen) {
  let data = {};
  try {
    data = await get("/api/employees");
  } catch (error) {
    showError(error, { step: "сотрудники" });
    return;
  }
  const labels = data.labels || {};
  const fields = ["full_name", "position", "passport_series", "passport_number",
    "passport_issued_by", "passport_issued_at", "passport_code", "birth_date",
    "phone", "car"];
  const inputs = fields.map((key) =>
    row(labels[key] || key, `e-${key}`, "")).join("");
  screen.appendChild(el(page("Сотрудники",
    "Карточки людей: документы прикладываются к карточке и попадают " +
    "в базу знаний.", `
    <div class="card"><h3>Новый сотрудник</h3>
      <div class="form-grid">${inputs}</div>
      <button class="primary" id="add">Добавить сотрудника</button></div>
    <div class="list" id="list"></div>`)));

  async function load() {
    const host = qs(screen, "#list");
    if (!host || !host.isConnected) return;
    clear(host);
    const fresh = await get("/api/employees");
    if (!fresh.employees.length) {
      host.appendChild(el(`<p class="muted">Сотрудников пока нет.</p>`));
      return;
    }
    for (const person of fresh.employees) {
      const node = el(`<div class="item">
        <div class="body"><div class="title">${person.full_name}</div>
        <div class="sub">${person.position || "должность не указана"}</div></div>
        <div class="row"></div></div>`);
      const rowHost = qs(node, ".row");
      const docs = el(`<button>${icon("file", "icon")}Документы</button>`);
      docs.onclick = () => openPerson(person.id, person.full_name);
      const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
      remove.onclick = async () => {
        await del(`/api/employees/${person.id}`);
        info("Сотрудник убран из списка.");
        await load();
      };
      rowHost.appendChild(docs);
      rowHost.appendChild(remove);
      host.appendChild(node);
    }
  }

  async function openPerson(id, name) {
    const { modal } = await import("./ui.js");
    const data2 = await get(`/api/employees/${id}`);
    const docs = (data2.docs || []).map((doc) => `<li>${doc.title ||
      doc.doc_type || "документ"}${doc.expires_at
        ? ` · до ${doc.expires_at}` : ""}</li>`).join("");
    const box = await modal(`Сотрудник: ${name}`,
      `<ul class="guide-list">${docs || "<li>Документов нет.</li>"}</ul>
       <div class="field"><label for="doc">Файл документа</label>
       <input id="doc" type="file"></div>
       <div class="row" data-actions></div>`);
    const rowHost = qs(box, "[data-actions]");
    const attach = el(`<button class="primary">Прикрепить</button>`);
    attach.onclick = async () => {
      const file = qs(box, "#doc").files[0];
      if (!file) {
        showError(new Error("Выберите файл."), { step: "вложения" });
        return;
      }
      const form = new FormData();
      form.append("file", file);
      form.append("doc_type", "документ");
      try {
        await upload(`/api/employees/${id}/docs`, form);
        info("Документ прикреплён.");
        document.getElementById("modal").hidden = true;
        await load();
      } catch (error) {
        showError(error, { step: "вложения" });
      }
    };
    rowHost.appendChild(attach);
  }

  qs(screen, "#add").onclick = async () => {
    const payload = {};
    for (const key of fields) {
      const input = qs(screen, `#e-${key}`);
      if (input && input.value.trim()) payload[key] = input.value.trim();
    }
    if (!payload.full_name) {
      showError(new Error("Укажите ФИО сотрудника."), { step: "сотрудники" });
      return;
    }
    try {
      await post("/api/employees", payload);
      info("Сотрудник добавлен.");
      await load();
    } catch (error) {
      showError(error, { step: "сотрудники" });
    }
  };
  await load();
}

const STAMP_KINDS = [
  { kind: "stamp", title: "Печать", done: "Печать загружена." },
  { kind: "signature", title: "Подпись", done: "Подпись загружена." },
  { kind: "both", title: "Печать и подпись вместе",
    done: "Печать и подпись вместе загружены." },
];

export async function stamps(screen) {
  const state = await get("/api/stamps");
  const data = state.stamps || {};
  screen.appendChild(el(page("Печать и подпись",
    "Подходит PNG, JPG, WEBP, BMP, PDF (первая страница) или DOCX с картинкой. " +
    "Белый фон бумаги программа делает прозрачным сама. " +
    "Вариант «Печать и подпись вместе» — одна картинка на всё: " +
    "программа ставит её на место М.П. и подписи.", `
    <div class="grid two" id="grid"></div>`)));
  const grid = qs(screen, "#grid");
  for (const item of STAMP_KINDS) {
    const kind = item.kind;
    const saved = data[kind];
    const card = el(`<div class="card">
      <h3>${item.title}</h3>
      <div class="thumb-box"></div>
      <div class="field"><label for="f-${kind}">Файл</label>
        <input id="f-${kind}" type="file"
          accept="image/png,image/jpeg,image/webp,image/bmp,application/pdf,.docx"></div>
      <button class="primary" id="u-${kind}">Загрузить</button>
      <p class="muted" id="m-${kind}"></p></div>`);
    const thumb = qs(card, ".thumb-box");
    const message = qs(card, `#m-${kind}`);
    if (saved) {
      thumb.appendChild(el(`<img src="${saved.preview_dark}" alt="превью"
        style="max-width:100%;border-radius:8px;background:#0F172A">`));
      message.textContent = "Файл загружен.";
    } else {
      thumb.appendChild(el(`<p class="muted">Файла нет.</p>`));
    }
    qs(card, `#u-${kind}`).onclick = async () => {
      const file = qs(card, `#f-${kind}`).files[0];
      if (!file) {
        showError(new Error("Выберите файл: PNG, JPG, WEBP, BMP, PDF или DOCX."), {
          step: "печать и подпись",
          hint: "PDF подойдёт с первой страницы, DOCX — с картинкой внутри. "
            + "Наклон программа выровняет сама.",
        });
        return;
      }
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      try {
        await upload("/api/stamps", form);
        info(item.done);
        const fresh = await get("/api/stamps");
        const updated = fresh.stamps[kind];
        clear(thumb);
        if (updated) {
          thumb.appendChild(el(`<img src="${updated.preview_dark}" alt="превью"
            style="max-width:100%;border-radius:8px;background:#0F172A">`));
        }
        message.textContent = "Файл загружен.";
      } catch (error) {
        showError(error, { step: "печать и подпись" });
      }
    };
    grid.appendChild(card);
  }
}

export default org;
