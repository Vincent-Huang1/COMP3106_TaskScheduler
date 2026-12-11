# Builds the report's figures and LaTeX tables from the experiment CSVs, so
# every number in them comes straight from results/. Run from the repository
# root after experiments.py:
#
#     .venv/bin/python report/build_assets.py
#
# Writes report/figures/*.pdf and report/tables/*.tex.

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import visualize
from visualize import (
    load_rows,
    select,
    mean_and_ci,
    algorithm_label,
    ordered_algorithms,
    plot_penalty_comparison,
    plot_beam_widths,
    plot_ablation,
    plot_rescheduling_summary,
    plot_schedules
)
from environment import create_availability
from experiments import scenario_seed
from generator import generate_tasks
from greedy import greedy_schedule
from astar import astar_search
from beam import beam_search

RESULTS = os.path.join(ROOT, "results")
REPORT = os.path.join(ROOT, "report")
FIGURES = os.environ.get("FIGURES_DIR", os.path.join(REPORT, "figures"))
EXT = os.environ.get("FIGURE_EXT", "pdf")
TABLES = os.path.join(REPORT, "tables")

TEXT_WIDTH = 7.0          # inches, matches the 0.75 in margins in main.tex
EXAMPLE_SIZE = 12         # scenario drawn in the qualitative figure
EXAMPLE_INDEX = 0         # seed 12000, also the GUI's "beam search limitations" preset


def figures():
    visualize.REPORT_WIDTH = TEXT_WIDTH

    comparison = load_rows(os.path.join(RESULTS, "comparison.csv"))
    ablation = load_rows(os.path.join(RESULTS, "ablation.csv"))
    rescheduling = load_rows(os.path.join(RESULTS, "rescheduling.csv"))

    plot_penalty_comparison(comparison, os.path.join(FIGURES, "penalty_comparison." + EXT))
    plot_beam_widths(comparison, os.path.join(FIGURES, "beam_width_comparison." + EXT))
    plot_ablation(ablation, "astar", os.path.join(FIGURES, "ablation_astar." + EXT))
    plot_rescheduling_summary(rescheduling,
                              os.path.join(FIGURES, "rescheduling_summary." + EXT))

    tasks = generate_tasks(EXAMPLE_SIZE, scenario_seed(EXAMPLE_SIZE, EXAMPLE_INDEX))
    availability = create_availability()
    entries = [
        ("Greedy (EDF)", greedy_schedule(tasks, availability), availability),
        ("A*", astar_search(tasks, availability).schedule, availability),
        ("Beam (w = 10)", beam_search(tasks, availability, 10).schedule, availability)
    ]
    plot_schedules(entries, tasks, os.path.join(FIGURES, "example_schedules." + EXT))

    # The example's tasks, for the caption and the qualitative discussion
    lines = [r"\begin{tabular}{rrrrll}", r"\toprule",
             r"Task & Dur. & Deadline & Priority & Category & Prefers \\", r"\midrule"]

    for task in tasks:
        lines.append(f"T{task.id} & {task.duration} & {task.deadline} & {task.priority} & "
                     f"{task.category} & {task.preference} \\\\")

    lines += [r"\bottomrule", r"\end{tabular}"]
    write(os.path.join(TABLES, "example_tasks.tex"), lines)


def fmt(value, digits=1):
    return "--" if value is None else f"{value:.{digits}f}"


# Main results table: one row per workload size and algorithm
def comparison_table():
    rows = load_rows(os.path.join(RESULTS, "comparison.csv"))
    sizes = sorted({row["size"] for row in rows})
    algorithms = ordered_algorithms(row["algorithm"] for row in rows)

    lines = [r"\begin{tabular}{rlrrrrrrr}", r"\toprule",
             r"Tasks & Algorithm & Penalty (95\% CI) & Optimal & Gap & On time (\%) "
             r"& Unfinished & Expanded & Time (ms) \\",
             r"\midrule"]

    for size in sizes:
        for position, name in enumerate(algorithms):
            group = select(rows, size=size, algorithm=name)
            penalty, ci = mean_and_ci(group, "total_penalty")
            gaps = [row["optimality_gap"] for row in group if row["optimality_gap"] is not None]
            optimal = f"{sum(1 for gap in gaps if gap == 0)}/{len(group)}" if gaps else "--"
            expanded = mean_and_ci(group, "states_expanded")[0]

            lines.append(" & ".join([
                str(size) if position == 0 else "",
                algorithm_label(name).replace("A*", "A$^*$"),
                fmt(penalty) + r" $\pm$ " + fmt(ci),
                optimal,
                fmt(sum(gaps) / len(gaps)) if gaps else "--",
                fmt(mean_and_ci(group, "on_time_pct")[0]),
                fmt(mean_and_ci(group, "unfinished_tasks")[0], 2),
                fmt(expanded, 0) if expanded is not None else "--",
                fmt(mean_and_ci(group, "runtime_s", 1000)[0], 2)
            ]) + r" \\")

        if size != sizes[-1]:
            lines.append(r"\midrule")

    lines += [r"\bottomrule", r"\end{tabular}"]
    write(os.path.join(TABLES, "comparison.tex"), lines)


def write(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w") as file:
        file.write("\n".join(lines) + "\n")

    print("wrote", os.path.relpath(path, ROOT))


if __name__ == "__main__":
    figures()
    comparison_table()
