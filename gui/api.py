# JSON-ready functions behind the demo GUI.
#
# Every schedule, penalty and metric here comes from the project's own
# modules (generator, greedy, astar, beam, reschedule, cost, experiments).
# This file only validates request values, calls them, and converts the
# results to plain dicts and lists. It contains no scheduling logic.

import glob
import os
import time

from environment import NUM_DAYS, SLOTS_PER_DAY, TOTAL_SLOTS, create_availability
from generator import CATEGORIES, PREFERENCES, WORKLOAD_SIZES, generate_tasks
from cost import (
    evaluate_schedule,
    lateness_penalty,
    preference_penalty,
    switching_penalty,
    task_slots,
    unfinished_penalty
)
from greedy import greedy_schedule
from astar import DEFAULT_TIME_LIMIT, astar_search
from beam import BEAM_WIDTHS, DEFAULT_BEAM_WIDTH, beam_search
from reschedule import REPLAN_SLOT, INTERRUPTED_SLOTS, apply_interruption, \
    introduce_interruption, reschedule
from experiments import SCENARIOS_PER_SIZE, schedule_metrics, summarize, summarize_rescheduling
from search_trace import SearchTrace
from visualize import load_rows

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS_ROOT = ROOT          # where results/ and results_*/ are looked for
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
ALGORITHMS = ("greedy", "astar", "beam")
MAX_TIME_LIMIT = 60
MAX_BEAM_WIDTH = 1000
MAX_TASKS = 15
TRACE_STEPS = 400
TRACE_ITEMS = 40
RESULT_FILES = ("comparison", "ablation", "rescheduling")

# Demonstration presets. The reference values are what earlier runs
# measured; the GUI always recomputes and shows the live result, and only
# uses these to flag a mismatch.
PRESETS = [
    {
        "id": "small",
        "name": "Small educational workload",
        "description": "5 tasks: small enough to follow every search decision.",
        "size": 5, "seed": 5000, "view": "explorer", "algorithm": "astar",
        "reference": None
    },
    {
        "id": "beam-limits",
        "name": "Beam search limitations",
        "description": "Compares beam widths 10 to 160 with the A* optimum on a hard 12-task week.",
        "size": 12, "seed": 12000, "view": "planner", "algorithm": "beam",
        "extra_widths": [10, 40, 160],
        "reference": {"greedy": 70, "astar": 27, "beam_10": 43, "beam_20": 43,
                      "beam_40": 43, "beam_160": 27}
    },
    {
        "id": "improvement",
        "name": "Intelligent scheduling improvement",
        "description": "A 12-task week where the greedy baseline struggles; compare it with search.",
        "size": 12, "seed": 12001, "view": "planner", "algorithm": "astar",
        "reference": {"greedy": 305, "astar": 60, "beam_20": 60}
    },
    {
        "id": "rescheduling",
        "name": "Adaptive rescheduling",
        "description": "Two seeded future slots are lost; A* replans from the start of Wednesday.",
        "size": 12, "seed": 12001, "view": "reschedule", "algorithm": "astar",
        "replan_slot": 8, "interruption_seed": 12001 + 500,
        "reference": {"original": 60, "revised": 66}
    }
]


# -------------------------------------------------------------------------
# Request validation
# -------------------------------------------------------------------------

def integer(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")

    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")

    return value


def number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")

    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")

    return value


def availability_from(value):
    if value is None:
        return create_availability()

    if not isinstance(value, list) or len(value) != TOTAL_SLOTS \
            or not all(isinstance(slot, bool) for slot in value):
        raise ValueError(f"availability must be a list of {TOTAL_SLOTS} true / false values")

    return list(value)


def scenario_from(request):
    size = integer(request.get("size"), "size", 1, MAX_TASKS)
    seed = integer(request.get("seed"), "seed", 0, 10 ** 9)

    return generate_tasks(size, seed), availability_from(request.get("availability"))


def settings_from(request):
    width = integer(request.get("beam_width", DEFAULT_BEAM_WIDTH), "beam width",
                    1, MAX_BEAM_WIDTH)
    limit = number(request.get("time_limit", DEFAULT_TIME_LIMIT), "A* time limit",
                   0, MAX_TIME_LIMIT)

    return width, limit


def algorithm_from(value):
    if value not in ALGORITHMS:
        raise ValueError(f"algorithm must be one of {', '.join(ALGORITHMS)}")

    return value


# -------------------------------------------------------------------------
# Conversion to JSON
# -------------------------------------------------------------------------

def task_dict(task):
    return {
        "id": task.id,
        "duration": task.duration,
        "deadline": task.deadline,
        "priority": task.priority,
        "category": task.category,
        "preference": task.preference
    }


# Where each task sits in a schedule and what it costs. The four parts are
# the cost module's own penalty functions. A switching penalty is charged
# to the later of the two adjacent tasks, so the parts add up to
# evaluate_schedule exactly.
def task_breakdown(schedule, tasks):
    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)
    details = []

    for task in tasks:
        slots = occupied.get(task.id, [])
        entry = {"id": task.id, "scheduled": len(slots) == task.duration,
                 "start": None, "finish": None, "late_by": 0,
                 "lateness": 0, "preference": 0, "switching": 0, "unfinished": 0}

        if entry["scheduled"]:
            start, finish = slots[0], slots[-1] + 1
            entry.update(start=start, finish=finish,
                         late_by=max(0, finish - task.deadline),
                         lateness=lateness_penalty(task, finish),
                         preference=preference_penalty(task, start))

            if start % SLOTS_PER_DAY != 0 and schedule[start - 1] is not None:
                entry["switching"] = switching_penalty(by_id[schedule[start - 1]], task)
        else:
            entry["unfinished"] = unfinished_penalty(task)

        entry["total"] = entry["lateness"] + entry["preference"] + \
            entry["switching"] + entry["unfinished"]
        details.append(entry)

    return details


