import argparse
import csv
import os
import statistics
import time
from contextlib import contextmanager

import cost
from cost import (
    lateness_penalty,
    unfinished_penalty,
    preference_penalty,
    switching_penalty,
    slot_period,
    task_slots,
    evaluate_schedule
)
from environment import NUM_DAYS, SLOTS_PER_DAY, create_availability
from generator import WORKLOAD_SIZES, generate_tasks
from greedy import greedy_schedule
from beam import BEAM_WIDTHS, DEFAULT_BEAM_WIDTH, beam_search
from reschedule import REPLAN_SLOT, introduce_interruption, reschedule

# A* is optional until astar.py exists. Without it the experiments still run,
# but there are no A* rows and no optimality gaps. Only a missing astar.py is
# tolerated: an error inside it is raised, not silently skipped.
try:
    import astar
except ModuleNotFoundError as error:
    if error.name != "astar":
        raise

    astar = None

SCENARIOS_PER_SIZE = 30
ASTAR_TIME_LIMIT = 10   # seconds
RESULTS_DIR = "results"

# Penalty ablations: (name, preference penalty on, switching penalty on)
ABLATIONS = [
    ("full", True, True),
    ("no_preference", False, True),
    ("no_switching", True, False),
    ("no_preference_no_switching", False, False)
]


# Every workload size gets its own block of seeds. generate_tasks draws the
# task properties in a fixed order, so reusing a seed across sizes would make
# the 5 task scenario the first five tasks of the 8 task one.
def scenario_seed(size, index):
    return size * 1000 + index


# Seed for a scenario's interruption. Offset from the task seed so the
# blocked slots are not drawn from the same random stream as the tasks, and
# still unique, since there are far fewer than 500 scenarios per size.
def interruption_seed(size, index):
    return scenario_seed(size, index) + 500


# -------------------------------------------------------------------------
# Algorithms
# Every runner takes (tasks, availability) and returns
# (schedule, states expanded or None, timed out or None).
# -------------------------------------------------------------------------

def run_greedy(tasks, availability):
    return greedy_schedule(tasks, availability), None, None


def beam_runner(width):
    def run(tasks, availability):
        result = beam_search(tasks, availability, width)
        return result.schedule, result.states_expanded, None

    return run


# The one place that knows A*'s interface. It expects
#     astar.astar_search(tasks, availability, time_limit)
# to return an object with .schedule (20 slots), .states_expanded and
# .timed_out. "States expanded" should count the states whose successors
# were generated, the same as beam search, so the two can be compared.
def run_astar(tasks, availability):
    result = astar.astar_search(tasks, availability, time_limit=ASTAR_TIME_LIMIT)
    return list(result.schedule), result.states_expanded, result.timed_out


# Returns [(algorithm name, beam width or None, runner)]
def algorithms(widths, include_astar):
    chosen = [("greedy", None, run_greedy)]

    if include_astar and astar is not None:
        chosen.append(("astar", None, run_astar))

    for width in widths:
        chosen.append((f"beam_{width}", width, beam_runner(width)))

    return chosen


# Runs one algorithm and times it
def timed_run(runner, tasks, availability):
    start = time.perf_counter()
    schedule, states_expanded, timed_out = runner(tasks, availability)
    runtime = time.perf_counter() - start

    return schedule, {
        "runtime_s": round(runtime, 6),
        "states_expanded": states_expanded,
        "timed_out": timed_out
    }


# -------------------------------------------------------------------------
# Metrics
# -------------------------------------------------------------------------

