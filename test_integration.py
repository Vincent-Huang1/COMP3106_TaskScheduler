# Integrated tests: every algorithm on the same seeded workloads, and the
# experiment pipeline end to end with the real astar.py. Per algorithm
# behaviour is covered in test_greedy, test_astar and test_beam.

import os
import statistics
import tempfile
from functools import lru_cache

import cost
import experiments
import astar
from environment import TOTAL_SLOTS, create_availability
from generator import WORKLOAD_SIZES, generate_tasks
from greedy import greedy_schedule
from beam import BEAM_WIDTHS, beam_search
from astar import astar_search
from cost import evaluate_schedule
from search import create_initial_state, f_score
from experiments import (
    ABLATIONS,
    ASTAR_TIME_LIMIT,
    scenario_seed,
    schedule_metrics,
    penalty_weights,
    comparison_experiment,
    ablation_experiment,
    summarize,
    write_csv
)
from test_beam import assert_valid_schedule

try:
    import matplotlib
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

SCENARIOS = 2                       # seeded scenarios per size and availability
SMOKE_SCENARIOS = 3                 # scenarios per size in the small experiment
BLOCKED_SLOTS = (2, 3, 5, 9, 12, 13, 18)
ALGORITHMS = ["greedy", "astar"] + [f"beam_{width}" for width in BEAM_WIDTHS]


def make_availability(blocked):
    availability = create_availability()

    if blocked:
        for slot in BLOCKED_SLOTS:
            availability[slot] = False

    return availability


# Every (size, scenario index, blocked) combination used below
def cases():
    return [(size, index, blocked)
            for size in WORKLOAD_SIZES
            for index in range(SCENARIOS)
            for blocked in (False, True)]


# Runs all five configurations on one workload. Every algorithm gets the same
# task list and availability objects, so mutation by any of them is caught.
# Returns (tasks, availability, {name: (schedule, penalty, expanded, timed_out)}).
@lru_cache(maxsize=None)
def run_all(size, index, blocked):
    tasks = generate_tasks(size, scenario_seed(size, index))
    availability = make_availability(blocked)

    tasks_before = list(tasks)
    availability_before = list(availability)

    results = {}

    schedule = greedy_schedule(tasks, availability)
    results["greedy"] = (schedule, evaluate_schedule(schedule, tasks), None, None)

    found = astar_search(tasks, availability, time_limit=ASTAR_TIME_LIMIT)
    results["astar"] = (found.schedule, found.penalty, found.states_expanded,
                        found.timed_out)

    for width in BEAM_WIDTHS:
        found = beam_search(tasks, availability, width)
        results[f"beam_{width}"] = (found.schedule, found.penalty,
                                    found.states_expanded, None)

    assert tasks == tasks_before
    assert availability == availability_before

    return tasks, availability, results


@lru_cache(maxsize=None)
def smoke_comparison():
    return comparison_experiment(WORKLOAD_SIZES, SMOKE_SCENARIOS, BEAM_WIDTHS,
                                 include_astar=True)


# -------------------------------------------------------------------------
# Cross-algorithm correctness
# -------------------------------------------------------------------------

def test_all_schedules_are_valid():
    for case in cases():
        tasks, availability, results = run_all(*case)

        for name, (schedule, _, _, _) in results.items():
            # Length, known ids, consecutive slots of exactly the task's
            # duration, one day, free slots only, and each task at most once
            assert len(schedule) == TOTAL_SLOTS, (case, name)
            assert_valid_schedule(schedule, tasks, availability)


def test_blocked_slots_stay_empty():
    for case in cases():
        if not case[2]:
            continue

        _, _, results = run_all(*case)

        for name, (schedule, _, _, _) in results.items():
            for slot in BLOCKED_SLOTS:
                assert schedule[slot] is None, (case, name, slot)


def test_inputs_are_not_modified():
    # run_all checks this after all five configurations, for every case
    for case in cases():
        run_all(*case)


def test_reported_penalties_match_evaluate_schedule():
    for case in cases():
        tasks, _, results = run_all(*case)

        for name, (schedule, penalty, _, _) in results.items():
            assert penalty == evaluate_schedule(schedule, tasks), (case, name)


def test_astar_is_never_worse_than_greedy():
    for case in cases():
        _, _, results = run_all(*case)

        assert results["astar"][1] <= results["greedy"][1], case


def test_nothing_beats_a_proven_astar_optimum():
    proven = 0

    for case in cases():
        _, _, results = run_all(*case)
        _, optimum, _, timed_out = results["astar"]

        if timed_out:
            continue

        proven += 1

        # Beam widths are only compared with the optimum, not with each
        # other: a wider beam is not guaranteed to find a cheaper schedule
        for name, (_, penalty, _, _) in results.items():
            assert penalty >= optimum, (case, name)

    assert proven > 0


