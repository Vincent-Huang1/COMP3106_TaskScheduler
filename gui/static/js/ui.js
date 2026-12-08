// Small DOM, formatting and animation helpers shared by every view.

export const reducedMotion = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// el("div.panel#id", {attrs}, children...)
export function el(spec, attrs = {}, ...children) {
  const [tagAndClasses, id] = spec.split("#");
  const [tag, ...classes] = tagAndClasses.split(".");
  const node = document.createElement(tag || "div");

  if (classes.length) node.className = classes.join(" ");
  if (id) node.id = id;

  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className += (node.className ? " " : "") + value;
    else if (key === "text") node.textContent = value;
    else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value === true ? "" : value);
  }

  append(node, children);
  return node;
}

export function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function clear(node) {
  while (node.firstChild) node.firstChild.remove();
  return node;
}

// ---------------------------------------------------------------------------
// Icons: simple 16px strokes, drawn here so nothing loads from the network
// ---------------------------------------------------------------------------

const ICONS = {
  calendar: '<rect x="2.5" y="3.5" width="11" height="10" rx="1.5"/><path d="M2.5 6.5h11M5.5 2v3M10.5 2v3"/>',
  search: '<circle cx="7" cy="7" r="4"/><path d="M10 10l3.5 3.5"/>',
  tree: '<circle cx="8" cy="3.5" r="1.5"/><circle cx="4" cy="12.5" r="1.5"/><circle cx="12" cy="12.5" r="1.5"/><path d="M8 5v3M8 8l-4 3M8 8l4 3"/>',
  reschedule: '<path d="M13 8a5 5 0 1 1-1.6-3.7"/><path d="M13 2.5v3h-3"/>',
  chart: '<path d="M2.5 13.5h11"/><path d="M4.5 11V8M8 11V4.5M11.5 11V7"/>',
  play: '<path d="M5 3.5l7 4.5-7 4.5z" fill="currentColor"/>',
  pause: '<path d="M5.5 3.5v9M10.5 3.5v9" stroke-width="2"/>',
  prev: '<path d="M10 3.5L5.5 8l4.5 4.5"/>',
  next: '<path d="M6 3.5L10.5 8 6 12.5"/>',
  restart: '<path d="M3.5 3.5v3.5H7"/><path d="M3.8 7A4.5 4.5 0 1 1 5 11.5"/>',
  end: '<path d="M4.5 3.5L9 8l-4.5 4.5M11.5 3.5v9"/>',
  shuffle: '<path d="M2.5 4.5h2.5l6 7h2.5M2.5 11.5h2.5l1.5-1.75M9.5 6.25L11 4.5h2.5M12 3l1.5 1.5L12 6M12 10l1.5 1.5L12 13"/>',
  lock: '<rect x="3.5" y="7" width="9" height="6.5" rx="1.5"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/>',
  clock: '<circle cx="8" cy="8" r="5.5"/><path d="M8 5v3l2 1.5"/>',
  info: '<circle cx="8" cy="8" r="5.5"/><path d="M8 7.5v3.5M8 5.2v.1"/>',
  alert: '<path d="M8 2.5l6 10.5H2z"/><path d="M8 6.5v3M8 11.2v.1"/>',
  check: '<path d="M3.5 8.5l3 3 6-7"/>',
  x: '<path d="M4 4l8 8M12 4l-8 8"/>',
  arrow: '<path d="M3 8h10M9.5 4.5L13 8l-3.5 3.5"/>',
  columns: '<rect x="2.5" y="3" width="4.5" height="10" rx="1"/><rect x="9" y="3" width="4.5" height="10" rx="1"/>',
  bolt: '<path d="M8.5 2L4 9h4l-.5 5 4.5-7H8z"/>',
  move: '<path d="M2.5 8h11M10.5 5l3 3-3 3"/>',
  plus: '<path d="M8 3.5v9M3.5 8h9"/>',
  minus: '<path d="M3.5 8h9"/>',
  table: '<rect x="2.5" y="3" width="11" height="10" rx="1.5"/><path d="M2.5 6.5h11M2.5 9.75h11M6.5 6.5V13"/>',
  layers: '<path d="M8 2.5l5.5 3L8 8.5l-5.5-3z"/><path d="M2.5 8.5L8 11.5l5.5-3"/>',
  skip: '<path d="M3.5 3.5L8 8l-4.5 4.5M8.5 3.5L13 8l-4.5 4.5"/>'
};

