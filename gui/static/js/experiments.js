// Experiments: charts of the CSV results written by experiments.py, using
// the summaries experiments.summarize() computes. Nothing is run here and
// nothing is invented: with no result files, the view says how to make them.

import { el, clear, icon, segmented, note, toast, fmtNumber, fmtMs, algorithmLabel, algorithmColor } from "./ui.js";
import { api } from "./store.js";
import { columnChart, lineChart, dataTable, chartPanel } from "./charts.js";

const TABS = [
  ["algorithms", "Algorithms"],
  ["beam", "Beam width"],
  ["optimality", "Optimality"],
  ["ablation", "Ablation"],
  ["rescheduling", "Rescheduling"]
];

const SIZE_COLORS = ["#84b9f3", "#257de0", "#0f4a96"];
const ABLATION_LABELS = {
  full: "Full objective", no_preference: "No preference",
  no_switching: "No switching", no_preference_no_switching: "Neither"
};

function orderAlgorithms(keys) {
  const rank = key => key === "greedy" ? [0, 0] : key === "astar" ? [0, 1] : key.startsWith("beam_") ? [1, Number(key.slice(5))] : [2, 0];
  return [...new Set(keys)].sort((a, b) => { const x = rank(a), y = rank(b); return x[0] - y[0] || x[1] - y[1]; });
}