def schedule_summary(schedule, tasks):
    metrics = schedule_metrics(schedule, tasks)

    return {
        "schedule": list(schedule),
        "penalty": evaluate_schedule(schedule, tasks),
        "metrics": metrics,
        "tasks": task_breakdown(schedule, tasks)
    }


# -------------------------------------------------------------------------
# Endpoints
# -------------------------------------------------------------------------

def meta():
    return {
        "days": NUM_DAYS,
        "slots_per_day": SLOTS_PER_DAY,
        "total_slots": TOTAL_SLOTS,
        "day_names": DAY_NAMES,
        "workload_sizes": WORKLOAD_SIZES,
        "categories": CATEGORIES,
        "preferences": PREFERENCES,
        "beam_widths": BEAM_WIDTHS,
        "default_beam_width": DEFAULT_BEAM_WIDTH,
        "default_time_limit": DEFAULT_TIME_LIMIT,
        "replan_slot": REPLAN_SLOT,
        "interrupted_slots": INTERRUPTED_SLOTS,
        "presets": PRESETS
    }


def scenario(request):
    tasks, availability = scenario_from(request)

    return {"tasks": [task_dict(task) for task in tasks], "availability": availability}


# Runs one algorithm without tracing, so the runtime is the real one
def run_one(tasks, availability, algorithm, width, limit):
    start = time.perf_counter()
    states_expanded, timed_out = None, None

    if algorithm == "greedy":
        schedule = greedy_schedule(tasks, availability)
    elif algorithm == "astar":
        found = astar_search(tasks, availability, time_limit=limit)
        schedule, states_expanded, timed_out = found.schedule, found.states_expanded, \
            found.timed_out
    else:
        found = beam_search(tasks, availability, width)
        schedule, states_expanded = found.schedule, found.states_expanded

    runtime = time.perf_counter() - start
    result = schedule_summary(schedule, tasks)
    result.update({
        "algorithm": algorithm,
        "key": f"beam_{width}" if algorithm == "beam" else algorithm,
        "beam_width": width if algorithm == "beam" else None,
        "runtime_ms": round(runtime * 1000, 3),
        "states_expanded": states_expanded,
        "timed_out": timed_out
    })

    return result


# Greedy, A* and beam search on the same tasks and availability, plus any
# extra beam widths asked for
def compare(request):
    tasks, availability = scenario_from(request)
    width, limit = settings_from(request)
    extra = request.get("extra_widths") or []

    if not isinstance(extra, list) or len(extra) > 6:
        raise ValueError("extra_widths must be a list of at most 6 widths")

    widths = []

    for value in [width] + extra:
        value = integer(value, "beam width", 1, MAX_BEAM_WIDTH)

        if value not in widths:
            widths.append(value)

    runs = [run_one(tasks, availability, "greedy", width, limit),
            run_one(tasks, availability, "astar", width, limit)]
    runs += [run_one(tasks, availability, "beam", value, limit) for value in widths]

    return {"tasks": [task_dict(task) for task in tasks], "availability": availability,
            "beam_width": width, "time_limit": limit, "runs": runs}


# An instrumented run for the Search Explorer. The runtime is reported
# separately and marked as instrumented: it is not a benchmark figure.
def trace(request):
    tasks, availability = scenario_from(request)
    width, limit = settings_from(request)
    algorithm = algorithm_from(request.get("algorithm"))
    recorder = SearchTrace(tasks, max_steps=TRACE_STEPS, max_items=TRACE_ITEMS)

    start = time.perf_counter()

    if algorithm == "greedy":
        greedy_schedule(tasks, availability, trace=recorder)
    elif algorithm == "astar":
        astar_search(tasks, availability, time_limit=limit, trace=recorder)
    else:
        beam_search(tasks, availability, width, trace=recorder)

    data = recorder.to_dict()
    data["instrumented_runtime_ms"] = round((time.perf_counter() - start) * 1000, 3)
    data["beam_width"] = width if algorithm == "beam" else None
    data["time_limit"] = limit if algorithm == "astar" else None
    data["tasks"] = [task_dict(task) for task in tasks]
    data["availability"] = availability
    data["summary"] = schedule_summary(data["result"]["schedule"], tasks)

    return data