# Splits the total penalty of a schedule into its parts, and counts the
# things those parts are charged for. The parts always add up to
# evaluate_schedule. A task finishing exactly at its deadline is on time,
# and unfinished tasks count as not on time.
def schedule_metrics(schedule, tasks):
    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)

    metrics = {
        "total_penalty": evaluate_schedule(schedule, tasks),
        "lateness_penalty": 0,
        "unfinished_penalty": 0,
        "preference_penalty": 0,
        "switching_penalty": 0,
        "on_time_tasks": 0,
        "late_tasks": 0,
        "unfinished_tasks": 0,
        "on_time_pct": 100.0,
        "preference_violations": 0,
        "category_switches": 0
    }

    for task in tasks:
        slots = occupied.get(task.id, [])

        if len(slots) != task.duration:
            metrics["unfinished_penalty"] += unfinished_penalty(task)
            metrics["unfinished_tasks"] += 1
            continue

        finish = slots[-1] + 1

        metrics["lateness_penalty"] += lateness_penalty(task, finish)
        metrics["preference_penalty"] += preference_penalty(task, slots[0])

        if finish <= task.deadline:
            metrics["on_time_tasks"] += 1
        else:
            metrics["late_tasks"] += 1

        if task.preference in ("early", "late"):
            metrics["preference_violations"] += sum(
                1 for slot in slots if slot_period(slot) != task.preference)

    # Same rule as evaluate_schedule: adjacent occupied slots on the same day
    for day in range(NUM_DAYS):
        day_start = day * SLOTS_PER_DAY

        for slot in range(day_start, day_start + SLOTS_PER_DAY - 1):
            previous = by_id.get(schedule[slot])
            current = by_id.get(schedule[slot + 1])

            if previous is None or current is None:
                continue

            metrics["switching_penalty"] += switching_penalty(previous, current)

            if previous.category != current.category:
                metrics["category_switches"] += 1

    if tasks:
        metrics["on_time_pct"] = round(100 * metrics["on_time_tasks"] / len(tasks), 2)

    return metrics


# Fills in each row's gap to the A* optimum of the same scenario. The gap is
# only known when A* finished inside its time limit.
def add_optimality_gaps(scenario_rows):
    reference = None

    for row in scenario_rows:
        if row["algorithm"] == "astar" and not row["timed_out"]:
            reference = row["total_penalty"]

    for row in scenario_rows:
        row["optimal_penalty"] = reference
        row["optimality_gap"] = None
        row["optimality_gap_pct"] = None

        if reference is None:
            continue

        gap = row["total_penalty"] - reference
        row["optimality_gap"] = gap

        if reference > 0:
            row["optimality_gap_pct"] = round(100 * gap / reference, 2)

        # A schedule cheaper than the "optimum" means A* is not optimal
        if gap < 0:
            print(f"WARNING: {row['algorithm']} beat A* on size {row['size']} "
                  f"seed {row['seed']} ({row['total_penalty']} < {reference})")


# -------------------------------------------------------------------------
# Experiments
# -------------------------------------------------------------------------

# Greedy, A* and beam search (at every width) on the same seeded scenarios.
# The beam width comparison is read from these rows, because every width
# already runs on every scenario next to the A* reference.
def comparison_experiment(sizes, count, widths, include_astar):
    rows = []
    chosen = algorithms(widths, include_astar)

    for size in sizes:
        print(f"comparison: {count} scenarios with {size} tasks")

        for index in range(count):
            seed = scenario_seed(size, index)
            tasks = generate_tasks(size, seed)
            availability = create_availability()
            scenario_rows = []

            for name, width, runner in chosen:
                schedule, run_info = timed_run(runner, tasks, availability)

                row = {
                    "size": size,
                    "scenario": index,
                    "seed": seed,
                    "algorithm": name,
                    "beam_width": width
                }
                row.update(run_info)
                row.update(schedule_metrics(schedule, tasks))
                scenario_rows.append(row)

            add_optimality_gaps(scenario_rows)
            rows.extend(scenario_rows)

    return rows


