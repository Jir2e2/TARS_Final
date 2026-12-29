/* Карточки чата: сообщения, живые шаги, размышления, подтверждения, файлы. */

import { el, qs, text, bytes, showError } from "./ui.js";
import { icon } from "./icons.js";
import { saveFile } from "./save_file.js";
import { richText } from "./text.js";

/* Разбор адресов живёт в text.js: одна функция на весь интерфейс. */
export { plainText, richText } from "./text.js";

export function messageNode(kind, body, who, attachments) {
  // kind приходит как «user» / «assistant»: класс задаёт сторону в CSS.
  const classes = new Set(["msg", kind === "user" ? "user" : "agent", kind]);
  const node = el(`<div class="${[...classes].join(" ")}"></div>`);
  if (who) {
    node.appendChild(el(`<span class="who"></span>`)).append(text(who));
  }
  const content = el('<div class="content"></div>');
  content.append(richText(body));
  node.appendChild(content);
  if (attachments && attachments.length) {
    const row = el(`<div class="files"></div>`);
    for (const name of attachments) {
      const chip = el(`<span class="chip"></span>`);
      chip.append(text(name));
      row.appendChild(chip);
    }
    node.appendChild(row);
  }
  return node;
}

export function liveBlock(title = "Шаги агента") {
  const node = el(`<details class="msg live">
    <summary>${title}</summary>
    <div class="lines"></div>
  </details>`);
  return node;
}

/* Одна тихая строка свода: «Шаги агента: N», где N — число строк внутри. */
function refreshSummary(block, title) {
  const summary = block.querySelector("summary");
  const host = block.querySelector(".lines");
  if (!summary || !host) return;
  summary.textContent = `${title}: ${host.querySelectorAll(".line").length}`;
}

export function addLiveLine(block, line, kind = "", title = "Шаги агента") {
  const host = block.querySelector(".lines");
  if (!host) return;
  const item = el(`<div class="line ${kind}"></div>`);
  // Строка свода приходит от инструмента: адреса в выводе делаем ссылками.
  item.append(richText(line));
  host.appendChild(item);
  host.scrollTop = host.scrollHeight;
  refreshSummary(block, title);
  return item;
}

export function thinkBlock(body) {
  const short = String(body || "").trim();
  const node = el(`<details class="msg think">
    <summary>Размышления агента</summary>
    <div class="content"></div>
  </details>`);
node.querySelector(".content").append(richText(short));
  return node;
}

/* Вопрос агенту: кнопки вариантов, свободный ответ и отправка в /api/chat/answer. */
export function errorNode(message) {
  const node = el(`<div class="msg error">${icon("alert", "icon")}</div>`);
  node.appendChild(text(message));
  node.style.background = "#2A1518";
  node.style.color = "#FFB4B4";
  return node;
}

/* Карточка готового файла: превью, имя, размер и кнопки действий. */
export function artifactNode(item, handlers = {}) {
  const node = el(`<div class="artifact">
    <div class="thumb"></div>
    <div class="body">
      <div class="name"></div>
      <div class="meta muted"></div>
      <div class="actions"></div>
    </div>
  </div>`);
  const name = String(item.title || item.file_name || "Файл");
  node.querySelector(".name").append(text(name));
  const kind = String(item.kind || "").toUpperCase();
  const size = Number(item.size || 0);
  const sizeText = size >= 1024 * 1024
    ? `${(size / 1024 / 1024).toFixed(1)} МБ`
    : size >= 1024 ? `${Math.ceil(size / 1024)} КБ` : "";
  node.querySelector(".meta").append(
    text([kind, sizeText].filter(Boolean).join(" · ")));
  const thumb = node.querySelector(".thumb");
  if (item.preview) {
    const img = el(`<img alt="превью файла">`);
    img.src = item.preview;
    img.onerror = () => thumb.classList.add("no-preview");
    thumb.appendChild(img);
  } else {
    thumb.classList.add("no-preview");
  }
  const actions = node.querySelector(".actions");
  const preview = el(`<button>Превью</button>`);
  preview.onclick = () => {
    if (handlers.preview) handlers.preview(item);
    else if (item.preview) window.open(item.preview, "_blank");
  };
  const download = el(`<button>Скачать</button>`);
  download.onclick = () => {
    if (handlers.download) handlers.download(item);
    else if (item.download) window.open(item.download, "_blank");
  };
  const open = el(`<button>Открыть</button>`);
  open.onclick = () => {
    if (handlers.open) handlers.open(item);
    else if (item.download) window.open(item.download, "_blank");
  };
  actions.appendChild(preview);
  actions.appendChild(download);
  actions.appendChild(open);
  return node;
}

export async function artifactCards(host, chatId, seen, handlers = {}) {
  if (!chatId) return [];
  const { get } = await import("./api.js");
  let data = {};
  try {
    data = await get(`/api/artifacts?chat_id=${chatId}&limit=20`);
  } catch (error) {
    return [];
  }
  const items = data.artifacts || [];
  for (const item of items) {
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    host.appendChild(artifactNode(item, handlers));
  }
  return items;
}

export { qs };