def test_finished_searches_are_repeatable():
    for case in cases():
        size, index, blocked = case
        tasks = generate_tasks(size, scenario_seed(size, index))
        availability = make_availability(blocked)
        _, _, first = run_all(*case)

        again = astar_search(tasks, availability, time_limit=ASTAR_TIME_LIMIT)

        if not first["astar"][3] and not again.timed_out:
            assert (again.schedule, again.penalty, again.states_expanded) == \
                first["astar"][:3], case

        for width in BEAM_WIDTHS:
            again = beam_search(tasks, availability, width)

            assert (again.schedule, again.penalty, again.states_expanded) == \
                first[f"beam_{width}"][:3], (case, width)

        assert greedy_schedule(tasks, availability) == first["greedy"][0]


# -------------------------------------------------------------------------
# Timeouts
# -------------------------------------------------------------------------

def test_zero_time_limit_returns_a_valid_incumbent():
    for case in cases():
        tasks, availability, results = run_all(*case)

        result = astar_search(tasks, availability, time_limit=0)

        assert_valid_schedule(result.schedule, tasks, availability)
        assert result.penalty == evaluate_schedule(result.schedule, tasks)
        assert result.schedule == results["greedy"][0]
        assert result.states_expanded == 0

        # Optimality may only be claimed without search when greedy already
        # meets the lower bound of the initial state
        if not result.timed_out:
            assert result.penalty <= f_score(create_initial_state(), tasks)


def test_tiny_time_limits_stay_feasible_and_honest():
    for case in cases():
        tasks, availability, results = run_all(*case)
        optimum = results["astar"][1] if not results["astar"][3] else None

        for limit in (1e-5, 1e-4, 1e-3):
            result = astar_search(tasks, availability, time_limit=limit)

            assert_valid_schedule(result.schedule, tasks, availability)
            assert result.penalty == evaluate_schedule(result.schedule, tasks)
            assert result.penalty <= results["greedy"][1]

            if optimum is not None:
                assert result.penalty >= optimum

                if not result.timed_out:
                    assert result.penalty == optimum


# -------------------------------------------------------------------------
# Experiment framework
# -------------------------------------------------------------------------

def test_experiments_find_astar_and_all_five_configurations():
    assert experiments.astar is astar

    names = [name for name, _, _ in experiments.algorithms(BEAM_WIDTHS, include_astar=True)]

    assert names == ALGORITHMS


def test_comparison_has_one_row_per_scenario_and_algorithm():
    rows = smoke_comparison()

    assert len(rows) == len(WORKLOAD_SIZES) * SMOKE_SCENARIOS * len(ALGORITHMS) == 45

    keys = [(row["size"], row["scenario"], row["algorithm"]) for row in rows]

    assert len(set(keys)) == 45
    assert {row["algorithm"] for row in rows} == set(ALGORITHMS)


def test_optimality_gaps_only_against_a_proven_astar():
    rows = smoke_comparison()

    for size in WORKLOAD_SIZES:
        for index in range(SMOKE_SCENARIOS):
            scenario = [row for row in rows
                        if row["size"] == size and row["scenario"] == index]
            reference = next(row for row in scenario if row["algorithm"] == "astar")

            for row in scenario:
                if reference["timed_out"]:
                    assert row["optimal_penalty"] is None
                    assert row["optimality_gap"] is None
                    continue

                optimum = reference["total_penalty"]
                gap = row["total_penalty"] - optimum

                assert row["optimal_penalty"] == optimum
                assert row["optimality_gap"] == gap >= 0

                if optimum > 0:
                    assert row["optimality_gap_pct"] == round(100 * gap / optimum, 2)
                else:
                    assert row["optimality_gap_pct"] is None


def test_comparison_rows_record_the_right_metrics():
    rows = smoke_comparison()
    runners = {name: runner for name, _, runner in
               experiments.algorithms(BEAM_WIDTHS, include_astar=True)}

    for row in rows:
        tasks = generate_tasks(row["size"], row["seed"])
        name = row["algorithm"]

        assert row["seed"] == scenario_seed(row["size"], row["scenario"])
        assert isinstance(row["runtime_s"], float) and row["runtime_s"] >= 0
        assert row["on_time_tasks"] + row["late_tasks"] + row["unfinished_tasks"] \
            == row["size"]

        if name == "greedy":
            assert row["states_expanded"] is None and row["timed_out"] is None
        elif name == "astar":
            assert row["states_expanded"] >= 0 and isinstance(row["timed_out"], bool)
        else:
            assert row["beam_width"] == int(name.split("_")[1])
            assert row["states_expanded"] > 0 and row["timed_out"] is None

        # The algorithms are deterministic, so running one again gives the
        # schedule the row was measured on
        schedule, expanded, timed_out = runners[name](tasks, create_availability())

        if timed_out:
            continue

        assert row["states_expanded"] == expanded

        for field, value in schedule_metrics(schedule, tasks).items():
            assert row[field] == value, (row["size"], row["scenario"], name, field)


