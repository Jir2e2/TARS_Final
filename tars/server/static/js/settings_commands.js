/* Настройки: свои команды чата. Имя без «/» и текст, который уйдёт агенту. */

import { get, post, put, del } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function shell() {
  return `
    <section class="panel">
      <header>
        <h1>Команды</h1>
        <p class="lede">Своя команда — это имя и текст запроса. Наберите в чате
          «/имя», и программа отправит агенту сохранённый текст.</p>
      </header>
      <div class="card">
        <h3>Новая команда</h3>
        <div class="field"><label for="cmd-name">Имя команды, без «/»</label>
          <input id="cmd-name" placeholder="смета"></div>
        <div class="field"><label for="cmd-text">Что делать</label>
          <textarea id="cmd-text" rows="4"
            placeholder="Составь смету на кабель ВВГнг 100 м"></textarea></div>
        <button class="primary" id="cmd-add">Сохранить команду</button>
        <p class="muted">Имя из букв, цифр, «_» и «-». Имена встроенных команд
          (/clear, /help, /skills) занять нельзя.</p>
      </div>
      <h2 style="margin:16px 0 8px">Сохранённые команды</h2>
      <div class="list" id="commands"></div>
    </section>`;
}

async function loadCommands(host) {
  if (!host || !host.isConnected) return;
  clear(host);
  let data = {};
  try {
    data = await get("/api/commands");
  } catch (error) {
    showError(error, { step: "команды" });
    return;
  }
  if (!data.commands.length) {
    host.appendChild(el(`<p class="muted">Своих команд пока нет. Добавьте первую.</p>`));
    return;
  }
  for (const item of data.commands) {
    const node = el(`<div class="item">
      <div class="body"><div class="title"></div>
        <div class="sub"></div></div>
      <div class="row"></div>
    </div>`);
    node.querySelector(".title").append(document.createTextNode(`/${item.name}`));
    node.querySelector(".sub").append(document.createTextNode(item.prompt || ""));
    const row = qs(node, ".row");
    const edit = el(`<button>${icon("edit", "icon")}Править</button>`);
    edit.onclick = () => editCommand(item, host);
    const remove = el(`<button class="danger">${icon("trash", "icon")}Убрать</button>`);
    remove.onclick = async () => {
      try {
        await del(`/api/commands/${item.id}`);
        info("Команда убрана.");
        await loadCommands(host);
      } catch (error) {
        showError(error, { step: "команды" });
      }
    };
    row.appendChild(edit);
    row.appendChild(remove);
    host.appendChild(node);
  }
}

async function editCommand(command, host) {
  const { modal } = await import("./ui.js");
  const fresh = !command.id;
  const box = await modal(
    fresh ? "Новая команда" : `Команда: ${command.name}`,
    `<div class="field"><label for="c-name">Имя команды, без «/»</label>
       <input id="c-name"></div>
     <div class="field"><label for="c-text">Что делать</label>
       <textarea id="c-text" rows="6"></textarea></div>
     <div class="row" data-actions></div>`
  );
  const nameField = qs(box, "#c-name");
  const textField = qs(box, "#c-text");
  nameField.value = command.name || "";
  textField.value = command.prompt || "";
  const row = qs(box, "[data-actions]");
  const save = el(`<button class="primary">Сохранить</button>`);
  save.onclick = async () => {
    const name = nameField.value.trim();
    const prompt = textField.value;
    if (!name || !prompt.trim()) {
      showError(new Error("Укажите имя команды и текст."), { step: "команды" });
      return;
    }
    try {
      if (fresh) {
        await post("/api/commands", { name, prompt });
      } else {
        await put(`/api/commands/${command.id}`, { name, prompt });
      }
      info("Команда сохранена.");
      document.getElementById("modal").hidden = true;
      await loadCommands(host);
    } catch (error) {
      showError(error, { step: "команды" });
    }
  };
  row.appendChild(save);
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadCommands(qs(screen, "#commands"));

  qs(screen, "#cmd-add").onclick = async () => {
    const name = qs(screen, "#cmd-name").value.trim();
    const prompt = qs(screen, "#cmd-text").value;
    if (!name || !prompt.trim()) {
      showError(new Error("Укажите имя команды и текст."), { step: "команды" });
      return;
    }
    try {
      await post("/api/commands", { name, prompt });
      qs(screen, "#cmd-name").value = "";
      qs(screen, "#cmd-text").value = "";
      info("Команда сохранена. В чате наберите «/" + name + "».");
      await loadCommands(qs(screen, "#commands"));
    } catch (error) {
      showError(error, { step: "команды" });
    }
  };
}

export { loadCommands };