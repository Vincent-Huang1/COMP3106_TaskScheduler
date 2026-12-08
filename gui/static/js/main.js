// Application shell: sidebar navigation, presets, the shared scenario bar,
// and switching between the four views. Views are created once and kept,
// so switching never loses their state.

import { el, clear, icon, segmented, toast } from "./ui.js";
import { state, setState, subscribe, api, loadScenario } from "./store.js";
import { createPlanner } from "./planner.js";
import { createExplorer } from "./explorer.js";
import { createRescheduler } from "./reschedule.js";
import { createExperiments } from "./experiments.js";

const VIEWS = [
  { id: "planner", label: "Planner", icon: "calendar",
    subtitle: "Generate a week of study tasks and compare how each algorithm schedules it" },
  { id: "explorer", label: "Search Explorer", icon: "tree",
    subtitle: "Step through the decisions each algorithm actually makes" },
  { id: "reschedule", label: "Rescheduling", icon: "reschedule",
    subtitle: "Lose two future slots mid-week and replan the rest of the week" },
  { id: "experiments", label: "Experiments", icon: "chart",
    subtitle: "Results from experiments.py across seeded scenarios" }
];

const views = {};
const sidebar = document.getElementById("sidebar");
const topbar = document.getElementById("topbar");
const content = document.getElementById("content");

// ---------------------------------------------------------------------------
// Sidebar
// ---------------------------------------------------------------------------

function renderSidebar() {
  clear(sidebar);

  sidebar.append(el("div.brand", {},
    el("div.brand-mark", {}, icon("calendar")),
    el("div", {}, el("div.brand-name", { text: "Study Scheduler" }),
      el("div.brand-sub", { text: "Heuristic search · COMP 3106" }))));

  const nav = el("nav.nav", { "aria-label": "Views" });
  VIEWS.forEach((view, index) => {
    nav.append(el("button.nav-item", {
      type: "button",
      "aria-current": state.view === view.id ? "page" : null,
      onClick: () => showView(view.id)
    }, icon(view.icon), view.label, el("span.nav-key", { text: String(index + 1) })));
  });
  sidebar.append(nav);

  const presets = el("div.side-section", {}, el("div.side-label", { text: "Demo presets" }));
  state.meta.presets.forEach((preset, index) => {
    presets.append(el("button.preset", {
      type: "button",
      "aria-pressed": String(state.preset && state.preset.id === preset.id),
      title: preset.description,
      onClick: () => applyPreset(preset)
    },
    el("div.preset-title", {}, el("span.preset-num", { text: String(index + 1) }), preset.name),
    el("div.preset-meta", { text: `${preset.size} tasks · seed ${preset.seed}` })));
  });
  sidebar.append(presets);

  sidebar.append(el("div.side-foot", {},
    "Schedules, penalties and search traces are computed live by the project's Python modules."));
}

// ---------------------------------------------------------------------------
// Top bar: view title and the scenario shared by every view
// ---------------------------------------------------------------------------

let seedInput, widthInput, limitInput, generateButton;