def interruption(request):
    _, availability = scenario_from(request)
    current_slot = request.get("current_slot", REPLAN_SLOT)
    seed = integer(request.get("interruption_seed"), "interruption seed", 0, 10 ** 9)

    updated, blocked = introduce_interruption(availability, current_slot, seed)

    return {"blocked_slots": blocked, "availability": updated}


def replan(request):
    tasks, availability = scenario_from(request)
    width, limit = settings_from(request)
    algorithm = algorithm_from(request.get("algorithm"))
    original = request.get("original_schedule")
    current_slot = request.get("current_slot")
    blocked = request.get("blocked_slots")

    if not isinstance(original, list):
        raise ValueError("original_schedule must be a list")

    if not isinstance(blocked, list):
        raise ValueError("blocked_slots must be a list")

    result = reschedule(original, tasks, availability, current_slot, blocked,
                        algorithm=algorithm, time_limit=limit, beam_width=width)

    affected = sorted({original[slot] for slot in blocked if original[slot] is not None})

    return {
        "algorithm": algorithm,
        "beam_width": width if algorithm == "beam" else None,
        "current_slot": current_slot,
        "blocked_slots": list(result.blocked_slots),
        "availability": result.availability,
        "original": schedule_summary(original, tasks),
        "revised": schedule_summary(result.schedule, tasks),
        "original_penalty": result.original_penalty,
        "revised_penalty": result.revised_penalty,
        "penalty_change": result.penalty_change,
        "moved": list(result.moved),
        "dropped": list(result.dropped),
        "added": list(result.added),
        "affected": affected,
        "runtime_ms": round(result.runtime_s * 1000, 3),
        "states_expanded": result.states_expanded,
        "timed_out": result.timed_out
    }


# Validates an explicit interruption without replanning, so the GUI can
# explain a rejected slot before the user presses Replan
def check_interruption(request):
    _, availability = scenario_from(request)
    updated = apply_interruption(availability, request.get("current_slot"),
                                 request.get("blocked_slots") or [])

    return {"availability": updated}


# -------------------------------------------------------------------------
# Experiment results
# -------------------------------------------------------------------------

# Result folders: results/ (the final run) and any results_*/ folder, such
# as a smoke test. Each is labelled by how many scenarios per workload size
# it holds, read from the data itself.
def experiment_sources(root=ROOT):
    folders = [os.path.join(root, "results")] + \
        sorted(glob.glob(os.path.join(root, "results_*")))
    sources = []

    for folder in folders:
        files = {name: os.path.join(folder, f"{name}.csv") for name in RESULT_FILES}
        files = {name: path for name, path in files.items() if os.path.isfile(path)}

        if not files:
            continue

        data = {name: load_rows(path) for name, path in files.items()}
        summaries = {}

        # The project's own summaries, so the GUI shows what experiments.py reports
        if "comparison" in data:
            summaries["comparison"] = summarize(data["comparison"], ["size", "algorithm"])
        if "ablation" in data:
            summaries["ablation"] = summarize(data["ablation"], ["size", "algorithm", "config"])
        if "rescheduling" in data:
            summaries["rescheduling"] = summarize_rescheduling(data["rescheduling"])

        counts = {}

        for rows in data.values():
            for row in rows:
                counts.setdefault(row["size"], set()).add(row["seed"])

        per_size = min(len(seeds) for seeds in counts.values()) if counts else 0
        final = per_size >= SCENARIOS_PER_SIZE

        sources.append({
            "name": os.path.relpath(folder, root),
            "kind": "final" if final else "smoke",
            "label": ("Final results" if final else "Smoke test")
                     + f" · {per_size} scenario{'s' if per_size != 1 else ''} per size",
            "scenarios_per_size": per_size,
            "modified": max(os.path.getmtime(path) for path in files.values()),
            "rows": {name: len(rows) for name, rows in data.items()},
            "summary": summaries
        })

    # Final results first, then the newest smoke tests
    sources.sort(key=lambda source: (source["kind"] != "final", -source["modified"]))

    return {"sources": sources, "final_scenarios_per_size": SCENARIOS_PER_SIZE}


def experiments(_request=None):
    return experiment_sources(RESULTS_ROOT)


ENDPOINTS = {
    "scenario": scenario,
    "compare": compare,
    "trace": trace,
    "interruption": interruption,
    "check-interruption": check_interruption,
    "replan": replan,
    "experiments": experiments
}
