/* Настройки: резервная копия всех данных программы. */

import { get, getToken } from "./api.js";
import { el, qs, info, showError, toast } from "./ui.js";
import { icon } from "./icons.js";
import { saveFile, nativeSave } from "./save_file.js";

function shell() {
  return `<section class="panel">
    <header>
      <h1>Резервная копия</h1>
      <p class="lede">Один архив хранит всё: переписку, документы, печать,
        справочники и настройки. Сохраняйте копию на другой диск или в облако,
        чтобы вернуть данные при поломке или на новом компьютере.</p>
    </header>
    <div class="card">
      <h3>Папка данных</h3>
      <p class="muted">Программа работает с этой папкой. Архив делает её копию.</p>
      <p class="mono" id="path">Смотрю…</p>
    </div>
    <div class="card">
      <h3>Сделать копию</h3>
      <p class="muted">Нажмите кнопку: программа соберёт архив и откроет окно
        «Сохранить как» — вы сами выберете папку и имя файла
        <span class="mono">TARS-копия-дата-время.zip</span>.
        Программа продолжает работать, данные не меняются.</p>
      <button class="primary" id="download">
        ${icon("download", "icon")}Скачать резервную копию</button>
      <p class="muted" id="backup-status"></p>
    </div>
    <div class="card">
      <h3>Восстановить из копии</h3>
      <p class="muted">Выберите архив, который сделали раньше. Файл до 2 ГБ.</p>
      <p class="muted" id="warning">Внимание: текущие данные будут заменены
        данными из архива. Программа сохранит старую папку под именем
        «старая-дата-время» и перезапустится.</p>
      <div class="field">
        <label for="confirm">
          <input type="checkbox" id="confirm">
          Я понимаю, что текущие данные будут заменены</label>
      </div>
      <div class="row">
        <button id="pick">Выбрать архив</button>
        <button class="danger" id="restore" disabled>Восстановить</button>
      </div>
      <input type="file" id="file" accept=".zip,application/zip" tabindex="-1"
        style="position:absolute;width:1px;height:1px;opacity:0">
      <p class="muted" id="restore-status"></p>
    </div>
    <div class="card">
      <h3>Куда сохранять и как часто</h3>
      <ul class="muted">
        <li>Держите копию не на этом компьютере: внешний диск, флешка
          или облако (Яндекс.Диск).</li>
        <li>Делайте копию раз в неделю, а после крупной работы,
          например ввода сотрудников или годового отчёта, сразу в тот же день.</li>
        <li>Название архива содержит дату и время: оставляйте несколько копий,
          тогда можно вернуться к состоянию на нужный день.</li>
        <li>Проверяйте архив: откройте папку с ним и убедитесь, что размер
          не ноль и файл на месте.</li>
      </ul>
    </div>
  </section>`;
}

function headers() {
  const result = new Headers();
  const token = getToken();
  if (token) {
    result.set("X-TARS-Token", token);
  }
  return result;
}

async function readError(response) {
  let message = "";
  try {
    const data = await response.json();
    message = data && data.message ? data.message : "";
  } catch (error) {
    message = "";
  }
  return message || `Программа ответила ошибкой ${response.status}.`;
}

function megabytes(size) {
  return (size / 1048576).toFixed(1);
}

function uploadArchive(file, onProgress) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append("file", file, file.name);
    const request = new XMLHttpRequest();
    request.open("POST", "/api/backup/restore");
    request.withCredentials = true;
    const token = getToken();
    if (token) {
      request.setRequestHeader("X-TARS-Token", token);
    }
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(event.loaded, event.total);
      }
    };
    request.onerror = () => {
      reject(new Error("Нет связи с программой. Проверьте, что ТАРС запущен."));
    };
    request.onload = () => {
      let data = {};
      try {
        data = JSON.parse(request.responseText || "{}");
      } catch (error) {
        data = {};
      }
      if (request.status >= 200 && request.status < 300 && data.ok !== false) {
        resolve(data);
        return;
      }
      const problem = new Error(
        data.message || `Программа ответила ошибкой ${request.status}.`
      );
      problem.status = request.status;
      reject(problem);
    };
    request.send(form);
  });
}

async function loadPath(host) {
  try {
    const body = await get("/api/backup/path");
    qs(host, "#path").textContent = body.path || "Папка не определена.";
  } catch (error) {
    qs(host, "#path").textContent = "Папка не определена.";
  }
}

