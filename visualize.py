import argparse
import csv
import math
import os
import statistics

from cost import slot_period, task_slots, evaluate_schedule
from environment import NUM_DAYS, SLOTS_PER_DAY, create_availability

# matplotlib is only needed for the figures, and is imported when one is
# drawn, so format_schedule works on a machine without it.

RESULTS_DIR = "results"
FIGURES_DIR = os.path.join(RESULTS_DIR, "figures")

# Chart colors. Categorical slots are given out in this fixed order and an
# entity keeps its color in every chart. The palette passes the colorblind
# separation checks for these uses: up to 5 algorithms side by side, any two
# of the 3 task categories, and the 3 step ordinal ramp for workload size.
CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600",
               "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
SIZE_RAMP = ["#84b9f3", "#257de0", "#0f4a96"]   # light to dark = small to large

SURFACE = "#ffffff"
EMPTY_CELL = "#f9f9f9"
TEXT = "#191919"
TEXT_SECONDARY = "#666666"
GRIDLINE = "#e7e7e7"
BASELINE = "#c2c2c2"
CRITICAL = "#dc3c3d"
FILL_TEXT = "#ffffff"

ALGORITHM_ORDER = ["greedy", "astar", "beam_10", "beam_20", "beam_40"]
CATEGORY_ORDER = ["math", "coding", "reading"]

ABLATION_LABELS = {
    "full": "Full\nobjective",
    "no_preference": "No\npreference",
    "no_switching": "No\nswitching",
    "no_preference_no_switching": "Neither"
}


# -------------------------------------------------------------------------
# Text view, for the terminal and the live demo
# -------------------------------------------------------------------------

def task_label(task_id):
    return f"T{task_id}"


# One row per day. "##" marks an unavailable slot, "--" an empty one and a
# trailing "!" a task that finishes after its deadline.
def format_schedule(schedule, tasks, availability=None):
    if availability is None:
        availability = create_availability()

    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)
    late = {task_id for task_id, slots in occupied.items()
            if slots[-1] + 1 > by_id[task_id].deadline}

    width = 6
    lines = [" " * 7 + "".join(f"slot {i + 1}".ljust(width + 1)
                               for i in range(SLOTS_PER_DAY)),
             " " * 7 + "".join(slot_period(i).ljust(width + 1)
                               for i in range(SLOTS_PER_DAY))]

    for day in range(NUM_DAYS):
        cells = []

        for slot in range(day * SLOTS_PER_DAY, (day + 1) * SLOTS_PER_DAY):
            task_id = schedule[slot]

            if task_id is not None:
                cell = task_label(task_id) + ("!" if task_id in late else "")
            elif not availability[slot]:
                cell = "##"
            else:
                cell = "--"

            cells.append(cell.ljust(width + 1))

        lines.append(f"Day {day + 1}  " + "".join(cells))

    unfinished = [task_label(task.id) for task in tasks if task.id not in occupied]

    lines.append("")
    lines.append("penalty " + str(evaluate_schedule(schedule, tasks))
                 + ("   unfinished: " + ", ".join(unfinished) if unfinished else ""))

    if late:
        lines.append("! finishes after its deadline   ## unavailable   -- empty")

    return "\n".join(lines)


# -------------------------------------------------------------------------
# Shared figure setup
# -------------------------------------------------------------------------

def pyplot():
    import matplotlib

    matplotlib.use("Agg")

    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"],
        "font.size": 10,
        "text.color": TEXT,
        "axes.labelcolor": TEXT_SECONDARY,
        "axes.edgecolor": BASELINE,
        "axes.facecolor": SURFACE,
        "figure.facecolor": SURFACE,
        "xtick.color": TEXT_SECONDARY,
        "ytick.color": TEXT_SECONDARY,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": GRIDLINE,
        "grid.linewidth": 1,
        "axes.axisbelow": True,
        "legend.frameon": False,
        "savefig.dpi": 200
    })

    return plt


def algorithm_label(name):
    if name == "greedy":
        return "Greedy"

    if name == "astar":
        return "A*"

    if name.startswith("beam_"):
        return f"Beam (w = {name.split('_')[1]})"

    return name


# Greedy, then A*, then every beam search from narrowest to widest
def ordered_algorithms(names):
    def key(name):
        if name in ("greedy", "astar"):
            return (0, ALGORITHM_ORDER.index(name), "")

        if name.startswith("beam_") and name[5:].isdigit():
            return (1, int(name[5:]), "")

        return (2, 0, name)

    return sorted(set(names), key=key)


