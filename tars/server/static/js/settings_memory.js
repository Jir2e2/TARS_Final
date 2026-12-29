/* Настройки: память и навыки. Правила оформления и файлы SKILL.md. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Память и навыки</h1>
        <p class="lede">Правило запоминается навсегда и работает в каждом
          документе. Навык — это текст с названием, как файл SKILL.md.</p>
      </header>
      <div class="card">
        <h3>Новое правило</h3>
        <div class="field"><label for="rule">Текст правила</label>
          <textarea id="rule" placeholder="шрифт Times New Roman 14, поля 20 мм"></textarea></div>
        <button class="primary" id="rule-add">Запомнить правило</button>
        <p class="muted">То же самое работает голосом в чате:
          «Запомни правило: шрифт 14».</p>
      </div>
      <h2 style="margin:16px 0 8px">Правила</h2>
      <div class="list" id="rules"></div>
      <h2 style="margin:16px 0 8px">Навыки</h2>
      <div class="row">
        <button id="skill-new">Добавить навык</button>
        <button id="prompt">Показать промпт</button>
      </div>
      <div class="list" id="skills" style="margin-top:10px"></div>
    </section>`;
}

async function loadRules(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/memory/rules?enabled_only=false");
  } catch (error) {
    showError(error, { step: "память" });
    return;
  }
  if (!data.rules.length) {
    host.appendChild(el(`<p class="muted">Правил пока нет.</p>`));
    return;
  }
  for (const rule of data.rules) {
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
      <div class="sub">источник: ${rule.source || "чат"} · ${rule.created_at || ""}</div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(rule.text));
    const row = qs(node, ".row");
    const toggle = el(`<button>${rule.enabled ? "Выключить" : "Включить"}</button>`);
    toggle.onclick = async () => {
      await put(`/api/memory/rules/${rule.id}`, { enabled: !rule.enabled });
      await loadRules(host);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      await del(`/api/memory/rules/${rule.id}`);
      await loadRules(host);
    };
    row.appendChild(toggle);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function loadSkills(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/memory/skills");
  } catch (error) {
    showError(error, { step: "навыки" });
    return;
  }
  if (!data.skills.length) {
    host.appendChild(el(`<p class="muted">Навыков пока нет. Добавьте первый.</p>`));
    return;
  }
  for (const skill of data.skills) {
    const node = el(`<div class="item">
      <div class="body"><div class="title">${skill.name}</div>
      <div class="sub">${skill.enabled ? "включён" : "выключен"} · ${
        (skill.content || "").slice(0, 120)}</div></div>
      <div class="row"></div>
    </div>`);
    const row = qs(node, ".row");
    const edit = el(`<button>${icon("edit", "icon")}Править</button>`);
    edit.onclick = () => editSkill(skill, host);
    const toggle = el(`<button>${skill.enabled ? "Выключить" : "Включить"}</button>`);
    toggle.onclick = async () => {
      await put(`/api/memory/skills/${skill.id}`, { enabled: !skill.enabled });
      await loadSkills(host);
    };
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      await del(`/api/memory/skills/${skill.id}`);
      await loadSkills(host);
    };
    row.appendChild(edit);
    row.appendChild(toggle);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function editSkill(skill, host) {
  const { modal } = await import("./ui.js");
  const fresh = !skill.id;
  const box = await modal(
    `Навык: ${skill.name}`,
    `<div class="field"><label for="s-name">Название</label>
      <input id="s-name" value="${skill.name.replace(/"/g, "")}"></div>
     <div class="field"><label for="s-text">Текст навыка (SKILL.md)</label>
      <textarea id="s-text" rows="10">${skill.content}</textarea></div>
     <div class="row" data-actions></div>`
  );
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить</button>`);
  save.onclick = async () => {
    const name = qs(box, "#s-name").value.trim();
    const content = qs(box, "#s-text").value;
    if (!name || !content.trim()) {
      showError(new Error("Укажите название и текст навыка."), { step: "навыки" });
      return;
    }
    try {
      if (fresh) {
        await post("/api/memory/skills", { name, content });
      } else {
        await put(`/api/memory/skills/${skill.id}`, { name, content });
      }
      info("Навык сохранён.");
      document.getElementById("modal").hidden = true;
      await loadSkills(host);
    } catch (error) {
      showError(error, { step: "навыки" });
    }
  };
  row.appendChild(save);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadRules(qs(screen, "#rules"));
  await loadSkills(qs(screen, "#skills"));

  qs(screen, "#rule-add").onclick = async () => {
    const text = qs(screen, "#rule").value.trim();
    if (!text) {
      showError(new Error("Текст правила пустой."), { step: "память" });
      return;
    }
    try {
      await post("/api/memory/rules", { text });
      qs(screen, "#rule").value = "";
      info("Правило запомнено.");
      await loadRules(qs(screen, "#rules"));
    } catch (error) {
      showError(error, { step: "память" });
    }
  };

  qs(screen, "#skill-new").onclick = () => editSkill(
    { id: 0, name: "Новый навык", content: "", enabled: true },
    qs(screen, "#skills")
  );

  qs(screen, "#prompt").onclick = async () => {
    try {
      const data = await get("/api/memory/prompt");
      const { modal } = await import("./ui.js");
      await modal("Системный промпт",
        `<p class="muted">Токенов: ${data.tokens} из бюджета ${data.budget}.</p>
         <pre class="mono">${data.prompt}</pre>`);
    } catch (error) {
      showError(error, { step: "память" });
    }
  };
}

export { loadSkills };