/* Общие элементы интерфейса: узлы, уведомления об ошибках, модальное окно. */

import { icon } from "./icons.js";
import { post } from "./api.js";

export function el(html) {
  const template = document.createElement("template");
  template.innerHTML = html.trim();
  return template.content.firstElementChild;
}

export function qs(scope, selector) {
  return scope.querySelector(selector);
}

export function clear(node) {
  // Узел мог пропасть: экран перерисовался, пока шёл запрос.
  if (!node) return;
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function text(value) {
  const div = document.createElement("div");
  div.textContent = value === null || value === undefined ? "" : String(value);
  return div;
}

export function bytes(value) {
  const size = Number(value || 0);
  if (size < 1024) return `${size} Б`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} КБ`;
  return `${(size / 1048576).toFixed(1)} МБ`;
}

export function toggleHidden(node, hidden) {
  node.hidden = hidden;
}

export async function copy(value) {
  const body = String(value || "");
  try {
    await navigator.clipboard.writeText(body);
    return true;
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = body;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let done = false;
    try {
      done = document.execCommand("copy");
    } catch (second) {
      done = false;
    }
    area.remove();
    return done;
  }
}

export function info(message, ms = 4000) {
  toast(message, "info", "", ms);
}

export function warn(message, ms = 7000) {
  toast(message, "warn", "", ms);
}

const liveToasts = new Map();
const handledToasts = new WeakSet();

export function toast(message, kind = "info", extra = "", ms = 5000) {
  const key = `${kind}\0${message}\0${extra}`;
  const existing = liveToasts.get(key);
  if (existing && existing.isConnected) {
    return existing;
  }
  const host = document.getElementById("toasts");
  const node = el(
    `<div class="toast ${kind}"><div class="body"></div>${extra}</div>`
  );
  node.querySelector(".body").append(text(message));
  let timer = null;
  const remove = () => {
    if (timer) clearTimeout(timer);
    timer = null;
    if (liveToasts.get(key) === node) liveToasts.delete(key);
    node.remove();
  };
  const close = el(`<button class="close" aria-label="Закрыть">` +
    `${icon("close", "icon sm")}</button>`);
  close.onclick = remove;
  node.appendChild(close);
  host.appendChild(node);
  liveToasts.set(key, node);
  if (ms) {
    timer = setTimeout(remove, ms);
  }
  return node;
}

function detailsText(problem, step, hint) {
  const lines = [
    "Что произошло: " + (problem.message || "неизвестная ошибка"),
    "Шаг: " + (step || "не указан"),
  ];
  if (problem.status) {
    lines.push("Код ответа программы: " + problem.status);
  }
  if (hint) {
    lines.push("Что делать: " + hint);
  }
  lines.push("Время: " + new Date().toLocaleString("ru-RU"));
  return lines.join("\n");
}

function reportActions(problem, step, hint, node) {
  const row = document.createElement("div");
  row.className = "actions";
  const details = document.createElement("button");
  details.textContent = "Подробности";
  details.onclick = async () => {
    const body = detailsText(problem, step, hint);
    const done = await copy(body);
    toast(done ? "Текст скопирован. Отправьте его мастеру."
               : "Не получилось скопировать. Текст показан в окне.",
           done ? "info" : "warn");
    if (!done) {
      await modal("Подробности ошибки", text(body).outerHTML);
    }
  };
  const report = document.createElement("button");
  report.textContent = "Отправить отчёт";
  report.onclick = async () => {
    const body = detailsText(problem, step, hint);
    const answer = await modal(
      "Отчёт об ошибке",
      `<p class="muted">Отчёт сохраняется в папку Data/reports либо уходит
       письмом на Яндекс.Почту. Значения ключей в отчёт не попадают.</p>
       <div class="row" data-actions></div>`
    );
    const box = qs(document.getElementById("modal-box"), "[data-actions]");
    if (!box) return;
    const save = document.createElement("button");
    save.className = "primary";
    save.textContent = "Сохранить файл";
    save.onclick = async () => {
      const result = await post("/api/report", {
        mode: "save", step, message: problem.message, details: body,
      });
      toast(result && result.message ? result.message
        : "Отчёт не сохранился. Проверьте папку Data.",
        result ? "info" : "error");
      closeModal();
    };
    const mail = document.createElement("button");
    mail.textContent = "Письмо на Яндекс.Почту";
    mail.onclick = async () => {
      const result = await post("/api/report", {
        mode: "mail", step, message: problem.message, details: body,
      });
      toast(result && result.message ? result.message
        : "Письмо не ушло. Сохраните отчёт файлом.",
        result ? "info" : "error");
      closeModal();
    };
    box.appendChild(save);
    box.appendChild(mail);
  };
  row.appendChild(details);
  row.appendChild(report);
  node.appendChild(row);
  return row;
}

export function showError(problem, options = {}) {
  if (problem && problem.silent) {
    return null;
  }
  const step = options.step || "";
  const hint = options.hint || defaultHint(problem);
  const body = problem && problem.message ? problem.message
    : "Не получилось сделать это.";
  const node = toast(body, "error", "", 15000);
  // Повторная та же ошибка возвращает тот же тост: подсказку и кнопки
  // дописываем один раз, иначе они наслаиваются копиями.
  if (handledToasts.has(node)) {
    return node;
  }
  handledToasts.add(node);
  if (hint) {
    node.appendChild(el(`<p class="muted">${hint}</p>`));
  }
  reportActions(problem || {}, step, hint, node);
  return node;
}

export function defaultHint(problem) {
  if (problem && problem.need_pin) {
    return "Введите PIN-код с экрана компьютера.";
  }
  if (problem && problem.offline) {
    return "Запустите ТАРС и обновите страницу.";
  }
  if (problem && problem.status === 401) {
    return "Откройте «Настройки → Ключи» и проверьте ключи.";
  }
  if (problem && problem.status === 429) {
    return "Подождите минуту и повторите.";
  }
  return "Повторите действие. Если ошибка повторяется, нажмите «Отправить отчёт».";
}

export async function modal(title, html) {
  const host = document.getElementById("modal");
  const box = document.getElementById("modal-box");
  if (!host || !box) {
    toast("Окно не открылось: разметка экрана не загрузилась. "
      + "Обновите страницу.", "error");
    // Отдаём узел вне DOM, иначе код вызывателя упадёт на заполнении полей.
    return el("<div></div>");
  }
  closeModal();
  box.appendChild(el(`<h2>${title}</h2>`));
  if (html) {
    box.appendChild(el(`<div class="content">${html}</div>`));
  }
  const row = el('<div class="row" style="margin-top:14px"></div>');
  const close = document.createElement("button");
  close.className = "ghost";
  close.textContent = "Закрыть";
  close.onclick = closeModal;
  row.appendChild(close);
  box.appendChild(row);
  host.hidden = false;
  return box;
}

export function closeModal() {
  const host = document.getElementById("modal");
  if (host) host.hidden = true;
  const box = document.getElementById("modal-box");
  clear(box);
}

export function spin(node, on, label = "Жду…") {
  if (on) {
    node.dataset.label = node.dataset.label || node.innerHTML;
    node.innerHTML = `${icon("refresh", "icon")}${label}`;
    node.setAttribute("aria-disabled", "true");
  } else if (node.dataset.label) {
    node.innerHTML = node.dataset.label;
    node.removeAttribute("aria-disabled");
  }
}

export function markNav(route) {
  document.querySelectorAll("[data-nav]").forEach((node) => {
    const active = node.dataset.nav === route ||
      (route === "settings" && node.dataset.nav === "settings");
    node.classList.toggle("active", Boolean(active));
  });
}