# The five standard algorithms always keep their own color. Extra beam
# widths take the remaining slots in order, and gray once those run out.
def algorithm_colors(names):
    colors = {}
    spare = iter(CATEGORICAL[len(ALGORITHM_ORDER):])

    for name in ordered_algorithms(names):
        if name in ALGORITHM_ORDER:
            colors[name] = CATEGORICAL[ALGORITHM_ORDER.index(name)]
        else:
            colors[name] = next(spare, TEXT_SECONDARY)

    return colors


def title(fig, heading, subtitle):
    fig.text(0.01, 0.985, heading, ha="left", va="top", fontsize=12,
             fontweight="bold", color=TEXT)
    fig.text(0.01, 0.935, subtitle, ha="left", va="top", fontsize=9,
             color=TEXT_SECONDARY)


def legend_above(fig, handles, labels):
    fig.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.01, 0.89),
               ncol=len(labels), fontsize=9, handlelength=1, columnspacing=1.4)


def save(fig, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fig.savefig(path, bbox_inches="tight", facecolor=SURFACE)
    print("wrote", path)


# -------------------------------------------------------------------------
# Reading experiment results
# -------------------------------------------------------------------------

def parse_value(text):
    if text == "":
        return None

    if text in ("True", "False"):
        return text == "True"

    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass

    return text


def load_rows(path):
    with open(path, newline="") as file:
        return [{field: parse_value(value) for field, value in row.items()}
                for row in csv.DictReader(file)]


# Mean and 95% confidence half width of a field, ignoring blanks
def mean_and_ci(rows, field, scale=1):
    values = [scale * row[field] for row in rows if row[field] is not None]

    if not values:
        return None, None

    if len(values) == 1:
        return values[0], 0

    return statistics.mean(values), 1.96 * statistics.stdev(values) / math.sqrt(len(values))


def select(rows, **conditions):
    return [row for row in rows
            if all(row[field] == value for field, value in conditions.items())]


# -------------------------------------------------------------------------
# Comparison graphs
# -------------------------------------------------------------------------

# Columns grouped by workload size, one per algorithm, with 95% CI whiskers
def grouped_columns(ax, rows, field, sizes, algorithms, scale=1):
    group_width = 0.8
    slot = group_width / len(algorithms)
    colors = algorithm_colors(algorithms)

    for position, name in enumerate(algorithms):
        means, errors, xs = [], [], []

        for index, size in enumerate(sizes):
            mean, ci = mean_and_ci(select(rows, size=size, algorithm=name), field, scale)

            if mean is None:
                continue

            xs.append(index - group_width / 2 + slot * (position + 0.5))
            means.append(mean)
            errors.append(ci)

        ax.bar(xs, means, width=slot * 0.86, color=colors[name],
               label=algorithm_label(name), zorder=2)
        ax.errorbar(xs, means, yerr=errors, fmt="none", ecolor=TEXT_SECONDARY,
                    elinewidth=1, capsize=0, zorder=3)

    ax.set_xticks(range(len(sizes)))
    ax.set_xticklabels([f"{size} tasks" for size in sizes])
    ax.tick_params(axis="both", length=0)
    ax.set_ylim(bottom=0)


def scenario_count(rows):
    return len({(row["size"], row["seed"]) for row in rows}) // len({row["size"] for row in rows})


def plot_penalty_comparison(rows, path):
    plt = pyplot()
    sizes = sorted({row["size"] for row in rows})
    algorithms = ordered_algorithms(row["algorithm"] for row in rows)

    fig, ax = plt.subplots(figsize=(7.5, 4.4))
    fig.subplots_adjust(top=0.78)
    grouped_columns(ax, rows, "total_penalty", sizes, algorithms)
    ax.set_ylabel("Mean total penalty (lower is better)")

    title(fig, "Total penalty by workload size",
          f"Mean of {scenario_count(rows)} seeded scenarios per size; whiskers show the 95% CI")
    legend_above(fig, *ax.get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# Runtime spans several orders of magnitude, so it is drawn on a log scale,
# as points joined by lines rather than as bars on an arbitrary baseline
def plot_runtime_comparison(rows, path):
    plt = pyplot()
    from matplotlib.ticker import FuncFormatter

    sizes = sorted({row["size"] for row in rows})
    algorithms = ordered_algorithms(row["algorithm"] for row in rows)

    fig, ax = plt.subplots(figsize=(7.5, 4.4))
    fig.subplots_adjust(top=0.78)
    colors = algorithm_colors(algorithms)

    for name in algorithms:
        points = [(index, mean_and_ci(select(rows, size=size, algorithm=name),
                                      "runtime_s", 1000)[0])
                  for index, size in enumerate(sizes)]
        points = [(x, y) for x, y in points if y]

        ax.plot([x for x, _ in points], [y for _, y in points], color=colors[name],
                linewidth=2, marker="o", markersize=7, markeredgecolor=SURFACE,
                markeredgewidth=2, solid_capstyle="round", label=algorithm_label(name),
                zorder=2)

    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(
        lambda value, _: f"{value:g} ms" if value < 1000 else f"{value / 1000:g} s"))
    ax.set_xticks(range(len(sizes)))
    ax.set_xticklabels([f"{size} tasks" for size in sizes])
    ax.set_xlim(-0.3, len(sizes) - 0.7)
    ax.tick_params(axis="both", which="both", length=0)
    ax.set_ylabel("Mean runtime (log scale)")

    title(fig, "Runtime by workload size",
          f"Mean wall-clock time of {scenario_count(rows)} seeded scenarios per size")
    legend_above(fig, *ax.get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# Two measures with different units, so two panels rather than two y axes
def plot_completion(rows, path):
    plt = pyplot()
    sizes = sorted({row["size"] for row in rows})
    algorithms = ordered_algorithms(row["algorithm"] for row in rows)

    fig, (left, right) = plt.subplots(1, 2, figsize=(10, 4.4))
    fig.subplots_adjust(top=0.76, wspace=0.25)

    grouped_columns(left, rows, "on_time_pct", sizes, algorithms)
    left.set_ylim(0, 100)
    left.set_title("Tasks finished on time (%)", loc="left", fontsize=10, color=TEXT)

    grouped_columns(right, rows, "unfinished_tasks", sizes, algorithms)
    right.set_title("Unfinished tasks per scenario", loc="left", fontsize=10, color=TEXT)

    title(fig, "Task completion by workload size",
          f"Mean of {scenario_count(rows)} seeded scenarios per size; whiskers show the 95% CI. "
          "Unfinished tasks count as not on time.")
    legend_above(fig, *left.get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# Beam width against solution quality and against runtime, one line per
# workload size. Quality is the gap to the A* optimum, averaged over the
# scenarios A* solved inside its time limit, or the plain penalty when there
# is no A* reference at all.
def plot_beam_widths(rows, path):
    plt = pyplot()

    beam_rows = [row for row in rows if row["beam_width"] is not None]
    widths = sorted({row["beam_width"] for row in beam_rows})
    sizes = sorted({row["size"] for row in beam_rows})
    has_gaps = any(row["optimality_gap"] is not None for row in beam_rows)
    quality = "optimality_gap" if has_gaps else "total_penalty"

    fig, (left, right) = plt.subplots(1, 2, figsize=(10, 4.4))
    fig.subplots_adjust(top=0.76, wspace=0.25)

    for index, size in enumerate(sizes):
        color = SIZE_RAMP[index] if len(sizes) <= len(SIZE_RAMP) else CATEGORICAL[index]

        for ax, field, scale in ((left, quality, 1), (right, "runtime_s", 1000)):
            ys = [mean_and_ci(select(beam_rows, size=size, beam_width=width), field, scale)[0]
                  for width in widths]

            ax.plot(widths, ys, color=color, linewidth=2, marker="o", markersize=7,
                    markeredgecolor=SURFACE, markeredgewidth=2, label=f"{size} tasks",
                    zorder=2)

    for ax in (left, right):
        ax.set_xscale("log", base=2)
        ax.set_xticks(widths)
        ax.set_xticklabels([str(width) for width in widths])
        ax.minorticks_off()
        ax.set_xlabel("Beam width")
        ax.tick_params(axis="both", length=0)
        ax.set_ylim(bottom=0)

    left.set_title("Mean gap to the A* optimum" if has_gaps else "Mean total penalty",
                   loc="left", fontsize=10, color=TEXT)
    right.set_title("Mean runtime (ms)", loc="left", fontsize=10, color=TEXT)

    note = "; gaps leave out scenarios where A* timed out" if has_gaps else ""

    title(fig, "Beam width: solution quality against runtime",
          f"Mean of {scenario_count(beam_rows)} seeded scenarios per size; "
          f"lower is better in both panels{note}")
    legend_above(fig, *left.get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# What each penalty changes: plans made with it switched off, scored with
# the full objective. One figure per algorithm.
def plot_ablation(rows, algorithm, path):
    plt = pyplot()

    rows = select(rows, algorithm=algorithm)
    configs = [config for config in ABLATION_LABELS if select(rows, config=config)]
    sizes = sorted({row["size"] for row in rows})
    panels = [("preference_violations", "Slots outside the preferred period"),
              ("category_switches", "Category switches"),
              ("total_penalty", "Total penalty, full objective")]

    fig, axes = plt.subplots(1, len(panels), figsize=(12, 4.4))
    fig.subplots_adjust(top=0.76, wspace=0.28)

    group_width = 0.8
    slot = group_width / len(sizes)

    for ax, (field, heading) in zip(axes, panels):
        for position, size in enumerate(sizes):
            xs, means, errors = [], [], []

            for index, config in enumerate(configs):
                mean, ci = mean_and_ci(select(rows, size=size, config=config), field)
                xs.append(index - group_width / 2 + slot * (position + 0.5))
                means.append(mean)
                errors.append(ci)

            ax.bar(xs, means, width=slot * 0.86, color=SIZE_RAMP[position % len(SIZE_RAMP)],
                   label=f"{size} tasks", zorder=2)
            ax.errorbar(xs, means, yerr=errors, fmt="none", ecolor=TEXT_SECONDARY,
                        elinewidth=1, capsize=0, zorder=3)

        ax.set_xticks(range(len(configs)))
        ax.set_xticklabels([ABLATION_LABELS[config] for config in configs], fontsize=8)
        ax.tick_params(axis="both", length=0)
        ax.set_ylim(bottom=0)
        ax.set_title(heading, loc="left", fontsize=10, color=TEXT)

    title(fig, f"Penalty ablation: {algorithm_label(algorithm)}",
          "Planned with a penalty switched off, then scored with the full objective; "
          f"mean of {scenario_count(rows)} scenarios per size, whiskers show the 95% CI")
    legend_above(fig, *axes[0].get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# Adaptive rescheduling: how much the penalty rose after replanning, and how
# many tasks each algorithm moved to absorb the interruption
def plot_rescheduling_summary(rows, path):
    plt = pyplot()
    sizes = sorted({row["size"] for row in rows})
    algorithms = ordered_algorithms(row["algorithm"] for row in rows)

    fig, (left, right) = plt.subplots(1, 2, figsize=(10, 4.4))
    fig.subplots_adjust(top=0.76, wspace=0.25)

    grouped_columns(left, rows, "penalty_change", sizes, algorithms)
    left.set_title("Penalty change after replanning", loc="left", fontsize=10, color=TEXT)

    # Replanning a non-optimal plan can make it cheaper, so negatives are
    # allowed: rescale to fit the bars and whiskers instead of starting at 0
    if any(row["penalty_change"] < 0 for row in rows):
        left.autoscale(enable=True, axis="y")
        left.axhline(0, color=BASELINE, linewidth=1, zorder=2)

    grouped_columns(right, rows, "moved_tasks", sizes, algorithms)
    right.set_title("Tasks moved per scenario", loc="left", fontsize=10, color=TEXT)

    title(fig, "Adaptive rescheduling after two blocked future slots",
          f"Mean of {scenario_count(rows)} seeded scenarios per size; whiskers show "
          "the 95% CI. Each algorithm replans its own original schedule.")
    legend_above(fig, *left.get_legend_handles_labels())
    save(fig, path)
    plt.close(fig)


# -------------------------------------------------------------------------
# Schedules
# -------------------------------------------------------------------------

def category_color(category):
    if category in CATEGORY_ORDER:
        return CATEGORICAL[CATEGORY_ORDER.index(category)]

    return TEXT_SECONDARY


# Draws one week: a row per day, a column per slot. Tasks are rounded blocks
# in their category color. `interrupted` slots are drawn as blocked by an
# interruption, and tasks in `moved` are labelled as moved.
def draw_schedule(ax, schedule, tasks, availability, heading,
                  interrupted=frozenset(), moved=frozenset()):
    from matplotlib.patches import FancyBboxPatch, Rectangle

    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)
    gap = 0.04

    ax.set_xlim(0, SLOTS_PER_DAY)
    ax.set_ylim(NUM_DAYS, 0)
    ax.set_aspect("equal")
    ax.grid(False)

    for spine in ax.spines.values():
        spine.set_visible(False)

    ax.set_xticks([slot + 0.5 for slot in range(SLOTS_PER_DAY)])
    ax.set_xticklabels([f"Slot {slot + 1}\n{slot_period(slot)}"
                        for slot in range(SLOTS_PER_DAY)], fontsize=8)
    ax.xaxis.tick_top()
    ax.set_yticks([day + 0.5 for day in range(NUM_DAYS)])
    ax.set_yticklabels([f"Day {day + 1}" for day in range(NUM_DAYS)], fontsize=8)
    ax.tick_params(axis="both", length=0)

    # Background cells: empty, unavailable, or blocked by an interruption
    for slot in range(len(schedule)):
        day, column = divmod(slot, SLOTS_PER_DAY)

        if slot in interrupted:
            face, hatch, edge = SURFACE, "////", CRITICAL
        elif not availability[slot]:
            face, hatch, edge = SURFACE, "////", BASELINE
        else:
            face, hatch, edge = EMPTY_CELL, None, EMPTY_CELL

        ax.add_patch(Rectangle((column + gap, day + gap), 1 - 2 * gap, 1 - 2 * gap,
                               facecolor=face, edgecolor=edge, hatch=hatch,
                               linewidth=0, zorder=1))

        if slot in interrupted:
            ax.text(column + 0.5, day + 0.5, "interrupted", ha="center", va="center",
                    fontsize=6.5, color=CRITICAL, zorder=2,
                    bbox={"facecolor": SURFACE, "edgecolor": "none", "pad": 1})

    # Tasks, one block each
    for task_id, slots in occupied.items():
        task = by_id[task_id]
        day, column = divmod(slots[0], SLOTS_PER_DAY)
        finish = slots[-1] + 1

        ax.add_patch(FancyBboxPatch(
            (column + gap, day + 0.12), len(slots) - 2 * gap, 0.76,
            boxstyle="round,pad=0,rounding_size=0.08",
            facecolor=category_color(task.category), edgecolor="none", zorder=3))

        notes = []

        if finish > task.deadline:
            notes.append(f"late +{finish - task.deadline}")

        if task_id in moved:
            notes.append("moved")

        center = column + len(slots) / 2

        ax.text(center, day + (0.4 if notes else 0.5), task_label(task_id),
                ha="center", va="center", fontsize=9, fontweight="bold",
                color=FILL_TEXT, zorder=4)

        if notes:
            ax.text(center, day + 0.68, ", ".join(notes), ha="center", va="center",
                    fontsize=6.5, color=FILL_TEXT, zorder=4)

    unfinished = [task_label(task.id) for task in tasks if task.id not in occupied]
    footer = f"penalty {evaluate_schedule(schedule, tasks)}"

    if unfinished:
        footer += "\nunfinished: " + ", ".join(unfinished)

    ax.set_title(heading, loc="left", fontsize=10, color=TEXT, pad=30)
    ax.text(0, NUM_DAYS + 0.25, footer, ha="left", va="top", fontsize=8,
            color=TEXT_SECONDARY)


def category_legend(fig, tasks):
    from matplotlib.patches import Patch

    categories = [category for category in CATEGORY_ORDER
                  if any(task.category == category for task in tasks)]
    handles = [Patch(facecolor=category_color(category), label=category)
               for category in categories]

    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.01, 0),
               ncol=len(handles), fontsize=9, handlelength=1)


# Several schedules for the same tasks side by side, e.g. one per algorithm.
# `entries` is a list of (heading, schedule, availability).
def plot_schedules(entries, tasks, path, heading="Schedules"):
    plt = pyplot()

    fig, axes = plt.subplots(1, len(entries), figsize=(3.2 * len(entries), 4.9),
                             squeeze=False)
    fig.subplots_adjust(left=0.06, right=0.98, top=0.8, bottom=0.17, wspace=0.3)

    for ax, (name, schedule, availability) in zip(axes[0], entries):
        draw_schedule(ax, schedule, tasks, availability, name)

    fig.text(0.01, 0.99, heading, ha="left", va="top", fontsize=12,
             fontweight="bold", color=TEXT)
    category_legend(fig, tasks)
    save(fig, path)
    plt.close(fig)


# Tasks whose slots differ between two schedules, split into moved (in both),
# dropped (only before) and added (only after)
def schedule_changes(before, after):
    old, new = task_slots(before), task_slots(after)

    moved = {task_id for task_id in old.keys() & new.keys() if old[task_id] != new[task_id]}

    return moved, set(old) - set(new), set(new) - set(old)


# A schedule before and after an interruption. The interrupted slots are the
# ones that were available before and are not available after.
def plot_rescheduling(before, after, tasks, availability_before, availability_after, path,
                      heading="Adaptive rescheduling"):
    plt = pyplot()

    interrupted = {slot for slot in range(len(before))
                   if availability_before[slot] and not availability_after[slot]}
    moved, dropped, added = schedule_changes(before, after)

    fig, (left, right) = plt.subplots(1, 2, figsize=(6.6, 4.9))
    fig.subplots_adjust(left=0.1, right=0.98, top=0.78, bottom=0.17, wspace=0.3)

    draw_schedule(left, before, tasks, availability_before, "Before the interruption")
    draw_schedule(right, after, tasks, availability_after, "After replanning",
                  interrupted=interrupted, moved=moved)

    changes = [f"{len(moved)} moved", f"{len(dropped)} dropped", f"{len(added)} added"]
    details = []

    for label, ids in (("dropped", dropped), ("added", added)):
        if ids:
            details.append(label + ": " + ", ".join(task_label(i) for i in sorted(ids)))

    fig.text(0.01, 0.99, heading, ha="left", va="top", fontsize=12,
             fontweight="bold", color=TEXT)
    fig.text(0.01, 0.945, "Changes: " + ", ".join(changes)
             + ("   (" + "; ".join(details) + ")" if details else ""),
             ha="left", va="top", fontsize=9, color=TEXT_SECONDARY)
    category_legend(fig, tasks)
    save(fig, path)
    plt.close(fig)


# -------------------------------------------------------------------------
# Command line
# -------------------------------------------------------------------------

def make_graphs(results, figures):
    comparison_path = os.path.join(results, "comparison.csv")
    ablation_path = os.path.join(results, "ablation.csv")
    rescheduling_path = os.path.join(results, "rescheduling.csv")

    if os.path.exists(comparison_path):
        rows = load_rows(comparison_path)

        plot_penalty_comparison(rows, os.path.join(figures, "penalty_comparison.png"))
        plot_runtime_comparison(rows, os.path.join(figures, "runtime_comparison.png"))
        plot_completion(rows, os.path.join(figures, "task_completion.png"))

        if any(row["beam_width"] is not None for row in rows):
            plot_beam_widths(rows, os.path.join(figures, "beam_width_comparison.png"))
    else:
        print("no", comparison_path, "- run experiments.py first")

    if os.path.exists(ablation_path):
        rows = load_rows(ablation_path)

        for algorithm in ordered_algorithms(row["algorithm"] for row in rows):
            plot_ablation(rows, algorithm,
                          os.path.join(figures, f"ablation_{algorithm}.png"))

    if os.path.exists(rescheduling_path):
        plot_rescheduling_summary(load_rows(rescheduling_path),
                                  os.path.join(figures, "rescheduling_summary.png"))


# Runs every algorithm on one seeded scenario, prints the schedules as text
# and draws them side by side
def show_scenario(size, index, figures):
    from experiments import algorithms, scenario_seed
    from beam import BEAM_WIDTHS
    from generator import generate_tasks

    seed = scenario_seed(size, index)
    tasks = generate_tasks(size, seed)
    availability = create_availability()
    entries = []

    for task in tasks:
        print(f"{task_label(task.id)}: duration {task.duration}, deadline {task.deadline}, "
              f"priority {task.priority}, {task.category}, prefers {task.preference}")

    for name, _, runner in algorithms(BEAM_WIDTHS, include_astar=True):
        schedule = runner(tasks, availability)[0]
        entries.append((algorithm_label(name), schedule, availability))

        print()
        print(algorithm_label(name))
        print(format_schedule(schedule, tasks, availability))

    plot_schedules(entries, tasks,
                   os.path.join(figures, f"schedules_{size}_tasks_seed_{seed}.png"),
                   heading=f"Schedules for {size} tasks (seed {seed})")


# One algorithm's original plan for a seeded scenario, the same interruption
# the rescheduling experiment uses, and the replanned week, drawn side by side
def show_rescheduling(size, index, algorithm, figures, replan_slot=None):
    from experiments import (ASTAR_TIME_LIMIT, algorithms, scenario_seed,
                             interruption_seed)
    from beam import BEAM_WIDTHS, DEFAULT_BEAM_WIDTH
    from generator import generate_tasks
    from reschedule import REPLAN_SLOT, introduce_interruption, reschedule

    replan_slot = REPLAN_SLOT if replan_slot is None else replan_slot
    seed = scenario_seed(size, index)
    tasks = generate_tasks(size, seed)
    availability = create_availability()
    _, blocked = introduce_interruption(availability, replan_slot,
                                        interruption_seed(size, index))

    widths = sorted(set(BEAM_WIDTHS) | {DEFAULT_BEAM_WIDTH})
    runners = {name: (width, runner) for name, width, runner
               in algorithms(widths, include_astar=True)}

    if algorithm not in runners:
        raise ValueError(f"unknown algorithm {algorithm!r}; choose from {sorted(runners)}")

    width, runner = runners[algorithm]
    original = runner(tasks, availability)[0]
    result = reschedule(original, tasks, availability, replan_slot, blocked,
                        algorithm="beam" if width is not None else algorithm,
                        time_limit=ASTAR_TIME_LIMIT,
                        beam_width=width or DEFAULT_BEAM_WIDTH)

    day = replan_slot // SLOTS_PER_DAY + 1

    print(f"{algorithm_label(algorithm)}, {size} tasks, seed {seed}: replanning at "
          f"slot {replan_slot} (start of day {day}), blocked slots {list(blocked)}")
    print()
    print("Before")
    print(format_schedule(original, tasks, availability))
    print()
    print("After")
    print(format_schedule(result.schedule, tasks, result.availability))
    print()
    print(f"penalty {result.original_penalty} -> {result.revised_penalty} "
          f"({result.penalty_change:+d}); moved {list(result.moved)}, "
          f"dropped {list(result.dropped)}, added {list(result.added)}")

    path = os.path.join(figures, f"rescheduling_{algorithm}_{size}_tasks_seed_{seed}.png")
    plot_rescheduling(original, result.schedule, tasks, availability, result.availability,
                      path, heading=f"Adaptive rescheduling: {algorithm_label(algorithm)}, "
                                    f"{size} tasks (seed {seed}), replanned at the start "
                                    f"of day {day}")

    return result, path


def main():
    parser = argparse.ArgumentParser(description="Draw schedules and experiment graphs.")
    commands = parser.add_subparsers(dest="command", required=True)

    graphs = commands.add_parser("graphs", help="graphs from the experiment CSV files")
    graphs.add_argument("--results", default=RESULTS_DIR)
    graphs.add_argument("--out", default=None, help="defaults to <results>/figures")

    scenario = commands.add_parser("schedule", help="every algorithm on one scenario")
    scenario.add_argument("--size", type=int, default=8)
    scenario.add_argument("--scenario", type=int, default=0)
    scenario.add_argument("--out", default=FIGURES_DIR)

    replan = commands.add_parser("reschedule",
                                 help="one algorithm's schedule before and after an interruption")
    replan.add_argument("--size", type=int, default=8)
    replan.add_argument("--scenario", type=int, default=0)
    replan.add_argument("--algorithm", default="astar",
                        help="greedy, astar or beam_<width> (default astar)")
    replan.add_argument("--replan-slot", type=int, default=None,
                        help="day boundary to replan at (default 8, start of day 3)")
    replan.add_argument("--out", default=FIGURES_DIR)

    args = parser.parse_args()

    if args.command == "graphs":
        make_graphs(args.results, args.out or os.path.join(args.results, "figures"))
    elif args.command == "reschedule":
        show_rescheduling(args.size, args.scenario, args.algorithm, args.out,
                          args.replan_slot)
    else:
        show_scenario(args.size, args.scenario, args.out)


if __name__ == "__main__":
    main()
