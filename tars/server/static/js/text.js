/* Текст сообщений: разбор адресов и сборка узлов. innerHTML не используем:
   текст приходит от модели и от пользователя, поэтому узлы собираем только
   из createTextNode и createElement. */

import { showError } from "./ui.js";

/* Модель иногда пишет markdown: убираем метки, слова текста остаются. */
export function plainText(body) {
  return String(body || "")
    .replace(/\*\*/g, "")
    .replace(/__/g, "")
    .replace(/^#{1,6}[ \t]*/gm, "")
    .replace(/^([ \t]*)[-*][ \t]+/gm, "$1• ");
}

/* Ответ модели приходит текстом: без разбора адресов ссылки не нажать. */
const URL_RE =
  /(?:https?:\/\/|www\.)[^\s<>"'()]+|(?:[a-z0-9а-я-]+\.)+(?:ru|com|org|net|by|kz|info|gov|edu|io|dev|ai|me|app|pro|online|store|рф)(?:\/[^\s<>"'()]*)?|\/api\/[^\s<>"'()]+/gi;
const TRAILING = /[.,;:!?]+$/;
/* Длинный адрес в подписи обрезаем: полный остаётся в title и в href. */
const LABEL_LIMIT = 60;

function label(raw) {
  if (raw.length <= LABEL_LIMIT) return raw;
  return `${raw.slice(0, LABEL_LIMIT - 15)}…${raw.slice(-14)}`;
}

/**
 * Текст разобран на части: обычный текст и ссылки.
 * Функция чистая: её проверяет скрипт без браузера.
 */
export function textParts(body) {
  const text = plainText(body);
  const parts = [];
  let last = 0;
  URL_RE.lastIndex = 0;
  let match = URL_RE.exec(text);
  while (match !== null) {
    const start = match.index;
    if (start > last) parts.push({ kind: "text", value: text.slice(last, start) });
    let raw = match[0];
    let tail = "";
    const trimmed = TRAILING.exec(raw);
    if (trimmed) {
      tail = trimmed[0];
      raw = raw.slice(0, -tail.length);
    }
    if (raw) {
      const local = raw.startsWith("/");
      parts.push({
        kind: "link",
        value: label(raw),
        href: local ? raw : (raw.startsWith("http") ? raw : `https://${raw}`),
        // Ссылки на файлы программы (/api/...) скачиваются через saveFile:
        // так работает и с телефона.
        download: local,
        title: raw.length > LABEL_LIMIT ? raw : "",
      });
    }
    if (tail) parts.push({ kind: "text", value: tail });
    last = start + match[0].length;
    match = URL_RE.exec(text);
  }
  if (last < text.length) parts.push({ kind: "text", value: text.slice(last) });
  return parts;
}

/**
 * Текст ответа со ссылками: адреса становятся кликабельными.
 * Внешние ссылки открываются в новой вкладке, ссылки на файлы программы
 * (/api/...) скачиваются через saveFile.
 */
export function richText(body) {
  const fragment = document.createDocumentFragment();
  for (const part of textParts(body)) {
    if (part.kind !== "link") {
      fragment.append(part.value);
      continue;
    }
    const link = document.createElement("a");
    link.href = part.href;
    link.textContent = part.value;
    link.className = "link";
    if (part.title) link.title = part.title;
    if (part.download) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        import("./save_file.js").then(({ saveFile }) =>
          saveFile(part.href, { description: "Файл ТАРС" })
        ).catch((error) => showError(error, { step: "файлы" }));
      });
    } else {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    fragment.append(link);
  }
  return fragment;
}