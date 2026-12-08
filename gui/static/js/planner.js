// Planner: the generated tasks, each algorithm's schedule on the calendar,
// and a side-by-side comparison of their real results.

import { el, clear, icon, segmented, note, toast, tweenNumber, fmtNumber, fmtMs,
  algorithmLabel, algorithmColor, CATEGORY_LABEL, PREF_LABEL, deadlineName } from "./ui.js";
import { state, setState, subscribe, runCompare, runByKey } from "./store.js";
import { Calendar } from "./calendar.js";

const PARTS = [
  ["lateness_penalty", "Lateness", "--part-lateness"],
  ["unfinished_penalty", "Unfinished", "--part-unfinished"],
  ["preference_penalty", "Preference", "--part-preference"],
  ["switching_penalty", "Switching", "--part-switching"]
];

export function createPlanner() {
  const element = el("section.stack", { "aria-label": "Planner" });
  const metricsHost = el("div");
  const calendarHead = el("div.panel-head");
  const calendarBody = el("div.panel-body.loading-veil");
  const calendarFoot = el("div.panel-foot");
  const compareHost = el("div.panel");
  const taskHost = el("div.panel");
  const sideHost = el("div.stack");
  const calendar = new Calendar({ onCellClick: toggleSlot });
  let sideBySide = false;
  let lastTasksKey = null;
  let visible = false;

  const calendarPanel = el("div.panel", {}, calendarHead, calendarBody, calendarFoot);
  sideHost.append(taskHost);
  element.append(metricsHost,
    el("div.split", {}, calendarPanel, sideHost), compareHost);

  calendar.onTaskHover = id => {
    taskHost.querySelectorAll(".task-row").forEach(row =>
      row.classList.toggle("hl", id !== null && Number(row.dataset.id) === id));
  };

  function selectedRun() {
    return runByKey(state.selected) || (state.compare && state.compare.runs[1]);
  }

  // Clicking an empty slot makes it unavailable (or available again)
  function toggleSlot(slot) {
    const availability = state.availability.slice();
    availability[slot] = !availability[slot];
    setState({ availability, preset: null });
    refresh();
  }

  async function refresh() {
    calendarBody.classList.add("is-loading");
    renderMetrics();

    try {
      await runCompare();
    } catch (error) {
      toast(error.message, "error");
    } finally {
      calendarBody.classList.remove("is-loading");
    }

    render();
  }

  function render() {
    if (!visible) return;
    const compare = state.compare;

    if (!compare) {
      renderMetrics();
      return;
    }

    if (!runByKey(state.selected)) {
      const beam = `beam_${state.beamWidth}`;
      setState({ selected: state.selected.startsWith("beam_") && runByKey(beam) ? beam : "astar" });
    }

    renderHead(compare);
    renderCalendar("flip");
    renderMetrics();
    renderComparison(compare);
    renderTasks(compare);
  }

  function renderHead(compare) {
    clear(calendarHead);
    const keys = compare.runs.map(run => run.key);
    calendarHead.append(
      segmented(compare.runs.map(run => ({
        value: run.key, label: algorithmLabel(run.key), swatch: algorithmColor(run.key, keys)
      })), state.selected, key => { setState({ selected: key }); render(); }, { label: "Schedule shown" }),
      el("div.spacer"),
      el("label.toggle", {}, el("input", {
        type: "checkbox", checked: sideBySide,
        onChange: event => { sideBySide = event.target.checked; renderCalendar("enter"); }
      }), "Side by side"));
  }

  function renderCalendar(mode) {
    const compare = state.compare;
    if (!compare) return;

    clear(calendarFoot).append(el("div.row", {},
      el("div.legend", {},
        ...state.meta.categories.map(category => el("span.legend-item", {},
          el("i.swatch", { style: { background: `var(--${category})` } }), CATEGORY_LABEL[category])),
        el("span.legend-item", {}, el("i.hatch"), "Unavailable"),
        el("span.legend-item", {}, el("i.swatch", { style: { background: "var(--critical)" } }), "Late")),
      el("span.faint", { style: { marginLeft: "auto" } }, "Click an empty slot to block or unblock it · hover a task for its penalties")));

    if (sideBySide) {
      clear(calendarBody);
      const grid = el("div", { style: { display: "grid", gap: "14px",
        gridTemplateColumns: `repeat(${Math.min(3, compare.runs.length)}, minmax(0, 1fr))` } });

      for (const run of compare.runs) {
        const small = new Calendar({ compact: true, label: `${algorithmLabel(run.key)} schedule` });
        grid.append(el("div", {},
          el("div.row", { style: { marginBottom: "6px" } },
            el("i.swatch", { style: { background: algorithmColor(run.key, compare.runs.map(r => r.key)) } }),
            el("b", { text: algorithmLabel(run.key) }),
            el("span.muted.num", { text: `penalty ${run.penalty}` })),
          small.root));
        small.root.style.setProperty("--row-h", "44px");
        small.render({ tasks: compare.tasks, schedule: run.schedule, availability: compare.availability,
          details: run.tasks, animation: mode === "enter" ? "enter" : "none" });
      }

      calendarBody.append(grid);
      return;
    }

    if (calendar.root.parentNode !== calendarBody) clear(calendarBody).append(calendar.root);

    // A different workload starts from an empty calendar and fills in
    const tasksKey = `${state.size}:${state.seed}`;
    if (tasksKey !== lastTasksKey) {
      calendar.reset();
      lastTasksKey = tasksKey;
      mode = "enter";
    }

    const run = selectedRun();
    calendar.render({
      tasks: compare.tasks,
      schedule: run.schedule,
      availability: compare.availability,
      details: run.tasks,
      animation: mode === "enter" ? "enter" : "flip",
      cellHint: slot => run.schedule[slot] === null ? (compare.availability[slot] ? "Block slot" : "Unblock") : null
    });
  }

  function renderMetrics() {
    const run = state.compare ? selectedRun() : null;
    const astar = runByKey("astar");

    if (!metricsHost.firstChild) {
      metricsHost.append(el("div.metrics", {},
        ...["Total penalty", "On time", "Unfinished", "Runtime", "States expanded", "Optimality"].map(label =>
          el("div.metric", {}, el("div.metric-label", { text: label }),
            el("div.metric-value", { dataset: { key: label } }, "–"), el("div.metric-sub", { text: "" })))));
    }

    const cells = [...metricsHost.querySelectorAll(".metric")];
    const set = (index, value, sub, format) => {
      const valueNode = cells[index].querySelector(".metric-value");
      if (typeof value === "number") tweenNumber(valueNode, value, format ? { format } : undefined);
      else { valueNode.dataset.value = ""; clear(valueNode).append(value ?? "–"); }
      cells[index].querySelector(".metric-sub").textContent = sub || "";
    };

    if (!run) {
      cells.forEach((_, index) => set(index, state.loading.compare ? el("span.spinner") : "–", ""));
      return;
    }

    const m = run.metrics;
    const gap = astar && !astar.timed_out ? run.penalty - astar.penalty : null;
    set(0, run.penalty, `${algorithmLabel(run.key)}${gap ? ` · ${gap} above optimum` : gap === 0 ? " · optimal value" : ""}`);
    set(1, m.on_time_pct, `${m.on_time_tasks} of ${state.compare.tasks.length} tasks`, v => `${fmtNumber(v)}%`);
    set(2, m.unfinished_tasks, `${fmtNumber(m.unfinished_penalty)} penalty points`);
    set(3, fmtMs(run.runtime_ms), "uninstrumented run");
    set(4, run.states_expanded ?? "–", run.states_expanded === null ? "greedy builds one schedule" : "successors generated");

    let status;
    if (run.key === "astar") {
      status = run.timed_out
        ? el("span.tag.warn", {}, icon("clock"), "Timed out")
        : el("span.tag.good", {}, icon("check"), "Proven optimal");
    } else {
      status = el("span.tag", {}, "No guarantee");
    }
    set(5, status, run.key === "astar"
      ? (run.timed_out ? `best found in ${state.compare.time_limit} s` : "lowest f \u2265 incumbent")
      : "heuristic method");
  }

  function renderComparison(compare) {
    clear(compareHost);
    const astar = runByKey("astar");
    const optimum = astar && !astar.timed_out ? astar.penalty : null;
    const keys = compare.runs.map(run => run.key);
    const maxPenalty = Math.max(1, ...compare.runs.map(run => run.penalty));

    const head = el("div.panel-head", {}, el("h2", { text: "Algorithm comparison" }),
      el("span.faint", { text: "Same tasks, same availability · click a row to show its schedule" }));

    const legend = el("div.legend", { style: { marginLeft: "auto" } },
      ...PARTS.map(([, label, color]) => el("span.legend-item", {},
        el("i.swatch", { style: { background: `var(${color})` } }), label)));
    head.append(legend);

    const table = el("table.data");
    table.append(el("thead", {}, el("tr", {},
      el("th", { text: "Algorithm" }), el("th.num", { text: "Penalty" }), el("th", { text: "Breakdown" }),
      ...PARTS.map(([, label]) => el("th.num.part-col", { text: label })),
      el("th.num", { text: "Gap" }), el("th.num", { text: "On time" }), el("th.num", { text: "Unfinished" }),
      el("th.num", { text: "Expanded" }), el("th.num", { text: "Runtime" }), el("th", { text: "Status" }))));

    const body = el("tbody");

    for (const run of compare.runs) {
      const m = run.metrics;
      const bar = el("div.segbar", { style: { width: `${Math.max(8, 120 * run.penalty / maxPenalty)}px` },
        title: PARTS.map(([key, label]) => `${label} ${m[key]}`).join(" · ") });
      for (const [key, , color] of PARTS) {
        if (m[key] > 0) bar.append(el("i", { style: { flex: String(m[key]), background: `var(${color})` } }));
      }

      const gap = optimum === null ? null : run.penalty - optimum;
      let status;
      if (run.key === "astar") {
        status = run.timed_out ? el("span.tag.warn", {}, icon("clock"), "Timed out")
          : el("span.tag.good", {}, icon("check"), "Optimal");
      } else if (gap === 0) {
        status = el("span.tag", {}, "Matches optimum");
      } else {
        status = el("span.faint", { text: "Heuristic" });
      }

      const row = el(`tr.clickable${run.key === state.selected ? ".selected" : ""}`, {
        tabindex: "0",
        onClick: () => { setState({ selected: run.key }); render(); },
        onKeydown: event => { if (event.key === "Enter") { setState({ selected: run.key }); render(); } }
      },
      el("td", {}, el("span.row", { style: { gap: "8px", flexWrap: "nowrap" } },
        el("i.swatch", { style: { background: algorithmColor(run.key, keys) } }), el("b", { text: algorithmLabel(run.key) }))),
      el("td.num", {}, el("b", { text: fmtNumber(run.penalty) })),
      el("td", {}, bar),
      ...PARTS.map(([key]) => el("td.num.part-col", { text: fmtNumber(m[key]) })),
      el("td.num", { text: gap === null ? "–" : gap === 0 ? "0" : `+${gap}` }),
      el("td.num", { text: `${fmtNumber(m.on_time_pct, 0)}%` }),
      el("td.num", { text: fmtNumber(m.unfinished_tasks) }),
      el("td.num", { text: run.states_expanded === null ? "–" : fmtNumber(run.states_expanded) }),
      el("td.num", { text: fmtMs(run.runtime_ms) }),
      el("td", {}, status));
      body.append(row);
    }

    table.append(body);
    compareHost.append(head, el("div.table-wrap", {}, table));

    const foot = el("div.panel-foot");
    const reference = state.preset && state.preset.reference && state.preset.view === "planner"
      && state.preset.size === state.size && state.preset.seed === state.seed ? state.preset.reference : null;

    if (reference) {
      const mismatches = Object.entries(reference).filter(([key, value]) => {
        const run = runByKey(key);
        return run && run.penalty !== value;
      });
      foot.append(mismatches.length
        ? el("span", {}, icon("alert"), ` Differs from the preset's earlier reference values: ${mismatches.map(([k, v]) => `${algorithmLabel(k)} ${v}`).join(", ")}.`)
        : el("span", {}, `Live results match the preset's earlier reference values (${Object.entries(reference).map(([k, v]) => `${algorithmLabel(k)} ${v}`).join(", ")}).`));
    } else {
      foot.append(`Runtimes are single uninstrumented runs on this machine. A* stops at ${compare.time_limit} s and then returns its best schedule so far.`);
    }

    compareHost.append(foot);
  }

  function renderTasks(compare) {
    clear(taskHost);
    const run = selectedRun();
    const details = new Map(run.tasks.map(detail => [detail.id, detail]));
    const scheduled = compare.tasks.filter(task => details.get(task.id).scheduled);
    const unfinished = compare.tasks.filter(task => !details.get(task.id).scheduled);

    taskHost.append(el("div.panel-head", {}, el("h2", { text: "Tasks" }), el("span.count", { text: compare.tasks.length }),
      el("div.spacer"), el("span.faint", { text: algorithmLabel(run.key) })));

    const row = task => {
      const detail = details.get(task.id);
      let status;
      if (!detail.scheduled) status = el("span.tag.bad", { text: "Unfinished" });
      else if (detail.late_by > 0) status = el("span.tag.warn", {}, icon("clock"), `${detail.late_by} late`);
      else status = el("span.tag.good", { text: "On time" });

      const prio = el("span.prio", { title: `Priority ${task.priority} of 5` },
        ...[1, 2, 3, 4, 5].map(n => el(`i${n <= task.priority ? ".on" : ""}`)));

      const node = el(`div.task-row.cat-${task.category}`, { dataset: { id: task.id } },
        el("span.task-bar"),
        el("span.task-id", { text: `T${task.id}` }),
        el("div.task-info", {},
          el("div.task-line1", {}, `${CATEGORY_LABEL[task.category]} · ${task.duration} slot${task.duration > 1 ? "s" : ""} · `, prio, ` P${task.priority}`),
          el("div.task-line2", { text: `Due ${deadlineName(task.deadline)} · prefers ${PREF_LABEL[task.preference].toLowerCase()}` })),
        el("div.task-status", {}, status, el("span.pen", { text: `${detail.total} pts` })));

      node.addEventListener("mouseenter", () => calendar.highlight(task.id));
      node.addEventListener("mouseleave", () => calendar.highlight(null));
      return node;
    };

    taskHost.append(el("div.side-label", { style: { padding: "10px 14px 4px" }, text: `Scheduled · ${scheduled.length}` }),
      el("div.task-list", {}, scheduled.map(row)));

    taskHost.append(el("div.side-label", { style: { padding: "12px 14px 4px", borderTop: "1px solid var(--hairline)" },
      text: `Unfinished · ${unfinished.length}` }));

    if (unfinished.length) {
      taskHost.append(el("div.task-list", {}, unfinished.map(row)));
    } else {
      taskHost.append(el("div.unfinished-tray.faint", { text: "Every task is scheduled." }));
    }
  }

  subscribe((_, patch) => {
    if ("scenarioVersion" in patch && visible) refresh();
    if (("beamWidth" in patch || "timeLimit" in patch) && visible) refresh();
  });

  return {
    element,
    hide() { visible = false; },
    show() {
      visible = true;
      if (state.preset && state.preset.view === "planner") setState({ selected: state.preset.algorithm === "beam" ? `beam_${state.beamWidth}` : state.preset.algorithm });
      if (!state.compare || state.compareKey === null) refresh();
      else render();
    }
  };
}