def test_summary_matches_the_rows():
    rows = smoke_comparison()
    summary = summarize(rows, ["size", "algorithm"])

    assert len(summary) == len(WORKLOAD_SIZES) * len(ALGORITHMS)

    def mean(values, scale=1):
        values = [value for value in values if value is not None]

        return round(scale * statistics.mean(values), 4) if values else None

    for line in summary:
        group = [row for row in rows
                 if row["size"] == line["size"] and row["algorithm"] == line["algorithm"]]
        gaps = [row["optimality_gap"] for row in group if row["optimality_gap"] is not None]

        assert line["runs"] == SMOKE_SCENARIOS
        assert line["mean_penalty"] == mean(row["total_penalty"] for row in group)
        assert line["mean_runtime_ms"] == mean((row["runtime_s"] for row in group), 1000)
        assert line["mean_on_time_pct"] == mean(row["on_time_pct"] for row in group)
        assert line["mean_unfinished"] == mean(row["unfinished_tasks"] for row in group)
        assert line["mean_states_expanded"] == mean(row["states_expanded"] for row in group)
        assert line["timeouts"] == sum(1 for row in group if row["timed_out"])
        assert line["runs_with_gap"] == len(gaps)
        assert line["mean_optimality_gap"] == (round(statistics.mean(gaps), 4)
                                               if gaps else None)
        assert line["optimal_found"] == (sum(1 for gap in gaps if gap == 0)
                                         if gaps else None)


# -------------------------------------------------------------------------
# Penalty ablations
# -------------------------------------------------------------------------

# Wraps every runner the experiments use so it records the penalty weights
# that were in force while it planned
def run_ablation_with_spy(sizes, count, width):
    seen = []
    original = experiments.algorithms

    def spying_algorithms(widths, include_astar):
        wrapped = []

        for name, beam_width, runner in original(widths, include_astar):
            def spy(tasks, availability, name=name, runner=runner):
                seen.append((name, cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT))
                return runner(tasks, availability)

            wrapped.append((name, beam_width, spy))

        return wrapped

    experiments.algorithms = spying_algorithms

    try:
        rows = ablation_experiment(sizes, count, width, include_astar=True)
    finally:
        experiments.algorithms = original

    return rows, seen


def test_ablation_disables_and_restores_the_weights():
    before = (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT)
    rows, seen = run_ablation_with_spy([5, 8], 2, 10)

    assert (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT) == before
    assert len(rows) == len(seen) == 2 * 2 * len(ABLATIONS) * 2

    expected = {config: (before[0] if preference else 0, before[1] if switching else 0)
                for config, preference, switching in ABLATIONS}

    for row, (name, preference_weight, switching_weight) in zip(rows, seen):
        assert row["algorithm"] == name
        assert (preference_weight, switching_weight) == expected[row["config"]]


def test_ablated_plans_are_scored_with_the_full_objective():
    rows, _ = run_ablation_with_spy([5, 8], 2, 10)
    flags = {config: (preference, switching) for config, preference, switching in ABLATIONS}
    runners = {name: runner for name, _, runner in
               experiments.algorithms([10], include_astar=True)}

    for row in rows:
        tasks = generate_tasks(row["size"], row["seed"])
        preference, switching = flags[row["config"]]

        with penalty_weights(preference, switching):
            schedule, _, timed_out = runners[row["algorithm"]](tasks, create_availability())
            planned = evaluate_schedule(schedule, tasks)

        if timed_out:
            continue

        assert row["planned_penalty"] == planned
        assert row["total_penalty"] == evaluate_schedule(schedule, tasks)
        assert row["planned_penalty"] <= row["total_penalty"]

        if row["config"] == "full":
            assert row["planned_penalty"] == row["total_penalty"]


def test_full_objective_astar_is_best_under_the_full_objective():
    rows, _ = run_ablation_with_spy([5, 8], 2, 10)
    astar_rows = [row for row in rows if row["algorithm"] == "astar"]

    for row in astar_rows:
        full = next(other for other in astar_rows
                    if other["seed"] == row["seed"] and other["config"] == "full")

        if not full["timed_out"]:
            assert full["total_penalty"] <= row["total_penalty"]


# -------------------------------------------------------------------------
# Visualization
# -------------------------------------------------------------------------

def test_graphs_and_schedule_comparison_with_astar():
    if not HAS_MATPLOTLIB:
        print("skipped: matplotlib is not installed")
        return

    from visualize import make_graphs, show_scenario

    with tempfile.TemporaryDirectory() as folder:
        write_csv(smoke_comparison(), os.path.join(folder, "comparison.csv"))
        write_csv(ablation_experiment([5], 2, 10, include_astar=True),
                  os.path.join(folder, "ablation.csv"))

        figures = os.path.join(folder, "figures")
        make_graphs(folder, figures)
        show_scenario(12, 1, figures)

        expected = ["penalty_comparison.png", "runtime_comparison.png",
                    "task_completion.png", "beam_width_comparison.png",
                    "ablation_astar.png", "ablation_beam_10.png",
                    "schedules_12_tasks_seed_12001.png"]

        for name in expected:
            assert os.path.getsize(os.path.join(figures, name)) > 0, name


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
