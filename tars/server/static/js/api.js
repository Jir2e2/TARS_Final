/* Доступ к API: токен сессии, разбор ответов, событие «нужен PIN». */

const TOKEN_KEY = "tars_token";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch (error) {
    return "";
  }
}

export function setToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch (error) {
    /* приватный режим браузера: токен только на cookie */
  }
}

export function onNeedPin(handler) {
  window.addEventListener("tars:need-pin", handler);
}

function headers(options = {}) {
  const result = new Headers(options.headers || {});
  if (!result.has("Content-Type") && typeof options.body === "string") {
    result.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) {
    result.set("X-TARS-Token", token);
  }
  return result;
}

// Без тайм-аута запрос к зависшему серверу висит вечно, и экран ждёт
// вместе с ним. 120 секунд: с запасом для долгих обычных запросов
// (загрузка, отчёты), а SSE-потоки идут своим fetch в chat_stream.js.
const REQUEST_TIMEOUT_MS = 120000;

export async function request(path, options = {}) {
  let response;
  const timeoutMs = options.timeoutMs ?? REQUEST_TIMEOUT_MS;
  const signal = options.signal ||
    (timeoutMs > 0 && typeof AbortSignal !== "undefined" && AbortSignal.timeout
      ? AbortSignal.timeout(timeoutMs)
      : undefined);
  try {
    response = await fetch(path, {
      method: options.method || "GET",
      headers: headers(options),
      body: options.body,
      signal,
      credentials: "same-origin",
    });
  } catch (error) {
    if (error && error.name === "AbortError") {
      throw error;
    }
    if (error && error.name === "TimeoutError") {
      const problem = new Error(
        "Программа не ответила вовремя. Проверьте, что ТАРС запущен, и повторите."
      );
      problem.timeout = true;
      throw problem;
    }
    const problem = new Error("Нет связи с программой. Проверьте, что ТАРС запущен.");
    problem.offline = true;
    throw problem;
  }
  if (response.status === 401) {
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (data.need_pin) {
      window.dispatchEvent(new CustomEvent("tars:need-pin"));
      const problem = new Error(data.message || "Нужен PIN-код.");
      problem.need_pin = true;
      // Экран ввода PIN объясняет ситуацию сам: тост поверх него шумит.
      problem.silent = true;
      throw problem;
    }
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = { text };
    }
  }
  if (!response.ok || (data && data.ok === false)) {
    const problem = new Error(
      (data && data.message) || `Программа ответила ошибкой ${response.status}.`
    );
    problem.status = response.status;
    problem.details = data;
    throw problem;
  }
  return data === null ? {} : data;
}

export function get(path, options) {
  return request(path, { ...options, method: "GET" });
}

export function post(path, body, options) {
  return request(path, {
    ...options,
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function put(path, body, options) {
  return request(path, {
    ...options,
    method: "PUT",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function del(path, options) {
  return request(path, { ...options, method: "DELETE" });
}

export function send(path, body) {
  return request(path, {
    method: "POST",
    body,
  });
}

export function upload(path, form) {
  return request(path, { method: "POST", body: form });
}