function renderTopbar() {
  clear(topbar);
  const view = VIEWS.find(v => v.id === state.view);

  topbar.append(el("div.view-title", {}, el("h1", { text: view.label }), el("p", { text: view.subtitle })));

  const bar = el("div.scenario-bar");

  bar.append(el("div.field", {}, el("span.field-label", { text: "Tasks" }),
    segmented(state.meta.workload_sizes.map(size => ({ value: size, label: String(size) })), state.size,
      size => generate({ size }), { label: "Workload size" })));

  seedInput = el("input.input.num-input", {
    type: "number", min: 0, step: 1, value: state.seed, "aria-label": "Random seed",
    onKeydown: event => { if (event.key === "Enter") generate({}); }
  });

  bar.append(el("div.field", {}, el("span.field-label", { text: "Seed" }), seedInput,
    el("button.btn.icon-only.ghost", {
      type: "button", title: "Random seed", "aria-label": "Random seed",
      onClick: () => { seedInput.value = Math.floor(Math.random() * 100000); generate({}); }
    }, icon("shuffle"))));

  widthInput = el("input.input.num-input.small", {
    type: "number", min: 1, max: 1000, value: state.beamWidth, "aria-label": "Beam width",
    onChange: () => updateSetting("beamWidth", widthInput, 1, 1000)
  });
  limitInput = el("input.input.num-input.small", {
    type: "number", min: 0, max: 60, step: 0.5, value: state.timeLimit, "aria-label": "A* time limit in seconds",
    onChange: () => updateSetting("timeLimit", limitInput, 0, 60, true)
  });

  bar.append(el("div.field", {}, el("span.field-label", { text: "Beam width" }), widthInput));
  bar.append(el("div.field", {}, el("span.field-label", { text: "A* limit (s)" }), limitInput));

  generateButton = el("button.btn.primary", { type: "button", onClick: () => generate({}) }, "Generate");
  bar.append(generateButton);
  topbar.append(bar);
}

function updateSetting(key, input, low, high, fractional = false) {
  const value = fractional ? Number(input.value) : Math.round(Number(input.value));

  if (input.value === "" || Number.isNaN(value) || value < low || value > high) {
    input.classList.add("invalid");
    toast(`Enter a value between ${low} and ${high}`, "error");
    return;
  }

  input.classList.remove("invalid");
  setState({ [key]: value, preset: null });
  renderSidebar();
}

async function generate({ size }) {
  const seed = Math.round(Number(seedInput.value));

  if (seedInput.value === "" || Number.isNaN(seed) || seed < 0) {
    seedInput.classList.add("invalid");
    toast("The seed must be a whole number of 0 or more", "error");
    return;
  }

  seedInput.classList.remove("invalid");
  generateButton.classList.add("busy");

  try {
    setState({ preset: null });
    await loadScenario({ size: size ?? state.size, seed, extraWidths: [] });
    renderSidebar();
    renderTopbar();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    if (generateButton) generateButton.classList.remove("busy");
  }
}

async function applyPreset(preset) {
  try {
    setState({ preset, timeLimit: state.meta.default_time_limit, beamWidth: state.meta.default_beam_width });
    await loadScenario({ size: preset.size, seed: preset.seed, extraWidths: preset.extra_widths || [] });
    renderSidebar();
    showView(preset.view);
  } catch (error) {
    toast(error.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Views
// ---------------------------------------------------------------------------

function showView(id) {
  setState({ view: id });
  renderSidebar();
  renderTopbar();

  for (const [viewId, view] of Object.entries(views)) {
    if (viewId !== id && !view.element.hidden) view.hide?.();
    view.element.hidden = viewId !== id;
  }

  views[id].show();
  content.scrollTop = 0;
}

document.addEventListener("keydown", event => {
  const target = event.target;
  if (target instanceof Element && target.closest("input, select, textarea")) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;

  const index = Number(event.key) - 1;
  if (index >= 0 && index < VIEWS.length) {
    showView(VIEWS[index].id);
    event.preventDefault();
    return;
  }

  views[state.view].onKey?.(event);
});

async function start() {
  try {
    const meta = await api("meta");
    setState({ meta, beamWidth: meta.default_beam_width, timeLimit: meta.default_time_limit });

    clear(content);
    views.planner = createPlanner();
    views.explorer = createExplorer();
    views.reschedule = createRescheduler();
    views.experiments = createExperiments();

    for (const view of Object.values(views)) {
      view.element.hidden = true;
      content.append(view.element);
    }

    await loadScenario({ size: 8, seed: 8000 });
    showView("planner");
  } catch (error) {
    clear(content).append(el("div.empty", {}, el("h3", { text: "The demo could not start" }),
      el("p", { text: error.message })));
  }
}

subscribe((_, patch) => {
  // Keep the seed box in step when a preset changes the scenario
  if ("seed" in patch && seedInput && Number(seedInput.value) !== state.seed) seedInput.value = state.seed;
});

start();
