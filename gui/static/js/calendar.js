// The weekly calendar: five day columns, four study slots each.
//
// Task blocks are keyed by task id and positioned absolutely over the slot
// grid, so a re-render can animate each block from where it was to where it
// is now (FLIP). A task in the same place does not move at all.

import { el, clear, icon, animate, reducedMotion, DAY_SHORT, CATEGORY_LABEL, PREF_LABEL,
  slotName, deadlineName } from "./ui.js";

const SLOTS = 4;
const DAYS = 5;
const DAY_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];

let popover = null;

function taskSpan(schedule) {
  const spans = new Map();
  schedule.forEach((id, slot) => {
    if (id === null || id === undefined) return;
    const span = spans.get(id);
    if (span) span.end = slot + 1;
    else spans.set(id, { start: slot, end: slot + 1 });
  });
  return spans;
}

export class Calendar {
  constructor({ compact = false, label = "Weekly schedule", onCellClick = null } = {}) {
    this.compact = compact;
    this.onCellClick = onCellClick;
    this.blocks = new Map();       // task id -> block element
    this.cells = [];
    this.view = null;

    this.root = el(`div.cal${compact ? ".compact" : ""}`, { role: "grid", "aria-label": label });
    this.corner = el("div.cal-corner");
    this.dayRow = el("div.cal-days");
    this.times = el("div.cal-times");
    this.board = el("div.cal-board");
    this.blockLayer = el("div.blocks");
    this.overlay = el("div.blocks");

    for (let day = 0; day < DAYS; day++) {
      this.dayRow.append(el("div.cal-day", {}, DAY_SHORT[day]));
    }

    const timeLabels = [["Early", "1"], ["Early", "2"], ["Late", "3"], ["Late", "4"]];
    timeLabels.forEach(([period, n], row) => {
      this.times.append(el(`div.cal-time${row === 2 ? ".period-start" : ""}`, {},
        el("b", { text: `Slot ${n}` }), compact ? n : period));
    });

    for (let slot = 0; slot < DAYS * SLOTS; slot++) {
      const cell = el(`div.cell.row-${slot % SLOTS}`, { role: "gridcell", dataset: { slot } });
      cell.addEventListener("click", () => this.cellClicked(slot));
      this.cells.push(cell);
      this.board.append(cell);
    }

    this.board.append(this.blockLayer, this.overlay);
    this.root.append(this.corner, this.dayRow, this.times, this.board);
  }

  cellClicked(slot) {
    if (!this.onCellClick || !this.view) return;
    const id = this.view.schedule ? this.view.schedule[slot] : null;
    if (id !== null && id !== undefined && !this.view.pickSlots) return;
    this.onCellClick(slot);
  }

  // Forgets every block, e.g. when a different workload is loaded: task 3 of
  // one workload is not task 3 of another, so nothing should move between them
  reset() {
    for (const block of this.blocks.values()) block.remove();
    this.blocks.clear();
  }

  // Screen rectangle of a task's block, if it is on the calendar
  blockRect(id) {
    const block = this.blocks.get(id);
    return block ? block.getBoundingClientRect() : null;
  }

  blockElement(id) {
    return this.blocks.get(id) || null;
  }

