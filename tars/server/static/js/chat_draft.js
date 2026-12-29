/* Черновик чата: текст в localStorage, файлы в IndexedDB, ключ — ID чата. */

const TEXT_PREFIX = "tars:draft:text:";
const DB_NAME = "tars-drafts";
const STORE = "drafts";
let dbPromise = null;

function textKey(chatId) {
  return TEXT_PREFIX + String(chatId);
}

export function saveText(chatId, value) {
  if (!chatId) return;
  try {
    const key = textKey(chatId);
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch (error) {
    /* Приватный режим или переполнение: черновик просто не сохранится. */
  }
}

export function loadText(chatId) {
  if (!chatId) return "";
  try {
    return localStorage.getItem(textKey(chatId)) || "";
  } catch (error) {
    return "";
  }
}

export function clearText(chatId) {
  saveText(chatId, "");
}

function openDb() {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("IndexedDB недоступна"));
      return;
    }
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return dbPromise;
}

export async function saveFiles(chatId, files) {
  if (!chatId) return;
  try {
    const db = await openDb();
    const items = (files || []).map((file) => ({
      name: file.name,
      type: file.type,
      size: file.size,
      blob: file,
    }));
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put({ files: items }, String(chatId));
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } catch (error) {
    /* Нет IndexedDB: вложения живут до отправки в этом экране. */
  }
}

export async function loadFiles(chatId) {
  if (!chatId) return [];
  try {
    const db = await openDb();
    const record = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readonly");
      const request = tx.objectStore(STORE).get(String(chatId));
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    const items = (record && record.files) || [];
    return items.map((item) => new File([item.blob], item.name,
      { type: item.type || "application/octet-stream" }));
  } catch (error) {
    return [];
  }
}

export async function clearFiles(chatId) {
  if (!chatId) return;
  try {
    const db = await openDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete(String(chatId));
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } catch (error) {
    /* Нечего чистить: база не открылась. */
  }
}

export async function clearDraft(chatId) {
  clearText(chatId);
  await clearFiles(chatId);
}
