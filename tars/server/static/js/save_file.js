/* Сохранение файла с выбором места: диалог «Сохранить как» вместо тихой загрузки. */

import { el } from "./ui.js";

/* Окно «Сохранить как» есть в Chromium и в окне программы (WebView2). */
function canPick() {
  return typeof window.showSaveFilePicker === "function";
}

/* Имя файла из заголовка Content-Disposition, иначе из адреса. */
function nameFrom(response, fallback) {
  const raw = response.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(raw);
  const plain = /filename="?([^";]+)"?/i.exec(raw);
  if (encoded) return decodeURIComponent(encoded[1]);
  if (plain) return plain[1];
  return fallback || "TARS-файл";
}

/* Отмену диалога отличаем от ошибки: пользователь просто закрыл окно. */
function isAbort(error) {
  return Boolean(error) && error.name === "AbortError";
}

/**
 * Мост окна программы: настоящее системное окно «Сохранить как».
 * В веб-просмотрщике окна браузерный диалог сохранения недоступен, файл
 * молча уходил в служебную папку.
 */
export async function nativeSave(name, blob) {
  const api = window.pywebview && window.pywebview.api;
  if (!api || typeof api.save_file !== "function") return null;
  const data = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
  const saved = await api.save_file(name, data);
  if (!saved) return null;
  return { name: String(saved).split(/[\\/]/).pop() || name, size: blob.size };
}

/**
 * Скачивает файл и предлагает сохранить его в выбранную папку.
 * suggested — имя файла по умолчанию, accept — фильтр расширений.
 * Возвращает { name, size } или null, если пользователь отменил сохранение.
 */
export async function saveFile(url, options = {}) {
  const suggested = options.suggested || "TARS-файл";
  const accept = options.accept || { "application/octet-stream": [""] };
  const headers = new Headers();
  const token = localStorage.getItem("tars_token") || "";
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
  const blob = await response.blob();
  const name = nameFrom(response, suggested);
  const native = await nativeSave(name, blob);
  if (native) return native;
  if (canPick()) {
    try {
      const handle = await window.showSaveFilePicker({
        suggestedName: name,
        types: [{ description: options.description || "Файл ТАРС", accept }],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      return { name: handle.name, size: blob.size };
    } catch (error) {
      if (isAbort(error)) return null;
      // Диалог недоступен (например, отказ браузера): качаем как обычно.
    }
  }
  const objectUrl = URL.createObjectURL(blob);
  const link = el(`<a></a>`);
  link.href = objectUrl;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
  return { name, size: blob.size };
}

export { canPick };