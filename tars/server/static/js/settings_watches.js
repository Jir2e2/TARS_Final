/* Настройки: слежение за закупками по словам и шаблонам. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info, spin } from "./ui.js";
import { icon } from "./icons.js";

function text(value) {
  const node = document.createElement("div");
  node.textContent = value === null || value === undefined ? "" : String(value);
  return node;
}

function letterTitle(card) {
  return card.title || `Закупка №${card.number || "—"}`;
}

function letterSub(card) {
  const parts = [];
  parts.push(`№ ${card.number || "—"}`);
  parts.push(`цена: ${card.price || "—"}`);
  parts.push(`срок: ${card.deadline || "—"}`);
  parts.push(`добавлена: ${card.created_at || "—"}`);
  if (card.verdict_kind) {
    parts.push(`вердикт: ${card.verdict_kind}`);
  }
  if (card.asked_to) {
    parts.push(`письмо заказчику: ${card.asked_to}`);
  }
  return parts.join(" · ");
}

/* Строка списка писем: текст карточки и вердикт показываем в той же строке. */
function letterRow(card) {
  const node = el(`<div class="item" style="align-items:flex-start"><div class="body">
    <div class="title"></div><div class="sub"></div>
    <pre class="mono" hidden style="white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 0"></pre></div>
    <div class="row"></div></div>`);
  qs(node, ".title").appendChild(text(letterTitle(card)));
  const sub = qs(node, ".sub");
  sub.appendChild(text(letterSub(card)));
  const out = qs(node, "pre");
  const rowHost = qs(node, ".row");
  const open = el(`<button>${icon("external", "icon")}Карточка</button>`);
  open.onclick = async () => {
    spin(open, true, "Читаю…");
    try {
      const fresh = await get(`/api/rostender/tender/${card.number}`);
      out.textContent = fresh.text;
      out.hidden = false;
      info(fresh.text.slice(0, 400));
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
    } finally {
      spin(open, false);
    }
  };
  const ask = el(`<button class="primary">Разобрать</button>`);
  ask.onclick = async () => {
    spin(ask, true, "Разбираю…");
    try {
      const result = await post("/api/tender-letters/analyze",
        { number: card.number });
      out.textContent = result.text;
      out.hidden = false;
      const fresh = await get("/api/tender-letters");
      const row = (fresh.cards || []).find(
        (item) => String(item.number) === String(card.number));
      if (row) {
        clear(sub);
        sub.appendChild(text(letterSub(row)));
      }
      info("Разбор готов. Вердикт записан в список.");
    } catch (error) {
      const details = error && error.details;
      if (details && details.text) {
        out.textContent = details.text;
        out.hidden = false;
        info("Разбор закончен: вердикт записан в список.");
        const fresh = await get("/api/tender-letters");
        const row = (fresh.cards || []).find(
          (item) => String(item.number) === String(card.number));
        if (row) {
          clear(sub);
          sub.appendChild(text(letterSub(row)));
        }
      } else {
        showError(error, { step: "разбор закупки из письма" });
      }
    } finally {
      spin(ask, false);
    }
  };
  const letter = el(`<button>Спросить заказчика</button>`);
  letter.onclick = async () => {
    spin(letter, true, "Отправляю…");
    try {
      const result = await post("/api/tender-letters/ask",
        { number: card.number });
      out.textContent = result.text;
      out.hidden = false;
      const fresh = await get("/api/tender-letters");
      const row = (fresh.cards || []).find(
        (item) => String(item.number) === String(card.number));
      if (row) {
        clear(sub);
        sub.appendChild(text(letterSub(row)));
      }
      info(result.text || "Письмо отправлено.");
    } catch (error) {
      const details = error && error.details;
      if (details && details.text) {
        out.textContent = details.text;
        out.hidden = false;
        info(details.text);
      } else {
        showError(error, { step: "письмо заказчику" });
      }
    } finally {
      spin(letter, false);
    }
  };
  rowHost.appendChild(open);
  rowHost.appendChild(ask);
  rowHost.appendChild(letter);
  return node;
}

function watchTitle(watch) {
  return watch.name || watch.query || "Слежение";
}

function watchSub(watch) {
  const parts = [];
  parts.push(watch.query ? `слова: ${watch.query}` : `шаблон: ${watch.template_id}`);
  if (watch.region) parts.push(`регион: ${watch.region}`);
  parts.push(watch.frequency_label);
  parts.push(watch.email ? "письмо включено" : "только чат");
  parts.push(`проверка: ${watch.last_run_text}`);
  parts.push(`новых тогда: ${watch.new_count}`);
  parts.push(`в базе: ${watch.seen_count}`);
  return parts.join(" · ");
}