# Temporarily turns the preference and / or switching penalty off.
# The cost functions read their weights from the cost module each time they
# run, and search.py imports the functions rather than the weights, so this
# reaches every algorithm. The weights are always restored afterwards.
@contextmanager
def penalty_weights(preference=True, switching=True):
    saved = (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT)

    if not preference:
        cost.PREFERENCE_WEIGHT = 0

    if not switching:
        cost.SWITCHING_WEIGHT = 0

    try:
        yield
    finally:
        cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT = saved


# Plans with each penalty switched off, then scores the plan with the full
# objective. This shows what each penalty actually changes in the schedules.
# Greedy is left out because it ignores both penalties, so switching them
# off cannot change its plans.
def ablation_experiment(sizes, count, width, include_astar):
    rows = []
    chosen = [entry for entry in algorithms([width], include_astar)
              if entry[0] != "greedy"]

    for size in sizes:
        print(f"ablation: {count} scenarios with {size} tasks")

        for index in range(count):
            seed = scenario_seed(size, index)
            tasks = generate_tasks(size, seed)
            availability = create_availability()

            for config, preference, switching in ABLATIONS:
                for name, beam_width, runner in chosen:
                    with penalty_weights(preference, switching):
                        schedule, run_info = timed_run(runner, tasks, availability)
                        planned_penalty = evaluate_schedule(schedule, tasks)

                    row = {
                        "size": size,
                        "scenario": index,
                        "seed": seed,
                        "config": config,
                        "algorithm": name,
                        "beam_width": beam_width,
                        "planned_penalty": planned_penalty
                    }
                    row.update(run_info)
                    # Scored outside the context, so with the full objective
                    row.update(schedule_metrics(schedule, tasks))
                    rows.append(row)

    return rows


# Adaptive rescheduling. Each algorithm plans the week, two future slots
# from `replan_slot` on are then blocked (the same two for every algorithm in
# a scenario), and the same algorithm replans from its own original
# schedule. Work before `replan_slot` is kept exactly as planned.
#
# Different algorithms usually plan different first days, so they replan
# from different completed-work prefixes. These rows measure each
# algorithm's end-to-end adaptation, not identical replanning problems.
# Scenarios where the interruption only hits empty slots are kept.
def rescheduling_experiment(sizes, count, widths, include_astar, replan_slot=REPLAN_SLOT):
    rows = []
    chosen = algorithms(widths, include_astar)

    for size in sizes:
        print(f"rescheduling: {count} scenarios with {size} tasks")

        for index in range(count):
            seed = scenario_seed(size, index)
            tasks = generate_tasks(size, seed)
            availability = create_availability()
            _, blocked = introduce_interruption(availability, replan_slot,
                                                interruption_seed(size, index))

            for name, width, runner in chosen:
                original, original_info = timed_run(runner, tasks, availability)
                result = reschedule(original, tasks, availability, replan_slot, blocked,
                                    algorithm="beam" if width is not None else name,
                                    time_limit=ASTAR_TIME_LIMIT,
                                    beam_width=width or DEFAULT_BEAM_WIDTH)

                before = schedule_metrics(original, tasks)
                after = schedule_metrics(result.schedule, tasks)
                hit = [original[slot] for slot in blocked if original[slot] is not None]

                rows.append({
                    "size": size,
                    "scenario": index,
                    "seed": seed,
                    "algorithm": name,
                    "beam_width": width,
                    "replan_slot": replan_slot,
                    "blocked_slots": " ".join(str(slot) for slot in blocked),
                    "affected_slots": len(hit),
                    "affected_tasks": len(set(hit)),
                    "tasks_done_before_replan": len(
                        {task_id for task_id in original[:replan_slot] if task_id is not None}),
                    "original_penalty": result.original_penalty,
                    "original_runtime_s": original_info["runtime_s"],
                    "original_timed_out": original_info["timed_out"],
                    "revised_penalty": result.revised_penalty,
                    "penalty_change": result.penalty_change,
                    "replan_runtime_s": round(result.runtime_s, 6),
                    "states_expanded": result.states_expanded,
                    "timed_out": result.timed_out,
                    "moved_tasks": len(result.moved),
                    "dropped_tasks": len(result.dropped),
                    "added_tasks": len(result.added),
                    "original_on_time_pct": before["on_time_pct"],
                    "revised_on_time_pct": after["on_time_pct"],
                    "original_unfinished": before["unfinished_tasks"],
                    "revised_unfinished": after["unfinished_tasks"],
                    "revised_late_tasks": after["late_tasks"]
                })

                # The revised schedule keeps the optimal plan's past and only
                # loses slots, so it can never beat a proven optimum
                if name == "astar" and original_info["timed_out"] is False \
                        and result.penalty_change < 0:
                    print(f"WARNING: replanning beat the A* optimum on size {size} "
                          f"seed {seed} ({result.revised_penalty} < "
                          f"{result.original_penalty})")

    return rows