export function icon(name, extraClass = "") {
  const wrapper = document.createElement("span");
  wrapper.innerHTML = `<svg class="icon ${extraClass}" viewBox="0 0 16 16" aria-hidden="true">${ICONS[name] || ""}</svg>`;
  return wrapper.firstChild;
}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri"];
export const CATEGORY_LABEL = { math: "Math", coding: "Coding", reading: "Reading" };
export const PREF_LABEL = { early: "Early", late: "Late" };

export function slotName(slot, short = true) {
  const day = Math.floor(slot / 4);
  const names = short ? DAY_SHORT : ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];
  return `${names[day]} ${(slot % 4) + 1}`;
}

// Deadlines are exclusive slot indices: a task due at 7 must finish by the
// end of slot 6, i.e. Tuesday slot 3
export function deadlineName(deadline) {
  if (deadline <= 0) return "start of week";
  return `end of ${slotName(deadline - 1)}`;
}

export function algorithmLabel(key) {
  if (key === "greedy") return "Greedy";
  if (key === "astar") return "A*";
  if (key && key.startsWith("beam_")) return `Beam (w = ${key.slice(5)})`;
  if (key === "beam") return "Beam";
  return key;
}

const ALG_COLORS = { greedy: "--alg-greedy", astar: "--alg-astar", beam_10: "--alg-beam-10",
  beam_20: "--alg-beam-20", beam_40: "--alg-beam-40" };
const EXTRA_COLORS = ["--alg-extra-1", "--alg-extra-2", "--alg-extra-3"];

// Fixed colour per algorithm; extra beam widths take the spare slots in
// width order, then grey, so a colour never changes with the filter
export function algorithmColor(key, allKeys = []) {
  const css = getComputedStyle(document.documentElement);
  if (ALG_COLORS[key]) return css.getPropertyValue(ALG_COLORS[key]).trim();
  const extras = [...new Set(allKeys)].filter(k => k.startsWith("beam_") && !ALG_COLORS[k])
    .sort((a, b) => Number(a.slice(5)) - Number(b.slice(5)));
  const index = extras.indexOf(key);
  if (index >= 0 && index < EXTRA_COLORS.length) return css.getPropertyValue(EXTRA_COLORS[index]).trim();
  return "#8b8b86";
}

export function fmtNumber(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: digits,
    minimumFractionDigits: digits });
}

export function fmtMs(ms) {
  if (ms === null || ms === undefined) return "–";
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 100) return `${ms.toFixed(1)} ms`;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function signed(value) {
  if (value > 0) return `+${value}`;
  if (value < 0) return `−${Math.abs(value)}`;
  return "0";
}

// ---------------------------------------------------------------------------
// Animation
// ---------------------------------------------------------------------------

export function animate(node, keyframes, options) {
  if (reducedMotion() || !node.animate) return null;
  return node.animate(keyframes, { easing: "cubic-bezier(0.2, 0.7, 0.2, 1)", fill: "both", ...options });
}