function shell() {
  return `<section class="panel">
    <header>
      <h1>Следить за закупками</h1>
      <p class="lede">Программа сама проверяет ваш шаблон или слова по расписанию
        и присылает новые закупки сообщением в чат «Слежение за закупками».
        Проверка по шаблону работает всегда, по словам — если площадка
        отвечает на словесный поиск.
        Новые закупки появляются в шаблоне сами, добавлять вручную ничего не нужно.
        С галочкой «Письмо» новости уходят и на Яндекс.Почту.</p>
    </header>
    <div class="card">
      <h3>Новая слежка</h3>
      <div class="form-grid">
        <div class="field"><label for="w-name">Название</label>
          <input id="w-name" placeholder="Кабель для подстанций"></div>
        <div class="field"><label for="w-query">Слова поиска</label>
          <input id="w-query" placeholder="кабель"></div>
        <div class="field"><label for="w-template">Номер шаблона</label>
          <input id="w-template" placeholder="7"></div>
        <div class="field"><label for="w-region">Регион (необязательно)</label>
          <input id="w-region" placeholder="Москва"></div>
        <div class="field"><label for="w-frequency">Частота проверки</label>
          <select id="w-frequency">
            <option value="daily">Раз в день</option>
            <option value="hourly">Каждый час</option>
          </select></div>
      </div>
      <div class="field"><label for="w-email">Письмо на Яндекс.Почту</label>
        <select id="w-email">
          <option value="0">Не присылать</option>
          <option value="1">Присылать</option>
        </select></div>
      <button class="primary" id="w-add">Следить</button>
      <p class="muted">Надёжный путь это шаблон поиска: проверка по номеру
        шаблона работает всегда. Слежение по словам срабатывает, только если
        площадка отвечает на словесный поиск. Шаблон создаётся на РосТендере:
        Профиль → шаблоны.
        Добавлять закупки в шаблон вручную не нужно: площадка делает это сама.</p>
    </div>
    <div class="list" id="w-list" style="margin-top:12px"></div>
    <div class="card">
      <h3>Закупки из писем РосТендера</h3>
      <p class="muted">Программа сама читает письма с сайта rostender.info.
        Новые закупки попадают в этот список, добавлять вручную ничего
        не нужно. Чтение писем включается в «Настройки → Почта».</p>
      <div class="list" id="t-list"></div>
      <label class="ctx-toggle" for="t-auto">
        <input type="checkbox" id="t-auto">
        Разбирать новые закупки из писем самому: автоматический разбор
        тратит запросы модели
      </label>
    </div>
  </section>`;
}

async function loadLetters(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/tender-letters");
  } catch (error) {
    showError(error, { step: "письма РосТендера" });
    return;
  }
  const cards = data.cards || [];
  if (!cards.length) {
    host.appendChild(el(`<p class="muted">Закупок из писем пока нет. Программа
      сама читает письма с сайта rostender.info, список заполнится сам.
      Чтение писем включается в «Настройки → Почта».</p>`));
    return;
  }
  for (const card of cards) {
    host.appendChild(letterRow(card));
  }
}

async function loadAuto(box) {
  let data = {};
  try {
    data = await get("/api/tender-letters/settings");
  } catch (error) {
    showError(error, { step: "письма РосТендера" });
    return;
  }
  box.checked = Boolean(data.auto);
}

async function load(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/watches");
  } catch (error) {
    showError(error, { step: "слежение" });
    return;
  }
  if (!data.watches.length) {
    host.appendChild(el(`<p class="muted">Слежений пока нет. Заполните номер
      шаблона или слова поиска и нажмите «Следить». Проверка по шаблону
      работает всегда, по словам — если площадка отвечает.</p>`));
    return;
  }
  for (const watch of data.watches) {
    const node = el(`<div class="item"><div class="body"></div>
      <div class="row"></div></div>`);
    const body = qs(node, ".body");
    const title = document.createElement("div");
    title.className = "title";
    title.appendChild(text(watchTitle(watch)));
    const badge = document.createElement("span");
    badge.className = watch.active ? "badge ok" : "badge warn";
    badge.textContent = watch.active ? "следит" : "на паузе";
    title.appendChild(badge);
    body.appendChild(title);
    const sub = document.createElement("div");
    sub.className = "sub";
    sub.appendChild(text(watchSub(watch)));
    body.appendChild(sub);
    const rowHost = qs(node, ".row");
    const pause = el(`<button>${watch.active ? "Пауза" : "Возобновить"}</button>`);
    pause.onclick = async () => {
      try {
        const result = await put(`/api/watches/${watch.id}`, {
          active: !watch.active,
        });
        info(result.text || "Слежение обновлено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    const mail = el(`<button>${watch.email ? "Без письма" : "С письмом"}</button>`);
    mail.onclick = async () => {
      try {
        const result = await put(`/api/watches/${watch.id}`, {
          email: !watch.email,
        });
        info(result.text || "Слежение обновлено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}</button>`);
    remove.onclick = async () => {
      try {
        const result = await del(`/api/watches/${watch.id}`);
        info(result.text || "Слежение удалено.");
        await load(host);
      } catch (error) {
        showError(error, { step: "слежение" });
      }
    };
    rowHost.appendChild(pause);
    rowHost.appendChild(mail);
    rowHost.appendChild(remove);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#w-list");
  await load(host);
  const lettersHost = qs(screen, "#t-list");
  await loadLetters(lettersHost);
  const auto = qs(screen, "#t-auto");
  await loadAuto(auto);
  let savedAuto = auto.checked;
  auto.onchange = async () => {
    try {
      const result = await post("/api/tender-letters/settings",
        { auto: auto.checked });
      savedAuto = Boolean(result.auto);
      auto.checked = savedAuto;
      info(result.text || "Настройка писем сохранена.");
    } catch (error) {
      showError(error, { step: "письма РосТендера" });
      auto.checked = savedAuto;
    }
  };
  qs(screen, "#w-add").onclick = async () => {
    const name = qs(screen, "#w-name").value.trim();
    const query = qs(screen, "#w-query").value.trim();
    const templateId = qs(screen, "#w-template").value.trim();
    if (!query && !templateId) {
      showError(new Error("Напишите слова поиска или укажите номер шаблона."),
                { step: "слежение" });
      return;
    }
    try {
      const result = await post("/api/watches", {
        name,
        query,
        template_id: templateId,
        region: qs(screen, "#w-region").value.trim(),
        frequency: qs(screen, "#w-frequency").value,
        email: qs(screen, "#w-email").value === "1",
      });
      info(result.text || "Слежение сохранено.");
      qs(screen, "#w-name").value = "";
      qs(screen, "#w-query").value = "";
      qs(screen, "#w-template").value = "";
      await load(host);
    } catch (error) {
      showError(error, { step: "слежение" });
    }
  };
}