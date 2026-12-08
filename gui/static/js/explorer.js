// Search Explorer: replays a real, instrumented run of greedy, A* or beam
// search step by step. Every state, ranking and outcome shown comes from the
// trace recorded inside the Python algorithm (search_trace.py).

import { el, clear, icon, segmented, note, toast, fmtNumber, fmtMs, slotName, deadlineName,
  CATEGORY_LABEL, algorithmLabel } from "./ui.js";
import { state, subscribe, api, scenarioBody } from "./store.js";
import { Calendar } from "./calendar.js";
import { svg, linearTicks } from "./charts.js";

const OUTCOMES = {
  queued: ["Queued", "Added to the frontier"],
  cheaper_path: ["Queued, cheaper path", "Same slot, tasks done and adjacent category as a queued state, but cheaper; replaces it"],
  dominated: ["Dominated", "An equivalent state was already reached at equal or lower cost"],
  pruned: ["Pruned", "f ≥ incumbent: it cannot lead to a cheaper schedule"],
  improved: ["New incumbent", "A complete schedule cheaper than the best so far"],
  terminal: ["Complete, not better", "A complete schedule, but not cheaper than the incumbent"]
};

const SPEEDS = [0.5, 1, 2, 4];

export function createExplorer() {
  const element = el("section.stack", { "aria-label": "Search Explorer" });
  const toolbar = el("div.row");
  const player = el("div.player");
  const body = el("div.stack");
  element.append(toolbar, player, body);

  let algorithm = "astar";
  let trace = null;
  let traceKey = null;
  let frames = [];
  let index = 0;
  let playing = false;
  let speed = 1;
  let timer = null;
  let inspected = null;      // node id chosen by the user, or null for the current one
  let visible = false;
  let loading = false;
  let layout = null;         // persistent parts of the current algorithm's layout

  // -------------------------------------------------------------------------
  // Loading a trace
  // -------------------------------------------------------------------------

  async function load(force = false) {
    const key = JSON.stringify([algorithm, state.size, state.seed, state.availability, state.beamWidth, state.timeLimit]);
    if (!force && trace && key === traceKey) return;

    stop();
    loading = true;
    renderToolbar();
    body.classList.add("loading-veil", "is-loading");

    try {
      const data = await api("trace", scenarioBody({ algorithm }));
      trace = data;
      traceKey = key;
      buildFrames();
      index = 0;
      inspected = null;
      layout = null;
      clear(body);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      loading = false;
      body.classList.remove("is-loading");
      renderToolbar();
      if (trace) show(index);
    }
  }

  function buildFrames() {
    frames = [];
    if (trace.algorithm === "astar") frames.push({ type: "start" });
    for (const step of trace.steps) frames.push(step);
    frames.push({ type: "finish" });
  }

  // -------------------------------------------------------------------------
  // Toolbar and player
  // -------------------------------------------------------------------------

  function renderToolbar() {
    clear(toolbar);
    toolbar.append(
      segmented([
        { value: "greedy", label: "Greedy" },
        { value: "astar", label: "A*" },
        { value: "beam", label: `Beam (w = ${state.beamWidth})` }
      ], algorithm, value => { algorithm = value; load(); }, { label: "Algorithm" }),
      el("button.btn.small", { type: "button", onClick: () => load(true), disabled: loading },
        icon("restart"), "Run again"));

    if (loading) {
      toolbar.append(el("span.muted", {}, el("span.spinner"), " Running the instrumented search…"));
    } else if (trace) {
      toolbar.append(el("span.faint", { style: { marginLeft: "auto" },
        text: `${state.size} tasks · seed ${state.seed} · instrumented run ${fmtMs(trace.instrumented_runtime_ms)} (recording adds overhead; see the Planner for real runtimes)` }));
    }
  }

  function renderPlayer() {
    clear(player);
    if (!trace) return;

    const total = frames.length;
    const range = el("input", { type: "range", min: 0, max: total - 1, value: index, "aria-label": "Step",
      onInput: event => { stop(); show(Number(event.target.value)); } });

    player.append(
      el("button.btn.small.icon-only", { type: "button", title: "Restart", "aria-label": "Restart", onClick: () => { stop(); show(0); } }, icon("restart")),
      el("button.btn.small.icon-only", { type: "button", title: "Previous step (←)", "aria-label": "Previous step", onClick: () => { stop(); show(index - 1); } }, icon("prev")),
      el("button.btn.small.primary", { type: "button", style: { minWidth: "78px" }, onClick: togglePlay },
        icon(playing ? "pause" : "play"), playing ? "Pause" : "Play"),
      el("button.btn.small.icon-only", { type: "button", title: "Next step (→)", "aria-label": "Next step", onClick: () => { stop(); show(index + 1); } }, icon("next")),
      el("button.btn.small.icon-only", { type: "button", title: "Jump to the result", "aria-label": "Jump to the result", onClick: () => { stop(); show(total - 1); } }, icon("end")),
      el("div.timeline", {}, range, el("span.step-label", { text: stepLabel() })),
      el("span.field-label", { text: "Speed" }),
      segmented(SPEEDS.map(s => ({ value: s, label: `${s}×` })), speed, value => {
        speed = value; if (playing) { stop(); play(); } else renderPlayer();
      }, { label: "Playback speed" }));
  }

  function stepLabel() {
    const frame = frames[index];
    const of = frames.length - 1;
    if (frame.type === "finish") return `Result · ${of} of ${of}`;
    if (frame.type === "start") return `Start · 0 of ${of}`;
    return `Step ${index + (trace.algorithm === "astar" ? 0 : 1)} of ${of}`;
  }

  function togglePlay() { playing ? stop() : play(); }

  function play() {
    if (index >= frames.length - 1) show(0);
    playing = true;
    const interval = (trace.algorithm === "astar" ? 650 : 900) / speed;
    timer = setInterval(() => {
      if (index >= frames.length - 1) { stop(); return; }
      show(index + 1);
    }, interval);
    renderPlayer();
  }

  function stop() {
    if (timer) clearInterval(timer);
    timer = null;
    if (playing) { playing = false; renderPlayer(); }
  }

  function show(i) {
    index = Math.max(0, Math.min(frames.length - 1, i));
    inspected = null;
    renderPlayer();
    if (trace.algorithm === "greedy") renderGreedy();
    else if (trace.algorithm === "astar") renderAstar();
    else renderBeam();
  }

  // -------------------------------------------------------------------------
  // Shared helpers
  // -------------------------------------------------------------------------

  const taskById = id => trace.tasks.find(task => task.id === id);
  const node = id => trace.nodes[id];

  function decision(n) {
    if (!n) return "–";
    if (n.parent === null || n.parent === undefined) {
      return n.completed.length === 0 && n.slot === 0 ? "Empty week" : `Start at ${slotName(n.slot)}`;
    }
    const parent = node(n.parent);
    const added = n.completed.filter(id => !parent.completed.includes(id));
    if (added.length) return `Place T${added[0]} at ${slotName(parent.slot)}`;
    return `Leave ${slotName(parent.slot)} empty`;
  }

  function pathTo(n) {
    const steps = [];
    let current = n;
    let guard = 0;
    while (current && current.parent !== null && current.parent !== undefined && guard++ < 40) {
      steps.unshift(current);
      current = node(current.parent);
    }

    const out = el("div.path");
    if (!steps.length) return out.append(el("span.step", { text: "Start" })), out;

    let skips = 0;
    const flush = () => { if (skips) { out.append(el("span.step.faint", { text: `skip ×${skips}` }), el("span.sep", { text: "›" })); skips = 0; } };

    for (const s of steps) {
      const parent = node(s.parent);
      const added = s.completed.filter(id => !parent.completed.includes(id));
      if (!added.length) { skips++; continue; }
      flush();
      out.append(el("span.step", { text: `T${added[0]} @ ${slotName(parent.slot)}` }), el("span.sep", { text: "›" }));
    }
    flush();
    if (out.lastChild) out.lastChild.remove();
    return out;
  }

  function miniCalendar(calendar, n, { current = true } = {}) {
    calendar.render({
      tasks: trace.tasks,
      schedule: n.schedule,
      availability: trace.availability,
      details: null,
      undecidedFrom: n.terminal ? null : n.slot,
      currentSlot: current && !n.terminal ? n.slot : null,
      animation: "flip"
    });
  }

  function outcomeTag(outcome) {
    const [label, title] = OUTCOMES[outcome] || [outcome, ""];
    return el(`span.outcome.o-${outcome}`, { title }, el("i.dot"), label);
  }

  function metricStrip(items) {
    return el("div.metrics", {}, ...items.map(([label, value, sub]) =>
      el("div.metric", {}, el("div.metric-label", { text: label }),
        el("div.metric-value", {}, value), el("div.metric-sub", { text: sub || "" }))));
  }

  function truncationNote() {
    if (!trace.truncated) return null;
    const unit = trace.algorithm === "astar" ? "expansions" : "steps";
    const total = trace.algorithm === "astar" ? trace.totals.expanded : trace.steps.length + trace.truncated;
    return note("warn", el("strong", { text: "Summarized trace. " }),
      `Every decision of the first ${fmtNumber(trace.steps.length)} of ${fmtNumber(total)} ${unit} is shown in full. ` +
      `The remaining ${fmtNumber(trace.truncated)} were recorded only as totals${trace.algorithm === "astar" ? " (and as points on the bound chart)" : ""}, so the page stays responsive. Nothing shown is simulated.`);
  }

  // -------------------------------------------------------------------------
  // Greedy
  // -------------------------------------------------------------------------

  function renderGreedy() {
    const frame = frames[index];

    if (!layout || layout.kind !== "greedy") {
      clear(body);
      layout = { kind: "greedy", calendar: new Calendar({ label: "Schedule so far" }),
        decision: el("div.panel"), head: el("div.panel-head"), summary: el("div") };
      body.append(layout.summary,
        el("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1.25fr) minmax(0, 1fr)", gap: "16px", alignItems: "start" } },
          el("div.panel", {}, layout.head, el("div.panel-body", {}, layout.calendar.root)),
          layout.decision));
    }

    const last = trace.steps[trace.steps.length - 1];
    const schedule = frame.type === "finish" ? trace.result.schedule : frame.schedule;
    const placed = schedule.filter(v => v !== null);

    clear(layout.head).append(el("h2", { text: frame.type === "finish" ? "Final greedy schedule" : "Schedule so far" }),
      el("div.spacer"), el("span.faint", { text: `${new Set(placed).size} of ${trace.tasks.length} tasks placed` }));

    layout.calendar.render({
      tasks: trace.tasks, schedule, availability: trace.availability,
      details: frame.type === "finish" ? trace.summary.tasks : null,
      // A placement is shown by highlighting the placed task; an empty slot by marking the slot
      currentSlot: frame.type === "finish" || frame.chosen !== null ? null : frame.slot,
      chosen: frame.type !== "finish" ? frame.chosen : null,
      animation: "flip"
    });

    clear(layout.summary).append(note("info", el("strong", { text: "Greedy, earliest deadline first. " }),
      "It walks the week one slot at a time. At each slot it places the feasible task with the earliest deadline (ties: higher priority, then lower id) and never revisits a decision. It does not look at preferences or category switches."));

    clear(layout.decision);

    if (frame.type === "finish") {
      layout.decision.append(el("div.panel-head", {}, el("h2", { text: "Result" })),
        el("div.panel-body.stack", {},
          metricStrip([["Penalty", fmtNumber(trace.result.penalty)],
            ["Decisions", fmtNumber(trace.totals.slots || 0), `${trace.totals.placed || 0} placed · ${trace.totals.skipped || 0} skipped`]]),
          el("p.explain", {}, `Greedy stopped ${last && last.slot !== undefined ? `after ${slotName(last.slot)}` : "immediately"}`,
            trace.summary.metrics.unfinished_tasks ? ` with ${trace.summary.metrics.unfinished_tasks} task(s) unfinished.` : " with every task placed.",
            " One pass, no search: that is why it is fast, and why it can be far from optimal.")));
      return;
    }

    const feasible = frame.feasible;
    const pending = frame.pending.map(taskById);
    const ordered = [...feasible.map(taskById), ...pending.filter(t => !feasible.includes(t.id))];

    const table = el("table.data");
    table.append(el("thead", {}, el("tr", {}, el("th", { text: "#" }), el("th", { text: "Task" }),
      el("th", { text: "Due" }), el("th.num", { text: "Priority" }), el("th", { text: "Here" }))));
    const tbody = el("tbody");

    for (const task of ordered) {
      const rank = feasible.indexOf(task.id);
      let status;
      if (task.id === frame.chosen) status = el("span.outcome.o-chosen", {}, el("i.dot"), "Placed");
      else if (rank >= 0) status = el("span.outcome.o-feasible", {}, el("i.dot"), "Fits");
      else status = el("span.outcome.o-infeasible", {}, el("i.dot"), "No fit");

      tbody.append(el(`tr${task.id === frame.chosen ? ".selected" : rank < 0 ? ".discarded" : ""}`, {},
        el("td.num", { text: rank >= 0 ? rank + 1 : "–" }),
        el("td", {}, el("span.row", { style: { gap: "7px", flexWrap: "nowrap" } },
          el("i.swatch", { style: { background: `var(--${task.category})` } }),
          el("b", { text: `T${task.id}` }), el("span.faint", { text: `${CATEGORY_LABEL[task.category]} · ${task.duration} slot${task.duration > 1 ? "s" : ""}` }))),
        el("td", { text: deadlineName(task.deadline).replace("end of ", "") }),
        el("td.num", { text: task.priority }),
        el("td", {}, status)));
    }
    table.append(tbody);

    const chosen = frame.chosen !== null ? taskById(frame.chosen) : null;
    layout.decision.append(
      el("div.decision", {}, el("span.decision-title", { text: slotName(frame.slot, false) }),
        el("span.tag", { text: `slot ${frame.slot}` }), el("div.spacer"),
        chosen ? el("span.tag.ink", { text: `Place T${chosen.id}` }) : el("span.tag", { text: "Leave empty" })),
      el("div.panel-body", { style: { paddingBottom: "6px" } }, el("p.explain", { style: { margin: 0 } },
        chosen
          ? [`${feasible.length} of ${pending.length} pending task${pending.length > 1 ? "s" : ""} fit here. `,
             el("b", { text: `T${chosen.id}` }), ` has the earliest deadline (${deadlineName(chosen.deadline)}), so greedy places it.`]
          : ["No pending task fits at this slot (it is unavailable, or every task would run past the end of the day), so greedy leaves it empty."])),
      el("div.table-wrap", {}, table));
  }

  // -------------------------------------------------------------------------
  // A*
  // -------------------------------------------------------------------------

  function renderAstar() {
    const frame = frames[index];

    if (!layout || layout.kind !== "astar") {
      clear(body);
      layout = {
        kind: "astar",
        metrics: el("div"),
        state: el("div.panel"),
        calendar: new Calendar({ label: "Partial schedule" }),
        successors: el("div.panel"),
        frontier: el("div.panel"),
        bound: el("div.panel"),
        notes: el("div.stack")
      };
      layout.calendar.root.style.setProperty("--row-h", "50px");
      body.append(layout.notes, layout.metrics,
        el("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1.1fr) minmax(0, 1fr)", gap: "16px", alignItems: "start" } },
          layout.state, el("div.stack", {}, layout.successors)),
        el("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "16px", alignItems: "start" } },
          layout.frontier, layout.bound));
    }

    const expansionFrames = frames.filter(f => f.type === "expand");
    const step = frame.type === "expand" ? frame : null;
    const incumbent = step ? step.incumbent : frame.type === "start" ? trace.start.incumbent : trace.result.penalty;
    const discarded = step ? Object.entries(step.successor_counts).filter(([k]) => ["pruned", "dominated"].includes(k)).reduce((a, [, v]) => a + v, 0) : null;

    // Notes
    clear(layout.notes).append(note("info", el("strong", { text: "A* with branch and bound. " }),
      "It always expands the open state with the lowest f = g + h: g is the penalty already paid, h an optimistic estimate of what is left. ",
      "The greedy schedule is the first incumbent. Any state with f ≥ incumbent is pruned, and the search stops when the lowest f left reaches the incumbent: then no unexplored state can do better, so the incumbent is optimal."));
    const truncated = truncationNote();
    if (truncated) layout.notes.append(truncated);

    // Metrics
    clear(layout.metrics);
    if (frame.type === "finish") {
      const r = trace.result;
      layout.metrics.append(metricStrip([
        ["Result", fmtNumber(r.penalty), r.timed_out ? "best schedule found" : "optimal penalty"],
        ["States expanded", fmtNumber(r.states_expanded), `${fmtNumber(trace.totals.queued || 0)} queued in total`],
        ["Pruned", fmtNumber(trace.totals.pruned || 0), "f ≥ incumbent"],
        ["Dominated", fmtNumber((trace.totals.dominated || 0) + (trace.totals.stale_skipped || 0)), "equivalent state cheaper"],
        ["Incumbent updates", fmtNumber(trace.incumbents.length - 1), `greedy started at ${trace.incumbents[0].penalty}`]
      ]));
    } else {
      layout.metrics.append(metricStrip([
        ["Expansion", step ? fmtNumber(step.expansion) : "0", `of ${fmtNumber(trace.totals.expanded || 0)} in this search`],
        ["Current f", step ? fmtNumber(step.f) : fmtNumber(node(trace.start.node).f), "lowest in the frontier"],
        ["Incumbent", fmtNumber(incumbent), step && step.incumbent < step.incumbent_before ? `improved from ${step.incumbent_before}` : "best complete schedule so far"],
        ["Frontier", step ? fmtNumber(step.frontier_size) : "1", "open states after this step"],
        ["Discarded here", step ? fmtNumber(discarded) : "0", "pruned or dominated successors"]
      ]));
    }

    renderAstarState(frame);
    renderAstarSuccessors(frame);
    renderAstarFrontier(frame);
    renderBoundChart(step ? step.expansion : frame.type === "finish" ? null : 0);
  }

  function renderAstarState(frame) {
    let n;
    let heading;

    if (inspected !== null) {
      n = node(inspected);
      heading = `Inspecting state #${n.id}`;
    } else if (frame.type === "expand") {
      n = node(frame.node);
      heading = "Expanding";
    } else if (frame.type === "start") {
      n = node(trace.start.node);
      heading = "Start state";
    } else {
      n = null;
      heading = trace.result.timed_out ? "Time limit reached" : "Optimality proven";
    }

    clear(layout.state);
    const head = el("div.panel-head", {}, el("h2", { text: heading }));

    if (inspected !== null) {
      head.append(el("div.spacer"), el("button.btn.small.ghost", { type: "button", onClick: () => { inspected = null; renderAstar(); } }, "Back to current"));
    }

    if (!n) {
      const r = trace.result;
      let message;
      if (r.timed_out) {
        message = `The ${trace.time_limit} s limit ran out before optimality was proven. A* returns its incumbent (penalty ${r.penalty}), a complete schedule, but cannot claim it is optimal.`;
      } else if (r.reason === "bound") {
        message = `The lowest f left in the frontier (${r.lowest_f}) is not below the incumbent (${r.penalty}). Since h never overestimates, no remaining state can lead to a cheaper schedule: penalty ${r.penalty} is optimal.`;
      } else {
        message = `Every open state was expanded or pruned. The incumbent (penalty ${r.penalty}) is optimal.`;
      }

      layout.state.append(head, el("div.panel-body.stack", {},
        el("div.row", {}, r.timed_out ? el("span.tag.warn", {}, icon("clock"), "Timed out") : el("span.tag.good", {}, icon("check"), "Proven optimal")),
        el("p.explain", { style: { margin: 0 }, text: message }),
        layout.calendar.root));
      layout.calendar.render({ tasks: trace.tasks, schedule: r.schedule, availability: trace.availability,
        details: trace.summary.tasks, animation: "flip" });
      return;
    }

    layout.state.append(head, el("div.panel-body.stack", {},
      el("div.formula", {},
        el("span", {}, el("span.lbl", { text: "g · paid so far" }), el("b", { text: n.g })),
        el("span.op", { text: "+" }),
        el("span", {}, el("span.lbl", { text: "h · estimate left" }), el("b", { text: n.h })),
        el("span.op", { text: "=" }),
        el("span", {}, el("span.lbl", { text: "f" }), el("b", { text: n.f })),
        el("span.faint", { style: { marginLeft: "auto", fontSize: "12.5px" },
          text: n.terminal ? "complete schedule" : `next decision: ${slotName(n.slot)} · ${n.completed.length} task${n.completed.length === 1 ? "" : "s"} placed` })),
      pathTo(n),
      layout.calendar.root));
    miniCalendar(layout.calendar, n);
  }

  function stateRow(n, extra, { onClick } = {}) {
    return el(`tr.clickable${inspected === n.id ? ".selected" : ""}`, { tabindex: "0",
      onClick: onClick || (() => { inspected = n.id; renderAstar(); }) },
      el("td", { text: decision(n) }),
      el("td.num", { text: n.g }), el("td.num", { text: n.terminal ? "0" : n.h }), el("td.num", {}, el("b", { text: n.f })),
      ...extra);
  }

  function renderAstarSuccessors(frame) {
    clear(layout.successors);

    if (frame.type !== "expand") {
      layout.successors.append(el("div.panel-head", {}, el("h2", { text: frame.type === "start" ? "Before the search" : "How the search went" })),
        el("div.panel-body", {}, frame.type === "start"
          ? el("p.explain", { style: { margin: 0 } }, `Greedy gives the first incumbent: penalty `, el("b", { text: trace.start.incumbent }),
              `. The frontier holds just the empty week. Press Play or step forward to watch A* expand states.`)
          : outcomeTotals()));
      return;
    }

    const counts = frame.successor_counts;
    const total = Object.values(counts).reduce((a, b) => a + b, 0);
    const table = el("table.data");
    table.append(el("thead", {}, el("tr", {}, el("th", { text: "Successor" }), el("th.num", { text: "g" }),
      el("th.num", { text: "h" }), el("th.num", { text: "f" }), el("th", { text: "Outcome" }))));
    table.append(el("tbody", {}, ...frame.successors.map(s => stateRow(node(s.node), [el("td", {}, outcomeTag(s.outcome))]))));

    layout.successors.append(
      el("div.panel-head", {}, el("h2", { text: "Successors generated" }), el("span.count", { text: total }),
        el("div.spacer"), frame.stale_skipped ? el("span.faint", { text: `${frame.stale_skipped} outdated queue entr${frame.stale_skipped > 1 ? "ies" : "y"} skipped first` }) : null),
      el("div.state-list.table-wrap", {}, table),
      frame.successors.length < total ? el("div.panel-foot", { text: `Showing ${frame.successors.length} of ${total}.` }) : "",
      frame.interrupted ? el("div.panel-foot", { text: "The time limit ran out part way through this expansion." }) : "");
  }

  function outcomeTotals() {
    const rows = Object.keys(OUTCOMES).filter(k => trace.totals[k]).map(k => ({ k, v: trace.totals[k] }));
    if (trace.totals.stale_skipped) rows.push({ k: "stale", v: trace.totals.stale_skipped });
    const table = el("table.data", {}, el("tbody", {}, ...rows.map(({ k, v }) => el("tr", {},
      el("td", {}, k === "stale" ? el("span.outcome.o-dominated", {}, el("i.dot"), "Outdated queue entry") : outcomeTag(k)),
      el("td.num", { text: fmtNumber(v) }),
      el("td.faint", { style: { whiteSpace: "normal" }, text: k === "stale" ? "A cheaper path to the same state was queued later" : OUTCOMES[k][1] })))));
    return el("div.stack", {}, el("p.explain", { style: { margin: 0 },
      text: "What happened to every successor A* generated during the whole search:" }), table);
  }

  function renderAstarFrontier(frame) {
    clear(layout.frontier);
    const head = el("div.panel-head", {}, el("h2", { text: "Frontier" }), el("span.faint", { text: "open states with the lowest f, after this step" }));

    if (frame.type !== "expand" || !frame.frontier.length) {
      layout.frontier.append(head, el("div.panel-body.faint", {
        text: frame.type === "start" ? "The frontier starts with the empty week only." :
          frame.type === "finish" ? (trace.result.timed_out ? "Search stopped by the time limit." : "Every state left in the frontier has f ≥ the incumbent.") :
            "The frontier is empty." }));
      return;
    }

    const table = el("table.data");
    table.append(el("thead", {}, el("tr", {}, el("th", { text: "Last decision" }), el("th.num", { text: "g" }),
      el("th.num", { text: "h" }), el("th.num", { text: "f" }), el("th.num", { text: "Placed" }))));
    table.append(el("tbody", {}, ...frame.frontier.map((id, rank) => {
      const n = node(id);
      return stateRow(n, [el("td.num", { text: n.completed.length })]);
    })));

    layout.frontier.append(head, el("div.state-list.table-wrap", {}, table),
      el("div.panel-foot", { text: `${fmtNumber(frame.frontier_size)} entries in the queue. A* keeps all of them until the bound rules them out; beam search would discard most of them now.` }));
  }

  // Every expansion's f (rising) against the incumbent (falling): the search
  // ends where they meet
  function renderBoundChart(current) {
    clear(layout.bound);
    const points = trace.bound_points;
    // Drawn at the panel's real width so text stays the same size on any screen
    const width = Math.max(420, Math.round((layout.bound.clientWidth || 560) - 32)), height = 220;
    const m = { top: 14, right: 12, bottom: 30, left: 40 };
    const pw = width - m.left - m.right, ph = height - m.top - m.bottom;
    const last = Math.max(1, points.length ? points[points.length - 1][0] : 1);
    const maxY = Math.max(1, trace.incumbents[0].penalty, ...points.map(p => p[1]));
    const ticks = linearTicks(0, maxY, 4);
    const top = ticks[ticks.length - 1];
    const x = v => m.left + pw * (v / last);
    const y = v => m.top + ph * (1 - v / top);

    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img",
      "aria-label": "f of each expanded state and the incumbent penalty over the search" });
    for (const t of ticks) root.append(svg("line", { class: "gridline", x1: m.left, x2: width - m.right, y1: y(t), y2: y(t) }),
      svg("text", { x: m.left - 6, y: y(t) + 4, "text-anchor": "end" }, fmtNumber(t)));
    root.append(svg("line", { class: "axis", x1: m.left, x2: width - m.right, y1: m.top + ph, y2: m.top + ph }),
      svg("text", { x: m.left, y: height - 6 }, "0"),
      svg("text", { x: width - m.right, y: height - 6, "text-anchor": "end" }, `${fmtNumber(last)} expansions`));

    // Incumbent as a step line
    const inc = trace.incumbents;
    let d = `M${x(0)},${y(inc[0].penalty)}`;
    for (let i = 1; i < inc.length; i++) d += ` H${x(inc[i].expansion)} V${y(inc[i].penalty)}`;
    d += ` H${x(last)}`;
    root.append(svg("path", { d, fill: "none", stroke: "#1c1c1e", "stroke-width": 2 }));

    // f of expanded states (downsampled to the plot width)
    const stride = Math.max(1, Math.floor(points.length / 600));
    let fd = "";
    points.forEach(([e, f], i) => { if (i % stride === 0 || i === points.length - 1) fd += `${fd ? "L" : "M"}${x(e).toFixed(1)},${y(f).toFixed(1)} `; });
    if (fd) root.append(svg("path", { d: fd, fill: "none", stroke: "#257de0", "stroke-width": 2, "stroke-linejoin": "round" }));

    if (current !== null && current !== undefined && current > 0) {
      root.append(svg("line", { x1: x(current), x2: x(current), y1: m.top, y2: m.top + ph, stroke: "#8b8b86", "stroke-width": 1 }));
      const point = points[current - 1];
      if (point) root.append(svg("circle", { cx: x(point[0]), cy: y(point[1]), r: 4.5, fill: "#257de0", stroke: "#fff", "stroke-width": 2 }));
    }

    const recorded = trace.steps.length;
    const legendNode = el("div.legend", {},
      el("span.legend-item", {}, el("i.swatch.line", { style: { background: "#257de0" } }), "f of the expanded state"),
      el("span.legend-item", {}, el("i.swatch.line", { style: { background: "#1c1c1e" } }), "Incumbent penalty"));

    layout.bound.append(el("div.panel-head", {}, el("h2", { text: "Closing the gap" }),
      el("span.faint", { text: "the search ends where the lines meet" })),
      el("div.panel-body", {}, legendNode, el("div.chart", {}, root),
        el("div.chart-sub", { style: { marginTop: "6px" }, text: `All ${fmtNumber(points.length)} expansions are plotted${trace.truncated ? `; step-by-step detail covers the first ${recorded}` : ""}. f never decreases because the heuristic is consistent.` })));
  }

  // -------------------------------------------------------------------------
  // Beam search
  // -------------------------------------------------------------------------

  function renderBeam() {
    const frame = frames[index];

    if (!layout || layout.kind !== "beam") {
      clear(body);
      layout = { kind: "beam", notes: el("div.stack"), metrics: el("div"), buckets: el("div.panel"),
        candidates: el("div.panel"), inspector: el("div.panel"), calendar: new Calendar({ label: "Selected state" }) };
      layout.calendar.root.style.setProperty("--row-h", "50px");
      body.append(layout.notes, layout.metrics, layout.buckets,
        el("div", { style: { display: "grid", gridTemplateColumns: "minmax(0, 1.15fr) minmax(0, 1fr)", gap: "16px", alignItems: "start" } },
          layout.candidates, layout.inspector));
      buildBuckets();
    }

    clear(layout.notes).append(note("info", el("strong", { text: `Beam search, width ${trace.beam_width}. ` }),
      "States are grouped by the time slot they are deciding about, not by how many decisions they have made: tasks last 1 to 3 slots, so states after the same number of decisions can be at very different points in the week. ",
      "At each slot, duplicates are merged, the rest are ranked by f (then more tasks done, then lower g), and only the best ", el("b", { text: String(trace.beam_width) }),
      " are expanded. Everything below the cut is discarded for good."));

    const finish = frame.type === "finish";
    const totals = trace.totals;

    clear(layout.metrics);
    if (finish) {
      layout.metrics.append(metricStrip([
        ["Result", fmtNumber(trace.result.penalty), "best complete schedule kept"],
        ["States expanded", fmtNumber(trace.result.states_expanded), `at most ${trace.beam_width} per slot`],
        ["Duplicates merged", fmtNumber(totals.duplicates || 0)],
        ["Dropped by width", fmtNumber(totals.dropped_by_width || 0), "never reconsidered"],
        ["Complete schedules", fmtNumber(trace.result.terminal_states), "compared at the end"]
      ]));
    } else {
      const dropped = trace.steps.slice(0, index + 1).reduce((a, s) => a + s.dropped_by_width, 0);
      layout.metrics.append(metricStrip([
        ["Slot", slotName(frame.slot), `slot ${frame.slot} of 19`],
        ["Candidates", fmtNumber(frame.candidates), "states waiting at this slot"],
        ["Duplicates merged", fmtNumber(frame.duplicates_removed), "same tasks done, same neighbour"],
        ["Kept", fmtNumber(frame.kept), `beam width ${frame.beam_width}`],
        ["Dropped by width", fmtNumber(frame.dropped_by_width), `${fmtNumber(dropped)} so far, all discarded`]
      ]));
    }

    updateBuckets(finish ? null : frame);
    renderBeamCandidates(frame);
    renderBeamInspector(frame);
  }

  function buildBuckets() {
    const bars = el("div.buckets");
    const axis = el("div.bucket-axis");
    layout.bucketBars = [];
    for (let s = 0; s <= 20; s++) {
      const bar = el("div.bucket-bar");
      const count = el("div.bucket-count");
      const bucket = el("div.bucket", { title: s === 20 ? "Complete schedules" : slotName(s) }, count, bar);
      layout.bucketBars.push({ bucket, bar, count });
      bars.append(bucket);
      axis.append(el(`span${s % 4 === 0 ? ".day" : ""}`, { text: s === 20 ? "end" : s % 4 === 0 ? ["Mon", "Tue", "Wed", "Thu", "Fri"][s / 4] : String(s % 4 + 1) }));
    }
    layout.bucketHead = el("div.panel-head");
    layout.buckets.append(layout.bucketHead, el("div.panel-body", {}, bars, axis));
  }

  function updateBuckets(frame) {
    const last = trace.steps[trace.steps.length - 1];
    const counts = frame ? frame.buckets : last.buckets;
    const max = Math.max(1, ...trace.steps.flatMap(s => s.buckets));

    clear(layout.bucketHead).append(el("h2", { text: "Slot buckets" }),
      el("span.faint", { text: frame
        ? `after expanding the ${frame.kept} kept state${frame.kept === 1 ? "" : "s"} at ${slotName(frame.slot)}: each successor waits in the bucket of the slot it reaches`
        : "every finished schedule ends in the last bucket" }));

    layout.bucketBars.forEach(({ bucket, bar, count }, s) => {
      const value = counts[s];
      bucket.className = `bucket${frame && s === frame.slot ? " current" : ""}${frame && s < frame.slot ? " done" : ""}`;
      bar.style.height = `${(value / max) * 100}%`;
      count.textContent = value ? value : "";
    });
  }

  function renderBeamCandidates(frame) {
    clear(layout.candidates);

    if (frame.type === "finish") {
      layout.candidates.append(el("div.panel-head", {}, el("h2", { text: "Result" })),
        el("div.panel-body.stack", {}, el("p.explain", { style: { margin: 0 } },
          `Beam search reached the end of the week with ${trace.result.terminal_states} complete schedules and returns the cheapest: penalty `,
          el("b", { text: trace.result.penalty }), `. Unlike A*, it cannot tell whether a discarded state would have led somewhere cheaper, so it gives no optimality guarantee. A wider beam keeps more alternatives at the cost of more work.`)));
      return;
    }

    const table = el("table.data");
    table.append(el("thead", {}, el("tr", {}, el("th.num", { text: "#" }), el("th", { text: "Last decision" }),
      el("th.num", { text: "f" }), el("th.num", { text: "Done" }), el("th.num", { text: "g" }), el("th", { text: "Status" }))));
    const tbody = el("tbody");

    frame.ranked.forEach(entry => {
      const n = node(entry.node);
      const isCut = entry.rank === frame.kept && frame.dropped_by_width > 0;
      const row = el(`tr.clickable${isCut ? ".cut" : ""}${entry.kept ? "" : ".discarded"}${inspected === n.id ? ".selected" : ""}`, {
        tabindex: "0", onClick: () => { inspected = n.id; renderBeam(); } },
        el("td.num", { text: entry.rank + 1 }),
        el("td", { text: decision(n) }),
        el("td.num", {}, el("b", { text: n.f })),
        el("td.num", { text: n.completed.length }),
        el("td.num", { text: n.g }),
        el("td", {}, entry.kept ? el("span.outcome.o-kept", {}, el("i.dot"), "Kept") : el("span.outcome.o-dropped", {}, el("i.dot"), "Dropped")));
      if (isCut) tbody.append(el("tr", {}, el("td", { colspan: 6, style: { padding: "3px 10px" } },
        el("span.cut-label", { text: `Beam width ${frame.beam_width}: everything below is discarded` }))));
      tbody.append(row);
    });
    table.append(tbody);

    const shown = frame.ranked.length;
    const ranked = frame.candidates - frame.duplicates_removed;

    const dupTable = frame.duplicates.length ? el("table.data", {},
      el("thead", {}, el("tr", {}, el("th", { text: "Duplicate removed" }), el("th.num", { text: "g" }), el("th", { text: "Kept instead" }))),
      el("tbody", {}, ...frame.duplicates.map(d => {
        const removed = node(d.node);
        const kept = node(d.kept_instead);
        return el("tr.clickable.discarded", { onClick: () => { inspected = removed.id; renderBeam(); } },
          el("td", { text: decision(removed) }), el("td.num", { text: removed.g }),
          el("td", { text: `${decision(kept)} (g ${kept.g})` }));
      }))) : null;

    layout.candidates.append(
      el("div.panel-head", {}, el("h2", { text: `Candidates at ${slotName(frame.slot)}` }),
        el("span.faint", { text: "ranked by f, then tasks done, then g" })),
      el("div.state-list.table-wrap", {}, table),
      shown < ranked ? el("div.panel-foot", { text: `Showing the top ${shown} of ${ranked} ranked states; the other ${ranked - shown} were ${ranked - shown > frame.dropped_by_width ? "kept or dropped" : "dropped"} as well.` }) : "",
      dupTable ? el("div", { style: { borderTop: "1px solid var(--border)" } },
        el("div.panel-head", {}, el("h3", { text: "Merged duplicates" }), el("span.count", { text: frame.duplicates_removed }),
          el("span.faint", { text: "same tasks done and same adjacent category; the cheaper one survives" })),
        el("div.state-list.table-wrap", { style: { maxHeight: "200px" } }, dupTable)) : "");
  }

  function renderBeamInspector(frame) {
    clear(layout.inspector);
    let n;
    if (inspected !== null) n = node(inspected);
    else if (frame.type === "finish") n = node(trace.result.node);
    else n = frame.ranked.length ? node(frame.ranked[0].node) : null;

    layout.inspector.append(el("div.panel-head", {},
      el("h2", { text: inspected !== null ? `State #${n.id}` : frame.type === "finish" ? "Returned schedule" : "Best-ranked candidate" }),
      el("div.spacer"), el("span.faint", { text: "click any row to inspect it" })));

    if (!n) return;

    layout.inspector.append(el("div.panel-body.stack", {},
      el("div.formula", {},
        el("span", {}, el("span.lbl", { text: "g" }), el("b", { text: n.g })), el("span.op", { text: "+" }),
        el("span", {}, el("span.lbl", { text: "h" }), el("b", { text: n.h })), el("span.op", { text: "=" }),
        el("span", {}, el("span.lbl", { text: "f" }), el("b", { text: n.f }))),
      pathTo(n), layout.calendar.root));
    miniCalendar(layout.calendar, n, { current: frame.type !== "finish" });
  }

  // -------------------------------------------------------------------------

  subscribe((_, patch) => {
    if (("scenarioVersion" in patch || "beamWidth" in patch || "timeLimit" in patch) && visible) load();
  });

  return {
    element,
    show() {
      visible = true;
      if (state.preset && state.preset.view === "explorer" && state.preset.algorithm) algorithm = state.preset.algorithm;
      renderToolbar();
      load();
    },
    hide() {
      visible = false;
      stop();
    },
    onKey(event) {
      if (!trace) return;
      if (event.key === " ") { togglePlay(); event.preventDefault(); }
      if (event.key === "ArrowRight") { stop(); show(index + 1); event.preventDefault(); }
      if (event.key === "ArrowLeft") { stop(); show(index - 1); event.preventDefault(); }
    }
  };
}