// Counts a number up or down to its new value
export function tweenNumber(node, to, { duration = 450, format = v => fmtNumber(v) } = {}) {
  const from = Number(node.dataset.value);
  node.dataset.value = to;

  if (to === null || to === undefined || Number.isNaN(Number(to))) {
    node.textContent = "–";
    return;
  }

  if (reducedMotion() || Number.isNaN(from) || from === to) {
    node.textContent = format(to);
    return;
  }

  const start = performance.now();
  const step = now => {
    const t = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    node.textContent = format(Math.round(from + (to - from) * eased));
    if (t < 1 && node.dataset.value == String(to)) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// A copy of `source` flies from one screen rectangle to another, then is
// removed. Used to carry a task between the calendar and a task tray.
export function flyGhost(source, fromRect, toRect, { duration = 650, delay = 0, fade = false } = {}) {
  if (reducedMotion() || !fromRect || !toRect) return Promise.resolve();

  const ghost = source.cloneNode(true);
  Object.assign(ghost.style, {
    position: "fixed", left: `${fromRect.left}px`, top: `${fromRect.top}px`,
    width: `${fromRect.width}px`, height: `${fromRect.height}px`, margin: 0,
    zIndex: 80, pointerEvents: "none", transformOrigin: "top left"
  });
  document.body.append(ghost);

  const dx = toRect.left - fromRect.left;
  const dy = toRect.top - fromRect.top;
  const sx = toRect.width / fromRect.width;
  const sy = toRect.height / fromRect.height;

  const run = ghost.animate([
    { transform: "none", opacity: 1 },
    { transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})`, opacity: fade ? 0 : 0.9 }
  ], { duration, delay, easing: "cubic-bezier(0.5, 0, 0.2, 1)", fill: "both" });

  return run.finished.then(() => ghost.remove(), () => ghost.remove());
}

// ---------------------------------------------------------------------------
// Tooltip (charts) and toasts
// ---------------------------------------------------------------------------

let tooltipNode = null;

export function showTooltip(event, head, rows) {
  if (!tooltipNode) {
    tooltipNode = el("div.tooltip", { role: "tooltip" });
    document.body.append(tooltipNode);
  }

  clear(tooltipNode);
  if (head) tooltipNode.append(el("div.tt-head", { text: head }));

  for (const row of rows) {
    tooltipNode.append(el("div.tt-row", {},
      row.color ? el("i.swatch.line", { style: { background: row.color } }) : null,
      el("b", { text: row.value }), el("span", { text: row.label })));
  }

  const pad = 14;
  const box = tooltipNode.getBoundingClientRect();
  let x = event.clientX + pad;
  let y = event.clientY + pad;
  if (x + box.width > window.innerWidth - 8) x = event.clientX - box.width - pad;
  if (y + box.height > window.innerHeight - 8) y = event.clientY - box.height - pad;
  tooltipNode.style.left = `${x}px`;
  tooltipNode.style.top = `${y}px`;
  tooltipNode.classList.add("show");
}

export function hideTooltip() {
  if (tooltipNode) tooltipNode.classList.remove("show");
}

let toastHost = null;

export function toast(message, kind = "info") {
  if (!toastHost) {
    toastHost = el("div.toasts", { role: "status", "aria-live": "polite" });
    document.body.append(toastHost);
  }

  const node = el(`div.toast${kind === "error" ? ".error" : ""}`, {},
    icon(kind === "error" ? "alert" : "info"), el("span", { text: message }));
  toastHost.append(node);
  setTimeout(() => node.remove(), kind === "error" ? 6000 : 3200);
}

export function segmented(options, value, onChange, { label } = {}) {
  const group = el("div.segmented", { role: "group", "aria-label": label });

  for (const option of options) {
    const button = el("button", {
      type: "button",
      "aria-pressed": String(option.value === value),
      disabled: option.disabled,
      title: option.title,
      onClick: () => onChange(option.value)
    }, option.swatch ? el("i.swatch", { style: { background: option.swatch } }) : null,
    option.icon ? icon(option.icon) : null, option.label);
    group.append(button);
  }

  return group;
}

export function note(kind, ...children) {
  const iconName = kind === "warn" ? "alert" : kind === "error" ? "alert" : "info";
  return el(`div.note${kind && kind !== "info" ? "." + kind : ""}`, {}, icon(iconName), el("div", {}, ...children));
}