export function createExperiments() {
  const element = el("section", { "aria-label": "Experiments" });
  let data = null;
  let sourceIndex = 0;
  let tab = "algorithms";
  let sizes = null;
  let algorithms = null;
  let ablationAlgorithm = null;
  let loading = false;

  async function load() {
    loading = true;
    render();
    try {
      data = await api("experiments", {});
      sourceIndex = 0;
      sizes = null;
      algorithms = null;
    } catch (error) {
      toast(error.message, "error");
    } finally {
      loading = false;
      render();
    }
  }

  function source() { return data && data.sources[sourceIndex]; }

  function render() {
    clear(element);

    if (loading && !data) {
      element.append(el("div.empty", {}, el("span.spinner"), " Reading result files…"));
      return;
    }

    if (!data || !data.sources.length) {
      element.append(el("div.panel", {}, el("div.empty", {},
        el("h3", { text: "No experiment results yet" }),
        el("p", { text: "This view reads the CSV files that experiments.py writes. None were found in results/ or results_*/ folders, so there is nothing to show; no numbers are made up." }),
        el("p", { text: "A quick smoke test (3 scenarios per size, about a minute):" }),
        el("div", {}, el("code.codeblock", { text: "python3 experiments.py --scenarios 3 --out results_smoke" })),
        el("p", { style: { marginTop: "10px" }, text: "The final run (30 scenarios per size):" }),
        el("div", {}, el("code.codeblock", { text: "python3 experiments.py" })),
        el("p", { style: { marginTop: "12px" } }, el("button.btn", { type: "button", onClick: load }, icon("restart"), "Check again")))));
      return;
    }

    const src = source();
    const comparison = src.summary.comparison || [];
    const allSizes = [...new Set(Object.values(src.summary).flat().map(r => r.size))].sort((a, b) => a - b);
    const allAlgorithms = orderAlgorithms(comparison.map(r => r.algorithm).concat((src.summary.rescheduling || []).map(r => r.algorithm)));
    if (!sizes) sizes = new Set(allSizes);
    if (!algorithms) algorithms = new Set(allAlgorithms);

    // Source and filters, one row above everything they scope
    const filters = el("div.filters");
    if (data.sources.length > 1) {
      filters.append(el("div.field", {}, el("span.field-label", { text: "Results" }),
        el("select.input", { onChange: event => { sourceIndex = Number(event.target.value); sizes = null; algorithms = null; render(); } },
          ...data.sources.map((s, i) => el("option", { value: i, selected: i === sourceIndex ? "selected" : null, text: `${s.name}/ · ${s.label}` })))));
    }
    filters.append(el("span", { class: src.kind === "final" ? "tag good" : "tag warn" }, src.kind === "final" ? icon("check") : icon("alert"), src.label));

    filters.append(el("div.field", {}, el("span.field-label", { text: "Sizes" }),
      ...allSizes.map(size => el("button.check-chip", { type: "button", "aria-pressed": String(sizes.has(size)),
        onClick: () => { toggle(sizes, size); render(); } }, `${size} tasks`))));

    filters.append(el("div.field", {}, el("span.field-label", { text: "Algorithms" }),
      ...allAlgorithms.map(key => el("button.check-chip", { type: "button", "aria-pressed": String(algorithms.has(key)),
        onClick: () => { toggle(algorithms, key); render(); } },
        el("i.swatch", { style: { background: algorithmColor(key, allAlgorithms) } }), algorithmLabel(key)))));

    filters.append(el("button.btn.small.ghost", { type: "button", style: { marginLeft: "auto" }, onClick: load }, icon("restart"), "Reload"));

    const tabs = el("div.tabs", { role: "tablist" }, ...TABS.map(([id, label]) =>
      el("button", { type: "button", role: "tab", "aria-selected": String(tab === id), onClick: () => { tab = id; render(); } }, label)));

    element.append(filters,
      src.kind !== "final" ? note("warn", el("strong", { text: "Smoke-test results. " }),
        `Only ${src.scenarios_per_size} scenario${src.scenarios_per_size === 1 ? "" : "s"} per workload size (the final run uses ${data.final_scenarios_per_size}). Use these to check the pipeline, not to draw conclusions.`) : "",
      el("div", { style: { height: "12px" } }), tabs);

    const ctx = { src, allAlgorithms, sizeList: allSizes.filter(s => sizes.has(s)),
      algList: allAlgorithms.filter(a => algorithms.has(a)) };

    const views = { algorithms: algorithmsTab, beam: beamTab, optimality: optimalityTab, ablation: ablationTab, rescheduling: reschedulingTab };
    element.append(views[tab](ctx));
  }

  function toggle(set, value) {
    if (set.has(value) && set.size > 1) set.delete(value);
    else set.add(value);
  }

  function missing(what) {
    return el("div.panel", {}, el("div.empty", {}, el("h3", { text: `No ${what} results in this folder` }),
      el("p", { text: "Run experiments.py with this experiment included, or pick another results folder." })));
  }

  function pick(rows, size, algorithm, extra = {}) {
    return rows.find(r => r.size === size && r.algorithm === algorithm && Object.entries(extra).every(([k, v]) => r[k] === v));
  }

  // Grouped columns: x = workload size, one column per algorithm
  function bySizeChart({ rows, field, title, subtitle, format, ctx, allowNegative = false, algList = ctx.algList }) {
    const present = algList.filter(a => rows.some(r => r.algorithm === a && r[field] !== null && r[field] !== undefined));
    const series = present.map(a => ({ label: algorithmLabel(a), color: algorithmColor(a, ctx.allAlgorithms),
      values: ctx.sizeList.map(size => { const r = pick(rows, size, a); return r ? r[field] : null; }) }));
    const tableRows = ctx.sizeList.flatMap(size => present.map(a => ({ size, algorithm: algorithmLabel(a), value: (pick(rows, size, a) || {})[field] })));

    return chartPanel(title, subtitle,
      columnChart({ categories: ctx.sizeList.map(s => `${s} tasks`), series, format, allowNegative, yLabel: title }),
      dataTable([{ key: "size", label: "Tasks", num: true }, { key: "algorithm", label: "Algorithm" },
        { key: "value", label: title, num: true, format: v => v === null || v === undefined ? "–" : format ? format(v) : fmtNumber(v, 2) }], tableRows));
  }

  // Lines over workload size on a log scale (runtime, expansions)
  function bySizeLogChart({ rows, field, title, subtitle, format, ctx, scale = 1 }) {
    const present = ctx.algList.filter(a => rows.some(r => r.algorithm === a && r[field]));
    const series = present.map(a => ({ label: algorithmLabel(a), color: algorithmColor(a, ctx.allAlgorithms),
      values: ctx.sizeList.map(size => { const r = pick(rows, size, a); return r && r[field] ? r[field] * scale : null; }) }));
    const tableRows = ctx.sizeList.flatMap(size => present.map(a => ({ size, algorithm: algorithmLabel(a), value: (pick(rows, size, a) || {})[field] })));

    return chartPanel(title, subtitle,
      lineChart({ x: ctx.sizeList, xLabels: ctx.sizeList.map(s => `${s} tasks`), series, format, logY: true, yLabel: title }),
      dataTable([{ key: "size", label: "Tasks", num: true }, { key: "algorithm", label: "Algorithm" },
        { key: "value", label: title, num: true, format: v => v === null || v === undefined ? "–" : format ? format(v * scale) : fmtNumber(v, 2) }], tableRows));
  }

  function algorithmsTab(ctx) {
    const rows = ctx.src.summary.comparison;
    if (!rows) return missing("comparison");
    const ms = v => fmtMs(v);

    return el("div.chart-grid", {},
      bySizeChart({ rows, field: "mean_penalty", title: "Mean total penalty", subtitle: "lower is better", ctx }),
      bySizeLogChart({ rows, field: "mean_runtime_ms", title: "Mean runtime", subtitle: "milliseconds, log scale", format: ms, ctx }),
      bySizeChart({ rows, field: "mean_on_time_pct", title: "Tasks finished on time", subtitle: "mean %, unfinished tasks count as not on time", format: v => `${fmtNumber(v, 0)}%`, ctx }),
      bySizeChart({ rows, field: "mean_unfinished", title: "Unfinished tasks", subtitle: "mean per scenario", format: v => fmtNumber(v, 1), ctx }),
      bySizeLogChart({ rows, field: "mean_states_expanded", title: "States expanded", subtitle: "mean per scenario, log scale; greedy does not search", format: v => fmtNumber(v), ctx }));
  }

  function beamTab(ctx) {
    const rows = ctx.src.summary.comparison;
    if (!rows) return missing("comparison");
    const widths = [...new Set(rows.filter(r => r.algorithm.startsWith("beam_")).map(r => Number(r.algorithm.slice(5))))].sort((a, b) => a - b);
    if (!widths.length) return missing("beam search");

    const hasGap = rows.some(r => r.algorithm.startsWith("beam_") && r.mean_optimality_gap !== null);
    const series = field => ctx.sizeList.map((size, i) => ({ label: `${size} tasks`, color: SIZE_COLORS[i % 3],
      values: widths.map(w => { const r = pick(rows, size, `beam_${w}`); return r ? r[field] : null; }) }));
    const table = field => dataTable([{ key: "size", label: "Tasks", num: true }, { key: "width", label: "Width", num: true },
      { key: "value", label: field, num: true, format: v => v === null || v === undefined ? "–" : fmtNumber(v, 2) }],
      ctx.sizeList.flatMap(size => widths.map(w => ({ size, width: w, value: (pick(rows, size, `beam_${w}`) || {})[field] }))));

    return el("div.stack", {},
      note("info", "Each line is one workload size. A wider beam keeps more alternatives at each slot, so it is never more restricted, but in a given scenario it is not guaranteed to find a cheaper schedule."),
      el("div.chart-grid", {},
        chartPanel(hasGap ? "Mean gap to the A* optimum" : "Mean total penalty", hasGap ? "averaged over scenarios A* solved within its time limit" : "no A* reference in these results",
          lineChart({ x: widths, xLabels: widths.map(String), series: series(hasGap ? "mean_optimality_gap" : "mean_penalty"), xTitle: "Beam width", format: v => fmtNumber(v, 1) }),
          table(hasGap ? "mean_optimality_gap" : "mean_penalty")),
        chartPanel("Mean runtime", "milliseconds",
          lineChart({ x: widths, xLabels: widths.map(String), series: series("mean_runtime_ms"), xTitle: "Beam width", format: v => fmtMs(v) }),
          table("mean_runtime_ms"))));
  }

  function optimalityTab(ctx) {
    const rows = ctx.src.summary.comparison;
    if (!rows) return missing("comparison");
    const astarRows = ctx.sizeList.map(size => pick(rows, size, "astar")).filter(Boolean);

    const timeoutTable = dataTable([
      { key: "size", label: "Tasks", num: true }, { key: "runs", label: "Runs", num: true },
      { key: "timeouts", label: "A* timeouts", num: true },
      { key: "rate", label: "Timeout rate", num: true, format: v => `${fmtNumber(v, 1)}%` }],
      astarRows.map(r => ({ size: r.size, runs: r.runs, timeouts: r.timeouts, rate: 100 * r.timeouts / r.runs })));

    const foundRows = ctx.sizeList.flatMap(size => ctx.algList.map(a => pick(rows, size, a)).filter(Boolean)
      .map(r => ({ size, algorithm: algorithmLabel(r.algorithm), found: r.optimal_found, of: r.runs_with_gap, gap: r.mean_optimality_gap })));

    return el("div.stack", {},
      note("info", "Gaps are measured only in scenarios where A* finished inside its time limit, so its answer is a proven optimum. Scenarios where A* timed out have no gap."),
      el("div.chart-grid", {},
        bySizeChart({ rows, field: "mean_optimality_gap", title: "Mean gap to the optimum", subtitle: "penalty points above A*'s proven optimum", format: v => fmtNumber(v, 1), ctx }),
        el("div.panel", {}, el("div.panel-head", {}, el("h3", { text: "A* time limit" })), el("div.panel-body", {}, timeoutTable)),
        el("div.panel", {}, el("div.panel-head", {}, el("h3", { text: "Optimum found" }), el("span.faint", { text: "scenarios where the schedule matched A*'s optimum" })),
          el("div.panel-body", {}, dataTable([
            { key: "size", label: "Tasks", num: true }, { key: "algorithm", label: "Algorithm" },
            { key: "found", label: "Optimal", num: true, format: (v, r) => v === null || v === undefined ? "–" : `${v} of ${r.of}` },
            { key: "gap", label: "Mean gap", num: true, format: v => v === null || v === undefined ? "–" : fmtNumber(v, 2) }], foundRows)))));
  }

  function ablationTab(ctx) {
    const rows = ctx.src.summary.ablation;
    if (!rows) return missing("ablation");
    const algs = orderAlgorithms(rows.map(r => r.algorithm));
    if (!ablationAlgorithm || !algs.includes(ablationAlgorithm)) ablationAlgorithm = algs.includes("astar") ? "astar" : algs[0];
    const configs = Object.keys(ABLATION_LABELS).filter(c => rows.some(r => r.config === c));

    const chart = (field, title, subtitle, format) => {
      const series = ctx.sizeList.map((size, i) => ({ label: `${size} tasks`, color: SIZE_COLORS[i % 3],
        values: configs.map(c => { const r = pick(rows, size, ablationAlgorithm, { config: c }); return r ? r[field] : null; }) }));
      return chartPanel(title, subtitle, columnChart({ categories: configs.map(c => ABLATION_LABELS[c]), series, format }),
        dataTable([{ key: "size", label: "Tasks", num: true }, { key: "config", label: "Planned with" },
          { key: "value", label: title, num: true, format: v => v === null || v === undefined ? "–" : fmtNumber(v, 2) }],
          ctx.sizeList.flatMap(size => configs.map(c => ({ size, config: ABLATION_LABELS[c], value: (pick(rows, size, ablationAlgorithm, { config: c }) || {})[field] })))));
    };

    return el("div.stack", {},
      el("div.row", {}, el("span.field-label", { text: "Algorithm" }),
        segmented(algs.map(a => ({ value: a, label: algorithmLabel(a) })), ablationAlgorithm, v => { ablationAlgorithm = v; render(); })),
      note("info", "Each schedule was planned with a penalty switched off, then scored with the full objective. This shows what each penalty actually changes in the plans."),
      el("div.chart-grid", {},
        chart("mean_penalty", "Total penalty, full objective", "mean per scenario", v => fmtNumber(v, 1)),
        chart("mean_preference_violations", "Slots outside the preferred period", "mean per scenario", v => fmtNumber(v, 1)),
        chart("mean_category_switches", "Category switches", "mean per scenario", v => fmtNumber(v, 1))));
  }

  function reschedulingTab(ctx) {
    const rows = ctx.src.summary.rescheduling;
    if (!rows) return missing("rescheduling");

    const changeRows = ctx.sizeList.flatMap(size => ctx.algList.map(a => pick(rows, size, a)).filter(Boolean).map(r => ({
      size, algorithm: algorithmLabel(r.algorithm), runs: r.runs, disrupted: r.disrupted_runs,
      original: r.mean_original_penalty, revised: r.mean_revised_penalty, change: r.mean_penalty_change,
      moved: r.mean_moved, dropped: r.mean_dropped, added: r.mean_added, timeouts: r.replan_timeouts })));

    return el("div.stack", {},
      note("info", el("strong", { text: "End-to-end adaptation. " }),
        "Each algorithm replans its own original schedule, so different algorithms may start replanning from different completed work. These numbers compare each algorithm's whole plan-then-adapt pipeline, not identical replanning problems. Moved, dropped and added are measured afterwards; the objective never rewards fewer changes."),
      el("div.chart-grid", {},
        bySizeChart({ rows, field: "mean_penalty_change", title: "Penalty change after replanning", subtitle: "mean revised minus original; a non-optimal plan can improve", format: v => fmtNumber(v, 1), ctx, allowNegative: true }),
        bySizeLogChart({ rows, field: "mean_replan_runtime_ms", title: "Replanning runtime", subtitle: "milliseconds, log scale", format: v => fmtMs(v), ctx }),
        bySizeChart({ rows, field: "mean_moved", title: "Tasks moved", subtitle: "mean per scenario", format: v => fmtNumber(v, 1), ctx })),
      el("div.panel", {}, el("div.panel-head", {}, el("h3", { text: "Rescheduling summary" }), el("span.faint", { text: "means per scenario" })),
        dataTable([
          { key: "size", label: "Tasks", num: true }, { key: "algorithm", label: "Algorithm" },
          { key: "disrupted", label: "Tasks hit", num: true, format: (v, r) => `${v} of ${r.runs}` },
          { key: "original", label: "Original", num: true, format: v => fmtNumber(v, 1) },
          { key: "revised", label: "Revised", num: true, format: v => fmtNumber(v, 1) },
          { key: "change", label: "Change", num: true, format: v => fmtNumber(v, 1) },
          { key: "moved", label: "Moved", num: true, format: v => fmtNumber(v, 2) },
          { key: "dropped", label: "Dropped", num: true, format: v => fmtNumber(v, 2) },
          { key: "added", label: "Added", num: true, format: v => fmtNumber(v, 2) },
          { key: "timeouts", label: "Timeouts", num: true }], changeRows)));
  }

  let loaded = false;

  return {
    element,
    show() {
      if (!loaded) { loaded = true; load(); }
      else render();
    }
  };
}
