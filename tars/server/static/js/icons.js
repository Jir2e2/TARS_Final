/* Иконки в стиле Lucide обычным SVG. Эмодзи в интерфейсе не используем. */

const PATHS = {
  send: "M4.5 19.5 20 12 4.5 4.5 6 12l-1.5 7.5ZM8 12h8",
  plus: "M12 5v14M5 12h14",
  mic: "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3",
  stop: "M7 7h10v10H7z",
  download: "M12 3v12M7 11l5 5 5-5M4 21h16",
  copy: "M9 9h10v10H9zM5 15V5h10",
  check: "M5 13l4 4L19 7",
  close: "M6 6l12 12M18 6 6 18",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM4 12h2M18 12h2M12 4v2M12 18v2",
  help: "M9.5 9a2.5 2.5 0 1 1 3.6 2.3c-.7.4-1.1 1-1.1 1.9M12 17h.01",
  phone: "M6 3h4l2 5-3 2a12 12 0 0 0 5 5l2-3 5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 4 5a2 2 0 0 1 2-2Z",
  wifi: "M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0M8 16a6 6 0 0 1 8 0M12 20h.01",
  refresh: "M20 12a8 8 0 1 1-2.5-5.8M20 4v4h-4",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5ZM14 3v5h5",
  image: "M4 5h16v14H4zM8 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM4 17l5-5 4 4 3-3 4 4",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM17 17l4 4",
  alert: "M12 4 2 20h20L12 4ZM12 10v4M12 17h.01",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14",
  edit: "M4 20h4l10-10-4-4L4 16v4ZM14 6l4 4",
  play: "M8 5l11 7-11 7V5Z",
  external: "M14 4h6v6M20 4 10 14M18 14v5a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  spark: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6Z",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3Z",
  chevron: "M9 6l6 6-6 6",
  box: "M3 8l9-5 9 5v8l-9 5-9-5V8ZM3 8l9 5 9-5M12 13v8",
  mail: "M3 6h18v12H3zM3 7l9 6 9-6",
  calendar: "M4 6h16v14H4zM8 3v4M16 3v4M4 11h16",
};

export function icon(name, cls = "") {
  const path = PATHS[name] || PATHS.file;
  const classes = cls ? ` class="${cls}"` : "";
  return `<svg${classes} viewBox="0 0 24 24" fill="none" stroke="currentColor" `
    + `stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" `
    + `aria-hidden="true"><path d="${path}"/></svg>`;
}

export function iconButton(name, label, cls = "") {
  return `<button class="${cls}" aria-label="${label}">${icon(name, "icon")}`
    + `<span class="sr-only">${label}</span></button>`;
}