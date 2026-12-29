/* Экспорт переписки в Markdown: сохранение с выбором места. */

import { getToken } from "./api.js";
import { el } from "./ui.js";

const MARKDOWN_TYPE = "text/markdown;charset=utf-8";

/* base64 по кускам: длинная переписка не влезает в один вызов btoa. */
function base64(buffer, chunk = 0x8000) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/**
 * Скачивает Markdown и предлагает сохранить его с выбором места.
 * filename — имя файла по умолчанию, url — адрес export.md.
 * В окне программы открывается системный диалог «Сохранить как»,
 * в браузере файл уходит в обычное скачивание.
 * Возвращает { name, path } или null, если пользователь отменил сохранение.
 */
export async function save_markdown(filename, url) {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("X-TARS-Token", token);
  const response = await fetch(url, { credentials: "same-origin", headers });
  if (!response.ok) {
    let message = "";
    try {
      const data = await response.json();
      message = data && data.message ? data.message : "";
    } catch (error) {
      message = "";
    }
    throw new Error(message || `Программа ответила ошибкой ${response.status}.`);
  }
  const buffer = await response.arrayBuffer();
  const api = window.pywebview && window.pywebview.api;
  if (api && typeof api.save_file === "function") {
    const saved = await api.save_file(filename, base64(buffer));
    if (!saved) return null;
    return { name: filename, path: String(saved) };
  }
  const blob = new Blob([buffer], { type: MARKDOWN_TYPE });
  const objectUrl = URL.createObjectURL(blob);
  const link = el("<a></a>");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
  return { name: filename };
}