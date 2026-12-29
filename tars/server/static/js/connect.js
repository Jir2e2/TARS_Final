/* Экран «Подключение телефона»: Tailscale, QR-коды, PIN. */

import { get, post } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";
import { richText } from "./text.js";

const DOWNLOAD_URL = "https://tailscale.com/download";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Подключение телефона</h1>
      <p class="lede">Телефон работает везде через бесплатный Tailscale:
        дома, на мобильном интернете, в гостях. Один раз настройте по
        трём шагам ниже — дальше просто сканируйте QR.</p>
    </header>
    <div class="card">
      <h3>Три шага</h3>
      <ol class="muted" style="margin:8px 0 0 18px;line-height:1.7">
        <li><strong>Этот компьютер.</strong> Поставьте
          <a href="${DOWNLOAD_URL}" target="_blank" rel="noopener">Tailscale</a>
          и войдите в свой аккаунт (Google, Apple или Microsoft — любой).</li>
        <li><strong>Телефон.</strong> Поставьте приложение Tailscale из
          магазина телефона, войдите в <strong>тот же аккаунт</strong>
          и включите VPN одной кнопкой.</li>
        <li><strong>Здесь.</strong> Нажмите «Показать QR-коды» ниже,
          отсканируйте QR камерой телефона и введите PIN.</li>
      </ol>
      <p class="muted">Адрес и соединение Tailscale шифрует сам:
        пароль от программы не нужен, PIN этой программы остаётся
        своей защитой на всякий случай.</p>
    </div>
    <div class="card pin-card">
      <div class="pin-label">PIN для телефона</div>
      <div class="pin-digits" id="pin-digits">••••</div>
      <p class="muted">Введите эти четыре цифры на телефоне при первом
        подключении. Дальше телефон помнит программу.</p>
    </div>
    <p class="tunnel-state" id="tailscale-state">Проверяю Tailscale…</p>
    <div class="row">
      <button class="primary" id="qr">Показать QR-коды</button>
      <button id="link-check">Проверить связь</button>
    </div>
    <div class="qr-grid" id="codes"></div>
    <div class="check-list" id="check-results" hidden></div>
    <div class="card">
      <h3>Смена PIN</h3>
      <p class="muted">PIN задаётся при первом запуске. Телефон вводит его
        один раз и получает токен сессии.</p>
      <div class="row">
        <input id="pin" inputmode="numeric" maxlength="4" placeholder="4821"
        aria-label="Новый PIN" style="max-width:160px">
        <button class="primary" id="pin-save">Сменить PIN</button>
        <span id="pin-mask" class="badge"></span>
        <span id="pin-value" class="mono"></span>
      </div>
    </div>
  </section>`;
}

// Один основной QR-код: крупный, с подписью, какой это путь к телефону.
function primaryCard(code) {
  const node = el(`<div class="qr-card">
    <div class="label"></div>
    <img alt="QR-код">
    <div class="qr-note muted"></div>
    <div class="url"></div>
  </div>`);
  node.querySelector(".label").append(document.createTextNode(
    code.kind === "tailscale" ? "QR: через Tailscale (работает везде)"
                             : "QR: по Wi-Fi (телефон в той же сети)"));
  const img = node.querySelector("img");
  img.style.maxWidth = "320px";
  img.src = code.data_url;
  node.querySelector(".qr-note").append(
    document.createTextNode(code.note || ""));
  node.querySelector(".url").append(richText(code.payload));
  return node;
}

// Адреса текстом под QR: если камера не сработала, адрес можно набрать руками.
function addressCard(codes) {
  const node = el(`<div class="card">
    <h3>Адреса компьютера</h3>
    <p class="muted">Если QR-код не открывается, введите адрес в браузере
    телефона вручную.</p>
    <div class="list" style="display:grid;gap:8px;margin-top:8px"></div>
  </div>`);
  const list = node.querySelector(".list");
  for (const item of codes) {
    const row = el(`<div class="check-row"><div class="body"><div class="url"></div></div></div>`);
    row.querySelector(".url").append(richText(item));
    list.appendChild(row);
  }
  if (!codes.length) {
    list.appendChild(el(`<p class="muted">Адреса не найдены.</p>`));
  }
  return node;
}

function checkRow(item) {
  const node = el(`<div class="check-row">
    <span class="mark"></span>
    <div class="body">
      <div class="url"></div>
      <div class="sub muted"></div>
    </div>
  </div>`);
  const mark = node.querySelector(".mark");
  mark.append(document.createTextNode(item.ok ? "✓" : "✗"));
  mark.classList.add(item.ok ? "ok" : "bad");
  node.querySelector(".url").append(richText(item.url || ""));
  node.querySelector(".sub").append(document.createTextNode(item.message || ""));
  return node;
}

function renderChecks(host, data) {
  clear(host);
  host.hidden = false;
  const lanes = [];
  if (data.lan) {
    lanes.push({ title: "Wi-Fi: телефон в той же сети", rows: data.lan });
  }
  if (data.tailscale) {
    const row = { ok: data.tailscale.ok, url: data.tailscale.url || "",
                  message: data.tailscale.message || "" };
    lanes.push({ title: "Tailscale: телефон в любой сети", rows: [row] });
  }
  for (const lane of lanes) {
    const block = el(`<div class="card">
      <h3></h3><div class="list" style="margin-top:8px"></div></div>`);
    block.querySelector("h3").append(document.createTextNode(lane.title));
    const list = block.querySelector(".list");
    for (const row of lane.rows) {
      list.appendChild(checkRow(row));
    }
    host.appendChild(block);
  }
  if (!lanes.length) {
    host.appendChild(el(`<p class="muted">Программа не вернула результат
      проверки. Нажмите «Проверить связь» снова.</p>`));
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  const host = qs(screen, "#codes");
  const tailscaleState = qs(screen, "#tailscale-state");
  const results = qs(screen, "#check-results");

  host.appendChild(el(`<div class="qr-card unavailable">
    <div class="placeholder">Нажмите «Показать QR-коды».</div></div>`));

  function tailscaleLine(state) {
    if (state.running) {
      tailscaleState.textContent = `Tailscale работает: ${state.dns || state.ips?.[0] || ""}. ` +
        "Телефон подключится из любой сети.";
      tailscaleState.className = "tunnel-state ok";
      return;
    }
    tailscaleState.textContent = state.message ||
      "Tailscale не включён. Выполните три шага выше.";
    tailscaleState.className = "tunnel-state warn";
  }

  async function showTailscale() {
    try {
      const data = await get("/api/connect/tailscale");
      tailscaleLine(data.tailscale || {});
    } catch (error) {
      tailscaleLine({ running: false, message: error.message });
    }
  }

  async function showPin() {
    try {
      const state = await get("/api/connect/pin");
      const digits = qs(screen, "#pin-digits");
      const mask = qs(screen, "#pin-mask");
      if (state.pin) {
        digits.textContent = state.pin;
        digits.classList.remove("masked");
      } else {
        digits.textContent = state.mask || "••••";
        digits.classList.add("masked");
      }
      mask.textContent = state.mask;
      if (state.pin) {
        qs(screen, "#pin-value").textContent = state.pin;
      }
    } catch (error) {
      showError(error, { step: "PIN" });
    }
  }

  async function showQr() {
    clear(host);
    try {
      const data = await get("/api/connect/qr");
      const codes = data.codes || [];
      const primary = data.primary;
      if (primary) {
        host.appendChild(primaryCard(primary));
      } else {
        const card = el(`<div class="qr-card unavailable">
          <div class="placeholder"></div></div>`);
        card.querySelector(".placeholder").append(
          document.createTextNode(data.message || ""));
        host.appendChild(card);
      }
      host.appendChild(addressCard(codes));
      const mask = qs(screen, "#pin-mask");
      mask.textContent = data.pin_mask;
      if (data.pin) {
        qs(screen, "#pin-value").textContent = data.pin;
      }
    } catch (error) {
      showError(error, { step: "подключение телефона" });
    }
  }

  async function runCheck() {
    const button = qs(screen, "#link-check");
    button.disabled = true;
    results.hidden = false;
    clear(results);
    results.appendChild(el(`<p class="muted">Проверяю связь…</p>`));
    try {
      const data = await post("/api/connect/check", {});
      renderChecks(results, data);
      info(data.message);
    } catch (error) {
      clear(results);
      showError(error, {
        step: "проверка связи",
        hint: "Проверьте Tailscale и нажмите «Проверить связь» снова.",
      });
    } finally {
      button.disabled = false;
    }
  }

  qs(screen, "#qr").onclick = showQr;
  qs(screen, "#link-check").onclick = runCheck;

  qs(screen, "#pin-save").onclick = async () => {
    const code = qs(screen, "#pin").value.trim();
    try {
      const result = await post("/api/connect/pin", { code });
      info(result.message);
      qs(screen, "#pin").value = "";
      qs(screen, "#pin-mask").textContent = result.mask;
      await showPin();
      await showQr();
    } catch (error) {
      showError(error, {
        step: "PIN",
        hint: "PIN состоит ровно из четырёх цифр, например 4821.",
      });
    }
  };

  await showPin();
  await showTailscale();
  await showQr();
}
