/* Настройки: ежедневная подборка закупок. */

import { get, post, del } from "./api.js";
import { el, qs, showError, info } from "./ui.js";

const DAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

function daysHtml(schedule) {
  const chosen = new Set(String(schedule.days || "1,2,3,4,5")
    .split(",").map((part) => part.trim()).filter(Boolean));
  return DAY_NAMES.map((name, index) => {
    const day = index + 1;
    const on = chosen.has(String(day)) ? " checked" : "";
    return `<label class="day-chip"><input type="checkbox" data-day="${day}"${on}>
      ${name}</label>`;
  }).join("");
}

function shell(schedule) {
  const enabled = Boolean(schedule.enabled);
  return `<section class="panel">
    <header>
      <h1>Расписание</h1>
      <p class="lede">Программа сама собирает подборку закупок и присылает
        письмо на Яндекс.Почту в назначенное время.</p>
    </header>
    <div class="card">
      <div class="form-grid">
        <div class="field"><label for="time">Время отправки</label>
          <input id="time" value="${schedule.send_time || "09:00"}"></div>
        <div class="field"><span class="day-label">Дни недели</span>
          <div class="day-pick" role="group" aria-label="Дни недели">
            ${daysHtml(schedule)}
          </div></div>
      </div>
      <p class="muted" id="state-text">${enabled
        ? "Рассылка включена: подборка придёт в выбранные дни в указанное время."
        : "Рассылка выключена: подборки не отправляются."}</p>
      <div class="row">
        <button class="primary" id="save">Сохранить расписание</button>
        <button id="toggle">${enabled ? "Выключить рассылку" : "Включить рассылку"}</button>
      </div>
    </div>
    <div class="card"><h3>Последняя подборка</h3>
      <p id="digest" class="muted">нет данных</p></div>
    <div class="card"><h3>Действия по закупкам</h3>
      <div class="form-grid">
        <div class="field"><label for="number">Номер закупки</label>
          <input id="number" placeholder="0770100000326000123"></div>
        <div class="field"><label for="action">Действие</label>
          <select id="action">
            <option value="interest">Интересно</option>
            <option value="pack">Собрать пакет</option>
            <option value="skip">Пропустить</option>
          </select></div>
      </div>
      <button id="mark">Запомнить действие</button>
      <div class="list" id="actions" style="margin-top:10px"></div>
    </div>
  </section>`;
}

export default async function render(screen) {
  let data = {};
  try {
    data = await get("/api/schedule");
  } catch (error) {
    showError(error, { step: "расписание" });
    return;
  }
  screen.appendChild(el(shell(data.schedule || {})));
  const digest = qs(screen, "#digest");
  if (data.digest) {
    digest.textContent = `${data.digest.text || ""}`;
    digest.className = "";
  }
  const host = qs(screen, "#actions");
  const actions = data.actions || [];
  if (actions.length) {
    for (const item of actions) {
      host.appendChild(el(`<div class="item"><div class="body">
        <div class="title">Закупка ${item.tender_number}</div>
        <div class="sub">${item.action} · ${item.created_at || ""}</div>
        </div></div>`));
    }
  } else {
    host.appendChild(el(`<p class="muted">Действий пока нет.</p>`));
  }

  const readDays = () => Array.from(
    screen.querySelectorAll("[data-day]:checked")).map((box) => box.dataset.day).join(",");
  const readTime = () => qs(screen, "#time").value.trim();
  const stateText = qs(screen, "#state-text");
  const toggleButton = qs(screen, "#toggle");
  let enabledNow = Boolean(data.schedule && data.schedule.enabled);
  const paintToggle = () => {
    toggleButton.textContent = enabledNow ? "Выключить рассылку" : "Включить рассылку";
    stateText.textContent = enabledNow
      ? "Рассылка включена: подборка придёт в выбранные дни в указанное время."
      : "Рассылка выключена: подборки не отправляются.";
  };

  qs(screen, "#save").onclick = async () => {
    try {
      const result = await post("/api/schedule", {
        send_time: readTime(),
        days: readDays(),
        enabled: enabledNow,
      });
      info(result.text || "Расписание сохранено.");
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
  toggleButton.onclick = async () => {
    try {
      const result = enabledNow
        ? await del("/api/schedule")
        : await post("/api/schedule", {
            send_time: readTime(),
            days: readDays(),
            enabled: true,
          });
      enabledNow = !enabledNow;
      paintToggle();
      info(result.text || (enabledNow ? "Рассылка включена." : "Рассылка выключена."));
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
  qs(screen, "#mark").onclick = async () => {
    const number = qs(screen, "#number").value.trim();
    if (!number) {
      showError(new Error("Укажите номер закупки."), { step: "расписание" });
      return;
    }
    try {
      const result = await post("/api/schedule/action", {
        tender_number: number,
        action: qs(screen, "#action").value,
      });
      info(result.text || "Действие сохранено.");
      host.appendChild(el(`<div class="item"><div class="body">
        <div class="title">Закупка ${number}</div>
        <div class="sub">${qs(screen, "#action").value}</div>
        </div></div>`));
    } catch (error) {
      showError(error, { step: "расписание" });
    }
  };
}