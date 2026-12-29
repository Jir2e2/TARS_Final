/* Экран «Справка / Как пользоваться»: разделы, примеры, типичные ошибки. */

import { get } from "./api.js";
import { el, qs, clear, showError, info } from "./ui.js";
import { icon } from "./icons.js";

function blockNode(block, onExample) {
  if (block.kind === "text") {
    return el(`<p></p>`);
  }
  if (block.kind === "list") {
    const node = el(`<ul class="guide-list"></ul>`);
    for (const item of block.items || []) {
      node.appendChild(el(`<li></li>`)).append(document.createTextNode(item));
    }
    return node;
  }
  if (block.kind === "warning") {
    const node = el(`<div class="callout">${icon("alert", "icon")} </div>`);
    node.appendChild(document.createTextNode(block.value));
    return node;
  }
  if (block.kind === "examples") {
    const node = el(`<div class="guide-examples"></div>`);
    for (const item of block.items || []) {
      const button = el(`<button>${icon("spark", "icon")}<span></span></button>`);
      button.querySelector("span").append(document.createTextNode(item));
      button.onclick = () => onExample(item);
      node.appendChild(button);
    }
    return node;
  }
  return el(`<p class="muted"></p>`);
}

function sectionNode(section, onExample) {
  const node = el(`<article class="card guide-section" id="guide-${
    section.id}"><h2>${section.title}</h2></article>`);
  for (const block of section.blocks || []) {
    const child = blockNode(block, onExample);
    if (block.kind === "text") {
      child.textContent = block.value;
    }
    node.appendChild(child);
  }
  return node;
}

export default async function render(screen) {
  let data = {};
  try {
    data = await get("/api/guide");
  } catch (error) {
    showError(error, { step: "справка" });
    return;
  }
  const sections = data.sections || [];
  screen.appendChild(el(`
    <section class="panel">
      <header>
        <h1>Справка: как пользоваться</h1>
        <p class="lede"></p>
      </header>
      <div class="guide-index" id="index"></div>
      <div class="section-body" id="body"></div>
    </section>`));
  qs(screen, ".lede").textContent = data.intro || "";

  const index = qs(screen, "#index");
  const body = qs(screen, "#body");

  const onExample = (text) => {
    if (window.tarsAsk) {
      window.tarsAsk(text);
    } else {
      location.hash = "#/chat";
    }
  };

  for (const section of sections) {
    const button = el(`<button>${icon("chevron", "icon sm")}${section.title}</button>`);
    button.onclick = () => {
      const target = document.getElementById(`guide-${section.id}`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };
    index.appendChild(button);
    body.appendChild(sectionNode(section, onExample));
  }
  qs(screen, ".lede").append(document.createTextNode(
    ` Разделов: ${sections.length}.`));
}