  // view: { tasks, schedule, availability, details, lockedBefore, interrupted,
  //   pending, affected, moved, added, currentSlot, undecidedFrom, replanSlot,
  //   cellHint(slot) -> text|null, animation: "enter" | "flip" | "none",
  //   enterFrom: Map(id -> rect), exit: "fade" | "none" }
  render(view) {
    this.view = view;
    const byId = new Map(view.tasks.map(task => [task.id, task]));
    const details = new Map((view.details || []).map(detail => [detail.id, detail]));
    const spans = taskSpan(view.schedule || []);
    const lockedBefore = view.lockedBefore ?? 0;
    const interrupted = view.interrupted || new Set();
    const pending = view.pending || new Set();

    // Day headers: whole elapsed days carry a lock
    [...this.dayRow.children].forEach((node, day) => {
      const locked = (day + 1) * SLOTS <= lockedBefore;
      node.className = `cal-day${locked ? " locked" : ""}`;
      clear(node).append(this.compact ? DAY_SHORT[day] : DAY_LONG[day]);
      if (locked) node.append(el("span", { text: "elapsed" }), icon("lock"));
      else if (view.replanSlot && day * SLOTS === view.replanSlot) node.append(el("span.replan-tag", { text: "now", title: "Replanning starts here" }));
    });

    // Cells
    this.cells.forEach((cell, slot) => {
      const classes = ["cell", `row-${slot % SLOTS}`];
      const available = view.availability ? view.availability[slot] : true;
      const hint = view.cellHint ? view.cellHint(slot) : null;

      if (interrupted.has(slot)) classes.push("interrupted");
      else if (!available) classes.push("unavailable");
      if (pending.has(slot)) classes.push("pending-block");
      if (slot < lockedBefore) classes.push("locked");
      if (view.undecidedFrom !== undefined && view.undecidedFrom !== null && slot >= view.undecidedFrom) classes.push("undecided");
      if (view.currentSlot === slot) classes.push("current");
      if (hint) classes.push("clickable");

      cell.className = classes.join(" ");
      if (hint) cell.dataset.hint = hint; else delete cell.dataset.hint;
      cell.setAttribute("aria-label", `${slotName(slot, false)}${available ? "" : ", unavailable"}`);
    });

    // Replanning boundary
    clear(this.overlay);
    if (view.replanSlot !== undefined && view.replanSlot !== null && view.replanSlot > 0 && view.replanSlot < 20) {
      const day = view.replanSlot / SLOTS;
      this.overlay.append(el("div.replan-line", { style: { left: `${day * 20}%` } }));
    }

    // Blocks, FLIP: first record where every block is
    const animation = view.animation || "none";
    const first = new Map();
    if (animation !== "none") {
      for (const [id, block] of this.blocks) first.set(id, block.getBoundingClientRect());
    }

    const seen = new Set();
    const entering = [];

    for (const [id, span] of spans) {
      const task = byId.get(id);
      if (!task) continue;
      seen.add(id);

      let block = this.blocks.get(id);
      const isNew = !block;

      if (isNew) {
        block = el("div.block", { tabindex: "0", role: "button" });
        block.addEventListener("mouseenter", () => this.showPopover(id, block));
        block.addEventListener("mouseleave", () => this.hidePopover());
        block.addEventListener("focus", () => this.showPopover(id, block));
        block.addEventListener("blur", () => this.hidePopover());
        // In slot-picking mode a click on a block picks the slot under the pointer
        block.addEventListener("click", event => {
          if (!this.view || !this.view.pickSlots || !this.onCellClick) return;
          const span = taskSpan(this.view.schedule).get(Number(block.dataset.id));
          if (!span) return;
          const rect = block.getBoundingClientRect();
          const offset = Math.floor((event.clientY - rect.top) / (rect.height / (span.end - span.start)));
          this.onCellClick(span.start + Math.max(0, Math.min(span.end - span.start - 1, offset)));
        });
        this.blocks.set(id, block);
        this.blockLayer.append(block);
        entering.push(id);
      }

      this.fillBlock(block, task, span, details.get(id), view, lockedBefore);
    }

    // Blocks no longer on the schedule
    const exiting = [];
    for (const [id, block] of this.blocks) {
      if (seen.has(id)) continue;
      this.blocks.delete(id);
      exiting.push(block);
    }

    const animations = [];

    for (const block of exiting) {
      if (animation === "none" || view.exit === "none" || reducedMotion()) {
        block.remove();
        continue;
      }
      block.style.pointerEvents = "none";
      const run = animate(block, [{ opacity: 1 }, { opacity: 0, transform: "scale(0.96)" }], { duration: 260 });
      animations.push(run ? run.finished.then(() => block.remove(), () => block.remove()) : (block.remove(), null));
    }

    if (animation !== "none" && !reducedMotion()) {
      const enterFrom = view.enterFrom || new Map();
      let order = 0;

      // Enter in slot order so the week fills from Monday morning on
      const enteringSorted = entering.slice().sort((a, b) => spans.get(a).start - spans.get(b).start);

      for (const id of enteringSorted) {
        const block = this.blocks.get(id);
        const from = enterFrom.get(id);

        if (from) {
          animations.push(this.flipFrom(block, from, { duration: 700, delay: view.enterDelay || 0 }));
        } else {
          const delay = animation === "enter" ? 40 * order++ : (view.enterDelay || 0);
          const run = animate(block, [
            { opacity: 0, transform: "translateY(6px) scale(0.97)" },
            { opacity: 1, transform: "none" }
          ], { duration: 360, delay });
          if (run) animations.push(run.finished.catch(() => {}));
        }
      }

      for (const [id, rect] of first) {
        const block = this.blocks.get(id);
        if (!block || entering.includes(id)) continue;
        animations.push(this.flipFrom(block, rect, { duration: view.moveDuration || 650, delay: view.moveDelay || 0 }));
      }
    }

    return Promise.all(animations.filter(Boolean));
  }

