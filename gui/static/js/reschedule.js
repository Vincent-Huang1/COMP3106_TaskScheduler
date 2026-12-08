// Adaptive rescheduling: pick an original schedule, a replanning day
// boundary and two future slots to lose, then run reschedule.py's
// reschedule() and animate the real before-and-after schedules.

import { el, clear, icon, segmented, note, toast, tweenNumber, fmtNumber, fmtMs, signed,
  slotName, algorithmLabel, CATEGORY_LABEL, flyGhost, reducedMotion } from "./ui.js";
import { state, subscribe, api, scenarioBody, runCompare, runByKey, scenarioKey } from "./store.js";
import { Calendar } from "./calendar.js";

const BOUNDARIES = [
  { value: 4, label: "Tue" }, { value: 8, label: "Wed" },
  { value: 12, label: "Thu" }, { value: 16, label: "Fri" }
];

export function createRescheduler() {
  const element = el("section.stack", { "aria-label": "Adaptive rescheduling" });
  const intro = el("div");
  const controls = el("div.panel");
  const metricsHost = el("div");
  const stageHead = el("div.panel-head");
  const stageBody = el("div.panel-body");
  const stageFoot = el("div.panel-foot");
  const side = el("div.stack");
  const changesPanel = el("div.panel");
  const trayPanel = el("div.panel");
  const tray = el("div.unfinished-tray");

  element.append(intro, controls, metricsHost,
    el("div.split", {}, el("div.panel", {}, stageHead, stageBody, stageFoot), side));
  side.append(changesPanel, trayPanel);

  const calendar = new Calendar({ onCellClick: pick, label: "Schedule being replanned" });
  const before = new Calendar({ compact: true, label: "Before" });
  const after = new Calendar({ compact: true, label: "After" });

  let origin = "astar";        // algorithm that made the original schedule
  let replanWith = "astar";    // algorithm that replans
  let replanSlot = 8;
  let picked = [];             // chosen interruption slots, in pick order
  let interruptionSeed = null;
  let result = null;
  let sideBySide = false;
  let running = false;
  let visible = false;
  let scenarioTag = null;
  let animationToken = 0;

  // -------------------------------------------------------------------------

  function originRun() {
    const key = origin === "beam" ? `beam_${state.beamWidth}` : origin;
    return runByKey(key);
  }

  function originalSchedule() {
    const run = originRun();
    return run ? run.schedule : null;
  }

  function resetResult() {
    result = null;
    animationToken++;
  }

  // Clicking a slot picks it for the interruption, with the same rules
  // reschedule.apply_interruption enforces
  function pick(slot) {
    if (running) return;
    if (slot < replanSlot) {
      toast("That slot has already happened. Only future slots can be interrupted.", "error");
      return;
    }
    if (!state.availability[slot]) {
      toast(`${slotName(slot)} is already unavailable.`, "error");
      return;
    }

    resetResult();
    if (picked.includes(slot)) picked = picked.filter(s => s !== slot);
    else picked = [...picked, slot].slice(-state.meta.interrupted_slots);
    render();
  }

  async function drawRandom() {
    try {
      const seed = Math.round(Number(seedInput.value));
      if (Number.isNaN(seed) || seed < 0) throw new Error("The interruption seed must be a whole number of 0 or more");
      interruptionSeed = seed;
      const data = await api("interruption", scenarioBody({ current_slot: replanSlot, interruption_seed: seed }));
      resetResult();
      picked = data.blocked_slots;
      render();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function replan() {
    const original = originalSchedule();
    if (!original || picked.length !== state.meta.interrupted_slots) return;

    running = true;
    renderControls();

    try {
      result = await api("replan", scenarioBody({
        algorithm: replanWith, original_schedule: original, current_slot: replanSlot,
        blocked_slots: picked
      }));
    } catch (error) {
      toast(error.message, "error");
      result = null;
    } finally {
      running = false;
    }

    render({ animate: true });
  }

  // -------------------------------------------------------------------------
  // Rendering
  // -------------------------------------------------------------------------

  let seedInput = null;

  function renderControls() {
    clear(controls);
    if (!seedInput) {
      seedInput = el("input.input.num-input.small", { type: "number", min: 0, "aria-label": "Interruption seed",
        onKeydown: event => { if (event.key === "Enter") drawRandom(); } });
    }
    if (interruptionSeed === null) interruptionSeed = state.seed + 500;
    seedInput.value = interruptionSeed;

    const needed = state.meta.interrupted_slots;
    const ready = originalSchedule() && picked.length === needed && !running;

    controls.append(el("div.panel-head", { style: { gap: "18px" } },
      el("div.field", {}, el("span.field-label", { text: "Original plan" }),
        segmented(["greedy", "astar", "beam"].map(value => ({ value, label: algorithmLabel(value === "beam" ? `beam_${state.beamWidth}` : value) })),
          origin, value => { origin = value; resetResult(); render(); }, { label: "Original plan from" })),
      el("div.field", {}, el("span.field-label", { text: "Replan with" }),
        segmented(["greedy", "astar", "beam"].map(value => ({ value, label: algorithmLabel(value === "beam" ? `beam_${state.beamWidth}` : value) })),
          replanWith, value => { replanWith = value; resetResult(); render(); }, { label: "Replanning algorithm" })),
      el("div.field", {}, el("span.field-label", { text: "Replan from" }),
        segmented(BOUNDARIES.map(b => ({ value: b.value, label: b.label, title: `Start of ${slotName(b.value, false).split(" ")[0]} (slot ${b.value})` })),
          replanSlot, value => {
            replanSlot = value;
            picked = picked.filter(s => s >= value);
            resetResult();
            render();
          }, { label: "Replanning day boundary" }))),
    el("div.panel-head", { style: { borderBottom: 0 } },
      el("div.field", {}, el("span.field-label", { text: "Interruption" }),
        el("span.muted", { text: picked.length ? `${picked.map(s => slotName(s)).join(" and ")}` : `click ${needed} future slots on the calendar, or` })),
      el("div.field", {}, el("span.field-label", { text: "seed" }), seedInput,
        el("button.btn.small", { type: "button", onClick: drawRandom }, icon("shuffle"), "Draw random")),
      picked.length ? el("button.btn.small.ghost", { type: "button", onClick: () => { picked = []; resetResult(); render(); } }, "Clear") : null,
      el("div.spacer"),
      result ? el("button.btn.small", { type: "button", onClick: () => playTransition() }, icon("restart"), "Replay") : null,
      result ? el("button.btn.small", { type: "button", onClick: () => showFinal() }, icon("skip"), "Skip to result") : null,
      el(`button.btn.primary${running ? ".busy" : ""}`, { type: "button", disabled: !ready, onClick: replan,
        title: ready ? "" : `Choose ${needed} interruption slots first` }, icon("bolt"), "Replan")));
  }

  function renderIntro() {
    clear(intro).append(note("info",
      el("strong", { text: "What replanning optimizes. " }),
      "Work before the replanning boundary is treated as done and locked. The rest of the week is planned again with the same four-penalty objective (lateness, unfinished tasks, preferences, switching). ",
      "Moving a task costs nothing, so the new plan may move tasks the interruption never touched: it is the cheapest plan under that objective, not the plan with the fewest changes."));
  }

  function affectedIds(schedule) {
    return new Set(picked.map(s => schedule[s]).filter(id => id !== null && id !== undefined));
  }

  function baseView(schedule) {
    return {
      tasks: state.tasks,
      schedule,
      availability: state.availability,
      lockedBefore: replanSlot,
      replanSlot,
      pickSlots: !result && !running,
      cellHint: slot => (!result && slot >= replanSlot && state.availability[slot] && schedule[slot] === null) ? "Interrupt" : null
    };
  }

  function render({ animate = false } = {}) {
    if (!visible) return;
    renderIntro();
    renderControls();

    const original = originalSchedule();
    const run = originRun();

    if (!original) {
      clear(stageBody).append(el("div.empty", {}, el("span.spinner"), " Computing the original schedules…"));
      return;
    }

    clear(stageHead).append(el("h2", { text: result ? "Replanned week" : "Original week" }),
      el("span.faint", { text: result ? `${algorithmLabel(replanWith === "beam" ? `beam_${state.beamWidth}` : replanWith)} replanned from ${slotName(replanSlot, false).split(" ")[0]}`
        : `${algorithmLabel(run.key)} schedule · penalty ${run.penalty}` }),
      el("div.spacer"),
      el("label.toggle", {}, el("input", { type: "checkbox", checked: sideBySide, disabled: !result,
        onChange: event => { sideBySide = event.target.checked; render(); } }), "Side by side"));

    clear(stageFoot).append(el("div.legend", {},
      el("span.legend-item", {}, el("i.lock"), "Elapsed, locked"),
      el("span.legend-item", {}, el("i.hatch.red"), "Interrupted"),
      el("span.legend-item", {}, el("i.hatch"), "Unavailable"),
      el("span.legend-item", {}, el("i.swatch", { style: { background: "var(--critical)" } }), "Task hit by the interruption")));

    renderSide(original);
    renderMetrics();

    if (result && sideBySide) {
      renderSideBySide();
      return;
    }

    if (calendar.root.parentNode !== stageBody) clear(stageBody).append(calendar.root);

    const tag = `${state.size}:${state.seed}`;
    if (tag !== scenarioTag) { calendar.reset(); scenarioTag = tag; }

    if (!result) {
      calendar.render({ ...baseView(original), details: run.tasks, pending: new Set(picked),
        affected: affectedIds(original), animation: "flip" });
      return;
    }

    if (animate) playTransition();
    else showFinal();
  }

  function renderSideBySide() {
    clear(stageBody);
    const grid = el("div", { style: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px" } },
      el("div", {}, el("div.row", { style: { marginBottom: "6px" } }, el("b", { text: "Before" }),
        el("span.muted.num", { text: `penalty ${result.original_penalty}` })), before.root),
      el("div", {}, el("div.row", { style: { marginBottom: "6px" } }, el("b", { text: "After" }),
        el("span.muted.num", { text: `penalty ${result.revised_penalty}` })), after.root));
    before.root.style.setProperty("--row-h", "54px");
    after.root.style.setProperty("--row-h", "54px");
    stageBody.append(grid);

    before.render({ ...baseView(result.original.schedule), pickSlots: false, cellHint: null,
      details: result.original.tasks, interrupted: new Set(result.blocked_slots),
      availability: state.availability, affected: new Set(result.affected), animation: "none" });
    after.render({ ...baseView(result.revised.schedule), pickSlots: false, cellHint: null,
      details: result.revised.tasks, interrupted: new Set(result.blocked_slots),
      availability: result.availability, moved: new Set(result.moved), added: new Set(result.added),
      animation: "none" });
  }

  function finalView() {
    return { ...baseView(result.revised.schedule), pickSlots: false, cellHint: null,
      details: result.revised.tasks, interrupted: new Set(result.blocked_slots),
      availability: result.availability, moved: new Set(result.moved), added: new Set(result.added) };
  }

  function showFinal() {
    animationToken++;
    if (sideBySide) { renderSideBySide(); return; }
    if (calendar.root.parentNode !== stageBody) clear(stageBody).append(calendar.root);
    renderTray(result.revised, new Set(result.dropped));
    calendar.render({ ...finalView(), animation: "none" });
  }

  // The real before-and-after: the interruption appears, hit tasks are
  // marked, then tasks move to their new slots, dropped tasks go to the
  // unfinished tray and added tasks come out of it. Unchanged tasks stay still.
  async function playTransition() {
    if (!result) return;
    if (sideBySide) { renderSideBySide(); return; }
    const token = ++animationToken;
    if (calendar.root.parentNode !== stageBody) clear(stageBody).append(calendar.root);

    // 1. The original schedule with the interrupted slots and hit tasks
    renderTray(result.original, new Set());
    calendar.render({ ...baseView(result.original.schedule), pickSlots: false, cellHint: null,
      details: result.original.tasks, interrupted: new Set(result.blocked_slots),
      affected: new Set(result.affected), animation: "none" });

    if (reducedMotion()) { showFinal(); return; }
    await wait(900);
    if (token !== animationToken) return;

    // 2. Where dropped tasks start and where added tasks come from
    const droppedFrom = new Map(result.dropped.map(id => [id, { rect: calendar.blockRect(id), node: calendar.blockElement(id) }]));
    const addedFrom = new Map(result.added.map(id => {
      const chip = tray.querySelector(`[data-unfinished-id="${id}"]`);
      return [id, chip ? chip.getBoundingClientRect() : null];
    }).filter(([, rect]) => rect));

    renderTray(result.revised, new Set(result.dropped), { hide: result.dropped });

    await calendar.render({ ...finalView(), animation: "flip", enterFrom: addedFrom, exit: "none",
      moveDuration: 750 });

    const flights = [];
    for (const [id, { rect, node }] of droppedFrom) {
      const chip = tray.querySelector(`[data-unfinished-id="${id}"]`);
      if (!rect || !node || !chip) continue;
      flights.push(flyGhost(node, rect, chip.getBoundingClientRect(), { duration: 700 }).then(() => {
        chip.style.visibility = "";
      }));
    }
    await Promise.all(flights);
    tray.querySelectorAll("[data-unfinished-id]").forEach(chip => { chip.style.visibility = ""; });
  }

  function renderTray(summary, dropped, { hide = [] } = {}) {
    clear(trayPanel);
    const unfinished = summary.tasks.filter(t => !t.scheduled);
    trayPanel.append(el("div.panel-head", {}, el("h2", { text: "Unfinished" }), el("span.count", { text: unfinished.length }),
      el("div.spacer"), el("span.faint", { text: result && summary === result.revised ? "after replanning" : "in the original plan" })));
    clear(tray);

    if (!unfinished.length) tray.append(el("span.faint", { text: "Every task is scheduled." }));

    for (const detail of unfinished) {
      const task = state.tasks.find(t => t.id === detail.id);
      const chip = el(`span.chip-task.cat-${task.category}${dropped.has(task.id) ? ".dropped" : ""}`,
        { dataset: { unfinishedId: task.id }, title: `${CATEGORY_LABEL[task.category]} · priority ${task.priority} · ${detail.unfinished} penalty points` },
        el("i.swatch"), el("b", { text: `T${task.id}` }),
        dropped.has(task.id) ? el("span", { text: "dropped" }) : null,
        el("span.chip-pen", { text: `${detail.unfinished}` }));
      if (hide.includes(task.id)) chip.style.visibility = "hidden";
      tray.append(chip);
    }
    trayPanel.append(tray);
  }

  function renderSide(original) {
    clear(changesPanel);

    if (!result) {
      const affected = [...affectedIds(original)];
      changesPanel.append(el("div.panel-head", {}, el("h2", { text: "Interruption" })),
        el("div.panel-body.stack", {},
          picked.length
            ? el("div.stack", { style: { gap: "8px" } },
                ...picked.map(slot => {
                  const id = original[slot];
                  const task = id !== null ? state.tasks.find(t => t.id === id) : null;
                  return el("div.row", {}, el("span.tag.bad", { text: slotName(slot) }),
                    task ? el("span", {}, `hits `, el("b", { text: `T${task.id}` }), ` (${CATEGORY_LABEL[task.category]})`)
                      : el("span.faint", { text: "was empty in the original plan" }));
                }))
            : el("p.explain", { style: { margin: 0 }, text: `Choose ${state.meta.interrupted_slots} future slots that become unavailable. Elapsed days (before ${slotName(replanSlot, false).split(" ")[0]}) are locked.` }),
          picked.length === state.meta.interrupted_slots
            ? el("p.explain", { style: { margin: 0 } }, affected.length
                ? `${affected.length} scheduled task${affected.length > 1 ? "s are" : " is"} hit. Press Replan to run reschedule() with ${algorithmLabel(replanWith === "beam" ? `beam_${state.beamWidth}` : replanWith)}.`
                : "The interruption only hits empty slots. Replanning may still change the plan, or keep it as it is.")
            : null));
      renderTray(originRun(), new Set());
      return;
    }

    const list = (label, ids, cls) => el("div.row", { style: { alignItems: "baseline" } },
      el("span.field-label", { style: { width: "64px" }, text: label }),
      ids.length ? el("div.row", { style: { gap: "6px" } }, ...ids.map(id => {
        const task = state.tasks.find(t => t.id === id);
        return el(`span.chip-task.cat-${task.category}`, { style: { borderStyle: "solid" } }, el("i.swatch"), el("b", { text: `T${id}` }));
      })) : el("span.faint", { text: "none" }));

    changesPanel.append(el("div.panel-head", {}, el("h2", { text: "Changes" }),
      el("span.faint", { text: "measured after the fact, not optimized" })),
      el("div.panel-body.stack", { style: { gap: "10px" } },
        list("Hit", result.affected), list("Moved", result.moved), list("Dropped", result.dropped), list("Added", result.added)));
  }

  function renderMetrics() {
    clear(metricsHost);
    if (!result) return;

    const change = result.penalty_change;
    let status = "–";
    if (result.timed_out === true) status = el("span.tag.warn", {}, icon("clock"), "Timed out");
    else if (result.timed_out === false) status = el("span.tag.good", {}, icon("check"), "Proven optimal");
    else status = el("span.tag", { text: "No guarantee" });

    const metric = (label, value, sub, cls = "") => el("div.metric", {}, el("div.metric-label", { text: label }),
      el(`div.metric-value${cls}`, {}, value), el("div.metric-sub", { text: sub || "" }));

    const reference = state.preset && state.preset.view === "reschedule" && state.preset.reference
      && state.preset.seed === state.seed && origin === "astar" && replanWith === "astar" && replanSlot === state.preset.replan_slot
      ? state.preset.reference : null;

    metricsHost.append(el("div.metrics", {},
      metric("Original penalty", fmtNumber(result.original_penalty), `${algorithmLabel(originRun().key)} plan`),
      metric("Revised penalty", fmtNumber(result.revised_penalty), reference
        ? (reference.original === result.original_penalty && reference.revised === result.revised_penalty ? "matches the reference" : `preset reference was ${reference.original} → ${reference.revised}`)
        : "same objective, whole week"),
      metric("Change", signed(change), change > 0 ? "penalty went up" : change < 0 ? "penalty went down" : "no change",
        change > 0 ? ".delta-up" : change < 0 ? ".delta-down" : ""),
      metric("Replanning time", fmtMs(result.runtime_ms), "uninstrumented"),
      metric("Moved · dropped · added", `${result.moved.length} · ${result.dropped.length} · ${result.added.length}`, "tasks"),
      metric("States expanded", result.states_expanded === null ? "–" : fmtNumber(result.states_expanded), result.states_expanded === null ? "greedy" : ""),
      metric("Optimality", status, result.timed_out === false ? "for the remaining week" : "")));
  }

  // -------------------------------------------------------------------------

  async function prepare() {
    resetResult();
    picked = [];
    interruptionSeed = state.seed + 500;
    const preset = state.preset && state.preset.view === "reschedule" ? state.preset : null;

    if (preset) {
      origin = preset.algorithm;
      replanWith = preset.algorithm;
      replanSlot = preset.replan_slot;
      interruptionSeed = preset.interruption_seed;
    }

    render();

    try {
      await runCompare();
    } catch (error) {
      toast(error.message, "error");
      return;
    }

    if (preset) {
      if (seedInput) seedInput.value = interruptionSeed;
      await drawRandom();
    }
    render();
  }

  let preparedFor = null;

  subscribe((_, patch) => {
    if (("scenarioVersion" in patch || "beamWidth" in patch || "timeLimit" in patch) && visible) {
      preparedFor = `${state.scenarioVersion}`;
      prepare();
    }
  });

  return {
    element,
    hide() { visible = false; animationToken++; },
    show() {
      visible = true;
      const key = `${state.scenarioVersion}`;
      if (preparedFor !== key || !state.compare || state.compareKey !== scenarioKey()) {
        preparedFor = key;
        prepare();
      } else {
        render();
      }
    }
  };
}

function wait(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}
