import csv
import os
import random
import tempfile
from types import SimpleNamespace

import cost
import experiments
from models import Task
from environment import TOTAL_SLOTS, create_availability, place_task, create_schedule
from generator import generate_tasks
from greedy import greedy_schedule
from cost import evaluate_schedule
from search import create_initial_state, get_successors
from beam import beam_search
from experiments import (
    ABLATIONS,
    scenario_seed,
    schedule_metrics,
    add_optimality_gaps,
    penalty_weights,
    comparison_experiment,
    ablation_experiment,
    summarize,
    write_csv
)

PARTS = ["lateness_penalty", "unfinished_penalty", "preference_penalty", "switching_penalty"]


# A random legal schedule, to check the metrics on more than search output
def random_schedule(tasks, rng):
    schedule = create_schedule()
    availability = create_availability()

    for task in tasks:
        start = rng.randrange(TOTAL_SLOTS)
        place_task(task, start, schedule, availability)

    return schedule


# Stand-in for astar.py that returns beam search with an unlimited width,
# which is exact, so the adapter and the gap logic can be tested now
class FakeAstar:
    def __init__(self, timed_out=False):
        self.timed_out = timed_out

    def astar_search(self, tasks, availability, time_limit):
        result = beam_search(tasks, availability, 10 ** 6)

        return SimpleNamespace(schedule=tuple(result.schedule),
                               states_expanded=result.states_expanded,
                               timed_out=self.timed_out)


def with_fake_astar(fake, function):
    saved = experiments.astar
    experiments.astar = fake

    try:
        return function()
    finally:
        experiments.astar = saved


# -------------------------------------------------------------------------
# Scenarios
# -------------------------------------------------------------------------

def test_scenario_seeds_never_repeat():
    seeds = [scenario_seed(size, index) for size in (5, 8, 12) for index in range(30)]

    assert len(seeds) == len(set(seeds))


# -------------------------------------------------------------------------
# Metrics
# -------------------------------------------------------------------------

def test_penalty_parts_add_up_to_the_total():
    rng = random.Random(0)

    for seed in range(20):
        tasks = generate_tasks(8, seed)

        for schedule in (greedy_schedule(tasks, create_availability()),
                         beam_search(tasks, create_availability()).schedule,
                         random_schedule(tasks, rng)):
            metrics = schedule_metrics(schedule, tasks)

            assert metrics["total_penalty"] == evaluate_schedule(schedule, tasks)
            assert sum(metrics[part] for part in PARTS) == metrics["total_penalty"]
            assert metrics["on_time_tasks"] + metrics["late_tasks"] \
                + metrics["unfinished_tasks"] == len(tasks)


def test_finishing_at_the_deadline_is_on_time():
    on_time = Task(0, 2, 2, 1, "math", "early")
    late = Task(1, 1, 2, 1, "math", "late")

    schedule = [None] * TOTAL_SLOTS
    schedule[0] = schedule[1] = 0      # finishes at 2, deadline 2
    schedule[2] = 1                    # finishes at 3, deadline 2

    metrics = schedule_metrics(schedule, [on_time, late])

    assert metrics["on_time_tasks"] == 1
    assert metrics["late_tasks"] == 1
    assert metrics["on_time_pct"] == 50.0


def test_unfinished_tasks_are_not_on_time():
    tasks = [Task(0, 1, 5, 1, "math", "early"), Task(1, 1, 5, 1, "math", "early")]

    schedule = [None] * TOTAL_SLOTS
    schedule[0] = 0

    metrics = schedule_metrics(schedule, tasks)

    assert metrics["unfinished_tasks"] == 1
    assert metrics["on_time_pct"] == 50.0


def test_violations_and_switches_are_counted():
    tasks = [
        Task(0, 2, 20, 1, "math", "late"),       # slots 0 and 1 are both early
        Task(1, 1, 20, 1, "coding", "early"),    # slot 2 is late
        Task(2, 1, 20, 1, "math", "late")        # slot 3 is late, so no violation
    ]

    schedule = [0, 0, 1, 2] + [None] * (TOTAL_SLOTS - 4)
    metrics = schedule_metrics(schedule, tasks)

    assert metrics["preference_violations"] == 3
    assert metrics["category_switches"] == 2   # math -> coding -> math


def test_no_tasks_is_fully_on_time():
    metrics = schedule_metrics([None] * TOTAL_SLOTS, [])

    assert metrics["total_penalty"] == 0
    assert metrics["on_time_pct"] == 100.0


# -------------------------------------------------------------------------
# Optimality gaps
# -------------------------------------------------------------------------

def gap_rows(astar_penalty, timed_out):
    return [
        {"size": 5, "seed": 0, "algorithm": "greedy", "total_penalty": 12, "timed_out": None},
        {"size": 5, "seed": 0, "algorithm": "astar", "total_penalty": astar_penalty,
         "timed_out": timed_out},
        {"size": 5, "seed": 0, "algorithm": "beam_10", "total_penalty": 8, "timed_out": None}
    ]