# One line per workload size and algorithm
def summarize_rescheduling(rows):
    groups = {}

    for row in rows:
        groups.setdefault((row["size"], row["algorithm"]), []).append(row)

    summary = []

    for (size, algorithm), group in groups.items():
        summary.append({
            "size": size,
            "algorithm": algorithm,
            "runs": len(group),
            "disrupted_runs": sum(1 for row in group if row["affected_slots"] > 0),
            "mean_affected_slots": mean_of(group, "affected_slots"),
            "mean_original_penalty": mean_of(group, "original_penalty"),
            "mean_revised_penalty": mean_of(group, "revised_penalty"),
            "mean_penalty_change": mean_of(group, "penalty_change"),
            "mean_replan_runtime_ms": mean_of(group, "replan_runtime_s", scale=1000),
            "mean_states_expanded": mean_of(group, "states_expanded"),
            "original_timeouts": sum(1 for row in group if row["original_timed_out"]),
            "replan_timeouts": sum(1 for row in group if row["timed_out"]),
            "mean_moved": mean_of(group, "moved_tasks"),
            "mean_dropped": mean_of(group, "dropped_tasks"),
            "mean_added": mean_of(group, "added_tasks"),
            "mean_original_on_time_pct": mean_of(group, "original_on_time_pct"),
            "mean_revised_on_time_pct": mean_of(group, "revised_on_time_pct"),
            "mean_revised_unfinished": mean_of(group, "revised_unfinished")
        })

    return summary


# -------------------------------------------------------------------------
# Summaries and output
# -------------------------------------------------------------------------

def mean_of(rows, field, scale=1):
    values = [row[field] for row in rows if row[field] is not None]

    if not values:
        return None

    return round(scale * statistics.mean(values), 4)


# One line per group, with the averages used in the report tables
def summarize(rows, group_fields):
    groups = {}

    for row in rows:
        groups.setdefault(tuple(row[field] for field in group_fields), []).append(row)

    summary = []

    for key, group in groups.items():
        line = dict(zip(group_fields, key))
        gaps = [row["optimality_gap"] for row in group
                if row.get("optimality_gap") is not None]

        line.update({
            "runs": len(group),
            "mean_penalty": mean_of(group, "total_penalty"),
            "mean_runtime_ms": mean_of(group, "runtime_s", scale=1000),
            "mean_on_time_pct": mean_of(group, "on_time_pct"),
            "mean_unfinished": mean_of(group, "unfinished_tasks"),
            "mean_states_expanded": mean_of(group, "states_expanded"),
            "mean_preference_violations": mean_of(group, "preference_violations"),
            "mean_category_switches": mean_of(group, "category_switches"),
            "timeouts": sum(1 for row in group if row["timed_out"]),
            "runs_with_gap": len(gaps),
            "mean_optimality_gap": round(statistics.mean(gaps), 4) if gaps else None,
            "optimal_found": sum(1 for gap in gaps if gap == 0) if gaps else None
        })
        summary.append(line)

    return summary