  // Animates a block from an old screen rectangle to where it is now
  flipFrom(block, rect, { duration, delay = 0 }) {
    const last = block.getBoundingClientRect();
    const dx = rect.left - last.left;
    const dy = rect.top - last.top;
    const sx = rect.width / Math.max(1, last.width);
    const sy = rect.height / Math.max(1, last.height);

    if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(sx - 1) < 0.01 && Math.abs(sy - 1) < 0.01) {
      return Promise.resolve();
    }

    block.style.zIndex = 5;
    const run = animate(block, [
      { transformOrigin: "top left", transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})` },
      { transformOrigin: "top left", transform: "none" }
    ], { duration, delay });

    const done = () => { block.style.zIndex = ""; };
    return run ? run.finished.then(done, done) : Promise.resolve();
  }

  fillBlock(block, task, span, detail, view, lockedBefore) {
    const day = Math.floor(span.start / SLOTS);
    const row = span.start % SLOTS;
    const duration = span.end - span.start;
    const lateBy = detail ? detail.late_by : Math.max(0, span.end - task.deadline);
    const locked = span.end <= lockedBefore;

    const classes = ["block", `cat-${task.category}`, `d${duration}`];
    if (view.affected && view.affected.has(task.id)) classes.push("affected");
    if (view.chosen === task.id) classes.push("chosen");
    if (locked) classes.push("locked");
    if (view.dimExcept && !view.dimExcept.has(task.id)) classes.push("dim");
    block.className = classes.join(" ");

    Object.assign(block.style, {
      left: `${day * 20}%`, width: "20%",
      top: `${(row / SLOTS) * 100}%`, height: `${(duration / SLOTS) * 100}%`
    });

    const flags = [];
    if (view.moved && view.moved.has(task.id)) flags.push(el("span.flag.moved", {}, icon("move"), "Moved"));
    if (view.added && view.added.has(task.id)) flags.push(el("span.flag.added", {}, icon("plus"), "Added"));
    if (view.affected && view.affected.has(task.id)) flags.push(el("span.flag.hit", {}, icon("alert"), "Hit"));
    if (view.chosen === task.id) flags.push(el("span.flag.placed", {}, icon("check"), "Placed"));
    if (lateBy > 0) flags.push(el("span.flag.late", {}, icon("clock"), `${lateBy} late`));

    const inner = el("div.block-inner", {},
      el("div.block-title", {}, el("span.block-id", { text: `T${task.id}` }),
        el("span.block-cat", { text: CATEGORY_LABEL[task.category] || task.category })),
      el("div.block-meta", { text: `P${task.priority} · due ${deadlineName(task.deadline).replace("end of ", "")}` }),
      flags.length ? el("div.block-flags", {}, flags) : null);

    clear(block).append(inner);
    block.dataset.id = task.id;
    block.setAttribute("aria-label",
      `Task ${task.id}, ${CATEGORY_LABEL[task.category]}, ${slotName(span.start, false)}` +
      `${duration > 1 ? ` to ${slotName(span.end - 1, false)}` : ""}${lateBy ? `, ${lateBy} slots late` : ""}`);
  }

  showPopover(id, block) {
    const view = this.view;
    if (!view) return;
    const task = view.tasks.find(t => t.id === id);
    const detail = (view.details || []).find(d => d.id === id);
    if (!task) return;

    if (!popover) {
      popover = el("div.popover", { role: "tooltip" });
      document.body.append(popover);
    }

    const spans = taskSpan(view.schedule);
    const span = spans.get(id);
    const rows = [
      ["Duration", `${task.duration} slot${task.duration > 1 ? "s" : ""}`],
      ["Deadline", deadlineName(task.deadline)],
      ["Priority", `${task.priority} of 5`],
      ["Prefers", `${PREF_LABEL[task.preference] || task.preference} slots`],
      ["Placed", span ? `${slotName(span.start)}${span.end - span.start > 1 ? `–${(span.end - 1) % 4 + 1}` : ""}` : "Not scheduled"]
    ];

    if (span) {
      const lateBy = Math.max(0, span.end - task.deadline);
      rows.push(["Finishes", lateBy ? `${lateBy} slot${lateBy > 1 ? "s" : ""} late` : "On time"]);
    }

    const dl = el("dl");
    for (const [k, v] of rows) dl.append(el("dt", { text: k }), el("dd", { text: v }));

    clear(popover).append(
      el("h4", {}, el("i.swatch", { style: { background: `var(--${task.category})` } }),
        `T${task.id} · ${CATEGORY_LABEL[task.category]}`),
      dl);

    if (detail) {
      const parts = el("dl");
      const add = (k, v) => parts.append(el("dt", { text: k }), el("dd", { text: v }));
      add("Lateness", detail.lateness);
      add("Preference", detail.preference);
      add("Switching", detail.switching);
      if (detail.unfinished) add("Unfinished", detail.unfinished);
      const total = el("dl.pop-total");
      total.append(el("dt", { text: "Penalty from this task" }), el("dd", { text: detail.total }));
      popover.append(el("div.pop-split"), parts, el("div.pop-split"), total);
    }

    const rect = block.getBoundingClientRect();
    popover.classList.add("show");
    const box = popover.getBoundingClientRect();
    let left = rect.right + 10;
    if (left + box.width > window.innerWidth - 10) left = rect.left - box.width - 10;
    let top = Math.min(rect.top, window.innerHeight - box.height - 10);
    popover.style.left = `${Math.max(10, left)}px`;
    popover.style.top = `${Math.max(10, top)}px`;

    this.showDeadline(task);
    block.classList.add("hl");
    if (this.onTaskHover) this.onTaskHover(id);
  }

  hidePopover() {
    if (popover) popover.classList.remove("show");
    this.overlay.querySelectorAll(".deadline-mark").forEach(node => node.remove());
    for (const block of this.blocks.values()) block.classList.remove("hl");
    if (this.onTaskHover) this.onTaskHover(null);
  }

  // A red rule at the end of the slot the task is due in
  showDeadline(task) {
    if (task.deadline <= 0 || task.deadline > DAYS * SLOTS) return;
    const slot = task.deadline - 1;
    const day = Math.floor(slot / SLOTS);
    const row = slot % SLOTS + 1;
    this.overlay.append(el("div.deadline-mark", {
      style: { left: `${day * 20}%`, width: "20%", top: `${(row / SLOTS) * 100}%` }
    }, el("span", { text: `T${task.id} deadline` })));
  }

  highlight(id) {
    for (const [taskId, block] of this.blocks) block.classList.toggle("hl", taskId === id);
  }
}