def test_gaps_are_measured_against_a_finished_astar():
    rows = gap_rows(8, False)
    add_optimality_gaps(rows)

    assert [row["optimality_gap"] for row in rows] == [4, 0, 0]
    assert rows[0]["optimality_gap_pct"] == 50.0


def test_no_gaps_when_astar_timed_out():
    rows = gap_rows(8, True)
    add_optimality_gaps(rows)

    assert all(row["optimality_gap"] is None for row in rows)


def test_no_percentage_gap_when_the_optimum_is_zero():
    rows = gap_rows(0, False)
    add_optimality_gaps(rows)

    assert rows[0]["optimality_gap"] == 12
    assert rows[0]["optimality_gap_pct"] is None


# -------------------------------------------------------------------------
# Penalty ablation
# -------------------------------------------------------------------------

def test_turning_off_preference_changes_the_search_costs():
    tasks = [Task(0, 2, 20, 1, "math", "late")]
    state = create_initial_state()

    # Placing a late task at slot 0 breaks its preference on both slots
    full = [s for s in get_successors(state, tasks, create_availability()) if s.completed]

    with penalty_weights(preference=False):
        ablated = [s for s in get_successors(state, tasks, create_availability()) if s.completed]

    assert full[0].g == 2
    assert ablated[0].g == 0


def test_turning_off_switching_changes_the_evaluation():
    tasks = [Task(0, 1, 20, 1, "math", "early"), Task(1, 1, 20, 1, "coding", "early")]
    schedule = [0, 1] + [None] * (TOTAL_SLOTS - 2)

    full = evaluate_schedule(schedule, tasks)

    with penalty_weights(switching=False):
        ablated = evaluate_schedule(schedule, tasks)

    assert full - ablated == 1


def test_weights_are_restored_even_after_an_error():
    before = (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT)

    try:
        with penalty_weights(False, False):
            assert (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT) == (0, 0)
            raise RuntimeError("boom")
    except RuntimeError:
        pass

    assert (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT) == before


def test_ablation_rows_are_scored_with_the_full_objective():
    before = (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT)
    rows = ablation_experiment([5], 2, 10, include_astar=False)

    assert (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT) == before
    assert len(rows) == 2 * len(ABLATIONS)
    assert {row["algorithm"] for row in rows} == {"beam_10"}

    for row in rows:
        # Switching penalties off can only make the planned score cheaper
        assert row["planned_penalty"] <= row["total_penalty"]

        if row["config"] == "full":
            assert row["planned_penalty"] == row["total_penalty"]


# -------------------------------------------------------------------------
# Comparison
# -------------------------------------------------------------------------

def test_comparison_without_astar():
    rows = comparison_experiment([5, 8], 3, [10, 20], include_astar=False)

    assert len(rows) == 2 * 3 * 3
    assert {row["algorithm"] for row in rows} == {"greedy", "beam_10", "beam_20"}
    assert all(row["optimality_gap"] is None for row in rows)
    assert all(row["states_expanded"] is None for row in rows if row["algorithm"] == "greedy")


def test_comparison_with_a_finished_astar():
    rows = with_fake_astar(FakeAstar(),
                           lambda: comparison_experiment([5], 3, [10], include_astar=True))

    assert {row["algorithm"] for row in rows} == {"greedy", "astar", "beam_10"}

    for row in rows:
        assert row["optimality_gap"] >= 0

        if row["algorithm"] == "astar":
            assert row["optimality_gap"] == 0
            assert row["timed_out"] is False


def test_comparison_with_a_timed_out_astar():
    rows = with_fake_astar(FakeAstar(timed_out=True),
                           lambda: comparison_experiment([5], 2, [10], include_astar=True))

    assert all(row["optimality_gap"] is None for row in rows)


def test_missing_astar_is_skipped():
    rows = with_fake_astar(None,
                           lambda: comparison_experiment([5], 1, [10], include_astar=True))

    assert {row["algorithm"] for row in rows} == {"greedy", "beam_10"}


# -------------------------------------------------------------------------
# Summaries and CSV
# -------------------------------------------------------------------------

def test_summary_groups_and_counts():
    rows = with_fake_astar(FakeAstar(),
                           lambda: comparison_experiment([5], 4, [10], include_astar=True))
    summary = summarize(rows, ["size", "algorithm"])

    assert len(summary) == 3

    for line in summary:
        assert line["runs"] == 4
        assert line["runs_with_gap"] == 4

    astar_line = next(line for line in summary if line["algorithm"] == "astar")

    assert astar_line["optimal_found"] == 4
    assert astar_line["timeouts"] == 0


def test_csv_round_trip():
    rows = comparison_experiment([5], 2, [10], include_astar=False)

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "rows.csv")
        write_csv(rows, path)

        with open(path, newline="") as file:
            read_back = list(csv.DictReader(file))

    assert len(read_back) == len(rows)
    assert list(read_back[0]) == list(rows[0])
    assert read_back[0]["optimality_gap"] == ""
    assert int(read_back[0]["total_penalty"]) == rows[0]["total_penalty"]


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
