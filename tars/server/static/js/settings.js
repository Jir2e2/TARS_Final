/* Экран настроек: разделы и загрузка нужного модуля. */

import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";
import { get } from "./api.js";

const SECTIONS = [
  { id: "providers", title: "Провайдеры и модели", icon: "settings",
    hint: "Ключи, Base URL, список моделей, выбор активной",
    load: () => import("./settings_providers.js") },
  { id: "keys", title: "Ключи", icon: "settings",
    hint: "Ключ RouterAI, ключ РосТендера, почта Яндекс",
    load: () => import("./settings_keys.js") },
  { id: "memory", title: "Память и навыки", icon: "box",
    hint: "Правила оформления и навыки SKILL.md",
    load: () => import("./settings_memory.js") },
  { id: "commands", title: "Команды", icon: "play",
    hint: "Свои команды для чата: имя и что делать",
    load: () => import("./settings_commands.js") },
  { id: "org", title: "Организация", icon: "file",
    hint: "Реквизиты ИП и выписка ЕГРИП",
    load: () => import("./settings_data.js") },
  { id: "staff", title: "Сотрудники", icon: "shield",
    hint: "Карточки людей и их документы",
    load: () => import("./settings_data.js") },
  { id: "stamps", title: "Печать и подпись", icon: "edit",
    hint: "Прозрачные PNG для документов",
    load: () => import("./settings_data.js") },
  { id: "stock", title: "Склад", icon: "box",
    hint: "Остатки расходников и сверка со сметами",
    load: () => import("./settings_stock.js") },
  { id: "tenders", title: "Тендеры", icon: "search",
    hint: "Лимиты, шаблоны и поиск закупок",
    load: () => import("./settings_tenders.js") },
  { id: "watches", title: "Следить за закупками", icon: "search",
    hint: "Новые закупки по вашим словам и шаблонам",
    load: () => import("./settings_watches.js") },
  { id: "mail", title: "Почта", icon: "mail",
    hint: "Яндекс.Почта: вход, письма, отправка",
    load: () => import("./settings_mail.js") },
  { id: "schedule", title: "Расписание", icon: "calendar",
    hint: "Ежедневная подборка закупок",
    load: () => import("./settings_schedule.js") },
  { id: "connect", title: "Подключение телефона", icon: "phone",
    hint: "Tailscale, QR-коды, PIN",
    load: () => import("./connect.js") },
  { id: "backup", title: "Резервная копия", icon: "download",
    hint: "Скопировать и восстановить все данные программы",
    load: () => import("./settings_backup.js") },
  { id: "about", title: "О программе", icon: "help",
    hint: "Версия, порт, папка данных, журнал ошибок",
    load: () => import("./settings_about.js") },
];

/* «Путь через чат»: фраза, которая делает то же, что и раздел настроек. */
const CHAT_HINTS = {
  providers: "подключи провайдера RouterAI",
  keys: "вставлю ключ следующим сообщением",
  memory: "запомни правило: шрифт 14",
  commands: "запомни команду недельная отчётность",
  org: "покажи реквизиты организации",
  staff: "добавь сотрудника Иванов Иван Иванович",
  stamps: "добавь печать и подпись",
  stock: "сколько осталось медной трубки",
  tenders: "найди закупки на обслуживание кондиционеров",
  watches: "следи за закупками на кондиционеры",
  mail: "проверь почту",
  schedule: "включи ежедневную подборку в 9:00",
  connect: "покажи QR для телефона",
  backup: "сделай резервную копию",
  about: "где хранятся данные программы",
};

export function sectionTitles() {
  return SECTIONS.map((item) => item.title);
}

function sectionFromHash() {
  const hash = location.hash.replace(/^#\/?/, "");
  const parts = hash.split("/");
  return parts[1] || "";
}

/* Обращение к разделу по адресу: «#/settings/sessions/12» — сессия 12. */
function subFromHash() {
  const hash = location.hash.replace(/^#\/?/, "");
  return hash.split("/").slice(2).join("/");
}

/* Фраза уходит в чат: событие заполняет поле ввода, адрес открывает чат. */
function sayInChat(phrase) {
  if (window.tarsAsk) {
    // app.js сам решает: чат открыт сейчас или фраза ждёт его открытия.
    window.tarsAsk(phrase);
    return;
  }
  window.dispatchEvent(new CustomEvent("tars:fill", { detail: phrase }));
  location.hash = "#/chat";
}

function index(screen) {
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Настройки</h1>
        <p class="lede">Настройки одни на компьютер и телефон: изменения
          видны сразу на обоих. Раздел «Справка» открывается отдельным экраном.</p>
      </header>
      <div class="sections" id="sections"></div>
    </section>`));
  const host = qs(screen, "#sections");
  for (const section of SECTIONS) {
    // Карточка — div, а не button: внутри живёт вторая кнопка «Сказать в чате».
    const phrase = CHAT_HINTS[section.id] || "";
    const card = el(`<div class="card" style="cursor:pointer">
      <h3>${icon(section.icon, "icon")} ${section.title}</h3>
      <p class="muted">${section.hint}</p>
      <p class="muted" style="margin:6px 0 8px;overflow-wrap:anywhere">Или скажите в чате: "${phrase}"</p>
      <div class="row">
        <button style="min-height:40px;padding:7px 12px;font-size:13px">Сказать в чате</button>
      </div>
    </div>`);
    const say = qs(card, "button");
    say.onclick = (event) => {
      event.stopPropagation();
      sayInChat(phrase);
    };
    card.onclick = () => {
      if (section.href) {
        location.hash = section.href;
        return;
      }
      location.hash = `#/settings/${section.id}`;
    };
    host.appendChild(card);
  }
}

export default async function render(screen, state) {
  const section = sectionFromHash();
  if (!section) {
    index(screen);
    return;
  }
  const found = SECTIONS.find((item) => item.id === section);
  if (!found) {
    info("Такого раздела настроек нет. Выберите раздел из списка.");
    location.hash = "#/settings";
    index(screen);
    return;
  }
  if (found.href) {
    location.hash = found.href;
    return;
  }
  const module = await found.load();
  const renderer = module[found.id] || module.default || module.render;
  await renderer(screen, state, found, subFromHash());
}

export async function keysStatus() {
  return get("/api/settings");
}