export default async function render(screen) {
  screen.appendChild(el(shell()));
  await loadPath(screen);

  qs(screen, "#download").onclick = async () => {
    const status = qs(screen, "#backup-status");
    status.textContent = "Собираю архив и файл базы…";
    try {
      const response = await fetch("/api/backup/create", {
        method: "POST",
        credentials: "same-origin",
        headers: headers(),
      });
      if (!response.ok) {
        showError(new Error(await readError(response)), { step: "резервная копия" });
        status.textContent = "";
        return;
      }
      // Диалог «Сохранить как»: папку и имя файла выбирает пользователь.
      const blob = await response.blob();
      const saved = await saveFromBlob(blob, response, status);
      if (saved === null) return;
      status.textContent = `Готово: ${saved.name}, ${megabytes(saved.size)} МБ. ` +
        "Сохранено туда, куда вы выбрали.";
    } catch (error) {
      showError(error, { step: "резервная копия" });
      status.textContent = "";
    }
  };

  // Сохранение архива из ответа программы: выбор места, иначе обычная загрузка.
  async function saveFromBlob(blob, response, status) {
    const raw = response.headers.get("Content-Disposition") || "";
    const encoded = /filename\*=UTF-8''([^;]+)/i.exec(raw);
    const plain = /filename="?([^";]+)"?/i.exec(raw);
    let name = encoded ? decodeURIComponent(encoded[1]) : "";
    if (!name && plain) name = plain[1];
    if (!name) {
      const now = new Date();
      const pad = (value) => String(value).padStart(2, "0");
      name = `TARS-копия-${now.getFullYear()}-${pad(now.getMonth() + 1)}-` +
        `${pad(now.getDate())}-${pad(now.getHours())}-${pad(now.getMinutes())}.zip`;
    }
    const size = Number(response.headers.get("X-TARS-Backup-Bytes") || blob.size);
    // Окно программы: системный диалог сохранения, иначе браузерный.
    const native = await nativeSave(name, blob);
    if (native) return { name: native.name, size };
    if (typeof window.showSaveFilePicker === "function") {
      try {
        const handle = await window.showSaveFilePicker({
          suggestedName: name,
          types: [{
            description: "Архив резервной копии ТАРС",
            accept: { "application/zip": [".zip"] },
          }],
        });
        const writable = await handle.createWritable();
        await writable.write(blob);
        await writable.close();
        return { name: handle.name, size };
      } catch (error) {
        if (error && error.name === "AbortError") {
          status.textContent = "Сохранение отменено.";
          return null;
        }
        // Окно выбора недоступно: качаем файл обычной ссылкой.
      }
    }
    const url = URL.createObjectURL(blob);
    const link = el(`<a></a>`);
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    return { name, size };
  }

  const gate = () => {
    qs(screen, "#restore").disabled = !qs(screen, "#confirm").checked;
  };
  qs(screen, "#confirm").onchange = gate;

  const fileInput = qs(screen, "#file");
  let chosen = null;

  qs(screen, "#pick").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    chosen = fileInput.files && fileInput.files[0] ? fileInput.files[0] : null;
    const status = qs(screen, "#restore-status");
    if (!chosen) {
      status.textContent = "";
      gate();
      return;
    }
    if (!qs(screen, "#confirm").checked) {
      status.textContent = "Поставьте отметку «Я понимаю, что текущие " +
        "данные будут заменены», затем нажмите «Восстановить».";
      gate();
      return;
    }
    status.textContent = `Выбран файл: ${chosen.name}. ` +
      "Нажмите «Восстановить».";
    gate();
  };

  qs(screen, "#restore").onclick = async () => {
    if (!qs(screen, "#confirm").checked) {
      info("Поставьте отметку «Я понимаю, что текущие данные будут заменены».");
      return;
    }
    if (!chosen) {
      info("Выберите архив: нажмите «Выбрать архив».");
      return;
    }
    const status = qs(screen, "#restore-status");
    qs(screen, "#restore").disabled = true;
    status.textContent = "Загружаю архив… Файл до 2 ГБ, ждите.";
    try {
      await uploadArchive(chosen, (loaded, total) => {
        status.textContent = `Загружено ${megabytes(loaded)} из ${megabytes(total)} МБ…`;
      });
      status.textContent = "Данные восстановлены. Программа перезапустится.";
      toast("Данные восстановлены. Программа перезапустится.", "info", "", 6000);
      setTimeout(() => location.reload(), 3000);
    } catch (error) {
      showError(error, { step: "резервная копия" });
      status.textContent = "Восстановление не удалось. Данные не изменились.";
      gate();
    }
  };
}