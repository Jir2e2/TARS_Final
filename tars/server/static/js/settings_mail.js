/* Настройки: Яндекс.Почта. Проверка входа, письма, отправка с подтверждением. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Почта</h1>
      <p class="lede">Вход по паролю приложения Яндекс.Почты. Письмо
        отправляется только после нажатия кнопки «Отправить».</p>
    </header>
    <div class="row">
      <button class="primary" id="check">Проверить подключение</button>
      <button id="inbox">Показать новые письма</button>
    </div>
    <div class="list" id="letters" style="margin-top:12px"></div>
    <div class="card">
      <h3>Закупки из писем РосТендера</h3>
      <p class="muted">Программа сама проверяет письма с сайта rostender.info.
        Новые закупки она складывает в «Настройки → Следить за закупками →
        Закупки из писем», и каждую закупку видно в чате
        «Слеждение за закупками». Каждая закупка приходит один раз.</p>
      <label class="ctx-toggle" for="tender-letters">
        <input type="checkbox" id="tender-letters">
        Показывать закупки из писем РосТендера в чате
        «Слежение за закупками»
      </label>
    </div>
    <div class="card">
      <h3>Новое письмо</h3>
      <div class="form-grid">
        <div class="field"><label for="to">Кому</label>
          <input id="to" placeholder="zakaz@example.com"></div>
        <div class="field"><label for="subject">Тема</label>
          <input id="subject"></div>
      </div>
      <div class="field"><label for="body">Текст</label>
        <textarea id="body"></textarea></div>
      <div class="row">
        <button id="preview">Показать письмо</button>
        <button class="primary" id="send">Отправить письмо</button>
      </div>
      <pre class="mono" id="out"></pre>
    </div>
    <div class="card"><h3>Ключи почты</h3>
      <p class="muted">Адрес и пароль приложения меняются в разделе
        «Настройки → Ключи». Значения хранятся зашифрованными,
        в ответах видна только маска.</p>
      <div id="keys"></div></div>
  </section>`;
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  let settings = {};
  try {
    settings = await get("/api/settings");
  } catch (error) {
    showError(error, { step: "настройки" });
  }
  const keys = qs(screen, "#keys");
  for (const item of (settings.settings ? settings.settings.keys : []) || []) {
    if (item.name.includes("YANDEX")) {
      keys.appendChild(el(`<p>${item.name}: ${item.filled
        ? `<span class="badge ok">${item.mask}</span>`
        : '<span class="badge bad">не задан</span>'}</p>`));
    }
  }

  const letters = qs(screen, "#tender-letters");
  const saved = settings.settings ? settings.settings.tender_letters : "";
  letters.checked = saved === "1";
  letters.onchange = async () => {
    try {
      const result = await post("/api/settings/tender-letters",
        { enabled: letters.checked });
      info(result.text || "Настройка писем сохранена.");
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
      letters.checked = saved === "1";
    }
  };

  qs(screen, "#check").onclick = async () => {
    try {
      const result = await post("/api/mail/check", { mode: "connection" });
      info(result.text || "Подключение работает.");
    } catch (error) {
      showError(error, {
        step: "почта",
        hint: "Создайте пароль приложения в Яндекс.Почте и сохраните его "
          + "в «Настройки → Ключи».",
      });
    }
  };

  qs(screen, "#inbox").onclick = async () => {
    const host = qs(screen, "#letters");
    if (!host || !host.isConnected) return;
    clear(host);
    try {
      const result = await post("/api/mail/check", { mode: "inbox", limit: 10 });
      const letters = result.letters || [];
      if (!letters.length) {
        host.appendChild(el(`<p class="muted">Новых писем нет.</p>`));
        return;
      }
      for (const letter of letters) {
        const node = el(`<div class="item"><div class="body">
          <div class="title"></div><div class="sub"></div></div></div>`);
        node.querySelector(".title").append(
          document.createTextNode(letter.subject || "Без темы"));
        node.querySelector(".sub").append(document.createTextNode(
          `${letter.from || ""} · ${letter.date || ""}`));
        host.appendChild(node);
      }
    } catch (error) {
      showError(error, { step: "почта" });
    }
  };

  qs(screen, "#preview").onclick = async () => {
    try {
      const result = await post("/api/mail/preview", {
        to: qs(screen, "#to").value.trim(),
        subject: qs(screen, "#subject").value.trim(),
        body: qs(screen, "#body").value,
      });
      qs(screen, "#out").textContent = result.text;
    } catch (error) {
      showError(error, { step: "письмо" });
    }
  };

  qs(screen, "#send").onclick = async () => {
    const to = qs(screen, "#to").value.trim();
    const subject = qs(screen, "#subject").value.trim();
    const body = qs(screen, "#body").value;
    if (!to || !body.trim()) {
      showError(new Error("Заполните адрес и текст письма."), {
        step: "письмо",
        hint: "Программа не отправит письмо с пустым текстом.",
      });
      return;
    }
    const { modal } = await import("./ui.js");
    const dialog = await modal("Отправить письмо?",
      `<p class="muted">Кому: ${to}</p>
       <p class="muted">Тема: ${subject || "Без темы"}</p>
       <p>Программа отправит письмо сразу после нажатия кнопки.</p>
       <div class="row" data-actions></div>`);
    const rowHost = qs(dialog, "[data-actions]");
    const confirm = el(`<button class="primary">Отправить</button>`);
    confirm.onclick = async () => {
      try {
        const result = await post("/api/mail/send", { to, subject, body });
        info(result.text || "Письмо отправлено.");
        document.getElementById("modal").hidden = true;
      } catch (error) {
        showError(error, { step: "письмо" });
      }
    };
    rowHost.appendChild(confirm);
  };
}