def write_csv(rows, path):
    if not rows:
        return

    with open(path, "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()

        for row in rows:
            writer.writerow({field: "" if value is None else value
                             for field, value in row.items()})

    print("wrote", path)


def print_table(rows, fields):
    def text(value):
        return "-" if value is None else str(value)

    widths = [max(len(field), *(len(text(row[field])) for row in rows))
              for field in fields]

    print("  ".join(field.ljust(width) for field, width in zip(fields, widths)))

    for row in rows:
        print("  ".join(text(row[field]).ljust(width)
                        for field, width in zip(fields, widths)))


def main():
    parser = argparse.ArgumentParser(description="Run the scheduling experiments.")
    parser.add_argument("--experiments", nargs="+",
                        default=["comparison", "ablation", "rescheduling"],
                        choices=["comparison", "ablation", "rescheduling"])
    parser.add_argument("--sizes", nargs="+", type=int, default=WORKLOAD_SIZES)
    parser.add_argument("--scenarios", type=int, default=SCENARIOS_PER_SIZE,
                        help="seeded scenarios per workload size")
    parser.add_argument("--widths", nargs="+", type=int, default=BEAM_WIDTHS,
                        help="beam widths for the comparison")
    parser.add_argument("--ablation-width", type=int, default=DEFAULT_BEAM_WIDTH)
    parser.add_argument("--reschedule-widths", nargs="+", type=int,
                        default=[DEFAULT_BEAM_WIDTH],
                        help="beam widths for the rescheduling experiment")
    parser.add_argument("--replan-slot", type=int, default=REPLAN_SLOT,
                        help="day boundary to replan at (default 8, start of day 3)")
    parser.add_argument("--no-astar", action="store_true", help="leave A* out")
    parser.add_argument("--out", default=RESULTS_DIR)
    args = parser.parse_args()

    include_astar = not args.no_astar

    if include_astar and astar is None:
        print("astar.py not found, so A* and optimality gaps are left out")

    os.makedirs(args.out, exist_ok=True)

    if "comparison" in args.experiments:
        rows = comparison_experiment(args.sizes, args.scenarios, args.widths, include_astar)
        summary = summarize(rows, ["size", "algorithm"])

        write_csv(rows, os.path.join(args.out, "comparison.csv"))
        write_csv(summary, os.path.join(args.out, "comparison_summary.csv"))
        print()
        print_table(summary, ["size", "algorithm", "mean_penalty", "mean_runtime_ms",
                              "mean_on_time_pct", "mean_unfinished",
                              "mean_states_expanded", "timeouts",
                              "mean_optimality_gap", "optimal_found"])
        print()

    if "ablation" in args.experiments:
        rows = ablation_experiment(args.sizes, args.scenarios, args.ablation_width,
                                   include_astar)
        summary = summarize(rows, ["size", "algorithm", "config"])

        write_csv(rows, os.path.join(args.out, "ablation.csv"))
        write_csv(summary, os.path.join(args.out, "ablation_summary.csv"))
        print()
        print_table(summary, ["size", "algorithm", "config", "mean_penalty",
                              "mean_preference_violations", "mean_category_switches",
                              "mean_on_time_pct", "mean_unfinished"])
        print()

    if "rescheduling" in args.experiments:
        rows = rescheduling_experiment(args.sizes, args.scenarios, args.reschedule_widths,
                                       include_astar, args.replan_slot)
        summary = summarize_rescheduling(rows)

        write_csv(rows, os.path.join(args.out, "rescheduling.csv"))
        write_csv(summary, os.path.join(args.out, "rescheduling_summary.csv"))
        print()
        print_table(summary, ["size", "algorithm", "disrupted_runs",
                              "mean_original_penalty", "mean_revised_penalty",
                              "mean_penalty_change", "mean_replan_runtime_ms",
                              "mean_states_expanded", "replan_timeouts",
                              "mean_moved", "mean_dropped", "mean_added"])


if __name__ == "__main__":
    main()
