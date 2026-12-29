/* Настройки: провайдеры и модели. Ключи показываются только маской. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info, bytes } from "./ui.js";
import { icon } from "./icons.js";

function form(providers, models) {
  return `
    <section class="panel">
      <header>
        <h1>Провайдеры и модели</h1>
        <p class="lede">Модель выбирается один раз и работает на компьютере
          и на телефоне. Ключ хранится зашифрованным, в ответах видна только маска.</p>
      </header>
      <div class="card">
        <h3>Добавить провайдера</h3>
        <div class="form-grid">
          <div class="field"><label for="p-name">Название</label>
            <input id="p-name" placeholder="RouterAI"></div>
          <div class="field"><label for="p-url">Base URL</label>
            <input id="p-url" placeholder="https://routerai.ru"></div>
          <div class="field"><label for="p-key">Ключ</label>
            <input id="p-key" type="password" placeholder="вставьте ключ"></div>
        </div>
        <button class="primary" id="p-add">Сохранить провайдера</button>
      </div>
      <h2 style="margin:16px 0 8px">Провайдеры</h2>
      <div class="list" id="providers"></div>
      <h2 style="margin:16px 0 8px">Модели</h2>
      <div class="row">
        <input id="q" placeholder="поиск модели" aria-label="Поиск модели">
        <button id="q-go">Найти</button>
        <span class="muted" id="m-count"></span>
      </div>
      <div class="list" id="models"></div>
    </section>`;
}

async function loadProviders(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/providers");
  } catch (error) {
    showError(error, { step: "провайдеры" });
    return;
  }
  if (!data.providers.length) {
    host.appendChild(el(`<p class="muted">Провайдеров пока нет.
      Добавьте первый сверху.</p>`));
    return;
  }
  for (const item of data.providers) {
    const node = el(`<div class="item">
      <div class="body">
        <div class="title">${item.name} ${item.is_active
          ? '<span class="badge ok">активный</span>'
          : '<span class="badge">выключен</span>'}</div>
        <div class="sub">${item.base_url} · ключ: ${item.key_filled
          ? item.key_mask : "не задан"}</div>
      </div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const activate = el(`<button>${icon("check", "icon")}Выбрать</button>`);
    activate.disabled = item.is_active;
    activate.onclick = async () => {
      try {
        await post(`/api/providers/${item.id}/activate`, {});
        info("Провайдер выбран.");
        await loadProviders(host);
      } catch (error) {
        showError(error, { step: "провайдеры" });
      }
    };
    const test = el(`<button>${icon("play", "icon")}Проверить</button>`);
    test.onclick = async () => {
      test.disabled = true;
      test.textContent = "Проверяю…";
      const result = await post(`/api/providers/${item.id}/test`, {})
        .catch((error) => ({ ok: false, message: error.message }));
      if (result.ok) {
        info(`Связь работает. Моделей получено: ${result.count || 0}.`);
      } else {
        showError(new Error(result.message || "Провайдер не ответил."), {
          step: "проверка провайдера",
          hint: "Проверьте ключ и Base URL. Без интернета проверка не пройдёт.",
        });
      }
      test.disabled = false;
      test.innerHTML = icon("play", "icon") + "Проверить";
      await loadModels(document.getElementById("models"), "");
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      if (!confirm("Убрать провайдера и его модели из кэша?")) return;
      await del(`/api/providers/${item.id}`);
      await loadProviders(host);
    };
    row.appendChild(activate);
    row.appendChild(test);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function loadModels(host, query) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get(`/api/models?q=${encodeURIComponent(query || "")}`);
  } catch (error) {
    showError(error, { step: "модели" });
    return;
  }
  const counter = document.getElementById("m-count");
  if (counter) counter.textContent = `найдено: ${data.count || 0}`;
  if (!data.models.length) {
    host.appendChild(el(`<p class="muted">Моделей нет. Нажмите «Проверить»
      у провайдера, чтобы загрузить список.</p>`));
    return;
  }
  for (const item of data.models.slice(0, 60)) {
    const node = el(`<div class="item">
      <div class="body">
        <div class="title">${item.name || item.model_id}</div>
        <div class="sub">${item.model_id}</div>
      </div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const choose = el(`<button class="primary">Выбрать</button>`);
    choose.onclick = async () => {
      try {
        await post("/api/models/select", { model_id: item.model_id });
        info(`Модель выбрана: ${item.model_id}. Изменение видно и на телефоне.`);
      } catch (error) {
        showError(error, { step: "модель" });
      }
    };
    row.appendChild(choose);
    host.appendChild(node);
  }
}

export default async function render(screen) {
  const node = el(form());
  screen.appendChild(node);
  await loadProviders(qs(screen, "#providers"));
  await loadModels(qs(screen, "#models"), "");

  qs(screen, "#p-add").onclick = async () => {
    const name = qs(screen, "#p-name").value.trim();
    const base_url = qs(screen, "#p-url").value.trim();
    const api_key = qs(screen, "#p-key").value.trim();
    if (!name || !base_url) {
      showError(new Error("Укажите название и Base URL провайдера."), {
        step: "провайдеры",
        hint: "Base URL берётся из личного кабинета провайдера моделей.",
      });
      return;
    }
    try {
      await post("/api/providers", { name, base_url, api_key });
      qs(screen, "#p-key").value = "";
      info("Провайдер сохранён. Нажмите «Проверить», чтобы загрузить модели.");
      await loadProviders(qs(screen, "#providers"));
    } catch (error) {
      showError(error, { step: "провайдеры" });
    }
  };

  qs(screen, "#q-go").onclick = () => {
    loadModels(qs(screen, "#models"), qs(screen, "#q").value);
  };
}