import heapq
import itertools
from types import SimpleNamespace

import cost
import experiments
import astar
from models import Task
from environment import (
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_availability,
    create_schedule,
    can_schedule,
    place_task
)
from generator import generate_tasks
from greedy import greedy_schedule
from cost import evaluate_schedule, task_slots, unfinished_penalty
from search import State, create_initial_state, create_partial_state, get_successors, is_goal
from experiments import penalty_weights, comparison_experiment, ablation_experiment
from astar import (
    AStarResult,
    astar_search,
    equivalence_key,
    queue_entry,
    is_new_or_cheaper
)

EMPTY = (None,) * TOTAL_SLOTS


# Checks the schedule only contains legal, non duplicated placements
def assert_valid_schedule(schedule, tasks, availability):
    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)

    assert isinstance(schedule, list)
    assert len(schedule) == TOTAL_SLOTS

    for task_id, slots in occupied.items():
        assert task_id in by_id

        task = by_id[task_id]

        # Placed once, in one piece, inside one day and only on free slots
        assert slots == list(range(slots[0], slots[0] + task.duration))
        assert slots[0] // SLOTS_PER_DAY == slots[-1] // SLOTS_PER_DAY

        for slot in slots:
            assert availability[slot]


def greedy_penalty(tasks, availability):
    return evaluate_schedule(greedy_schedule(tasks, availability), tasks)


# Exhaustive oracle, independent of search.py: tries every start slot (or
# leaving it out) for every task, and scores each legal schedule with
# evaluate_schedule. Only usable for a handful of tasks.
def brute_force_penalty(tasks, availability):
    best = None

    def place(index, schedule):
        nonlocal best

        if index == len(tasks):
            penalty = evaluate_schedule(schedule, tasks)

            if best is None or penalty < best:
                best = penalty

            return

        task = tasks[index]

        # Leave this task unfinished
        place(index + 1, schedule)

        for start in range(TOTAL_SLOTS):
            if can_schedule(task, start, schedule, availability):
                placed = list(schedule)
                place_task(task, start, placed, availability)
                place(index + 1, placed)

    place(0, create_schedule())

    return best


# Replaces astar's clock with one that stands still for the first
# `expire_on` readings (the first is the start time) and then jumps far past
# any time limit. Restored afterwards.
def run_with_clock(expire_on, function):
    readings = itertools.count(1)

    def perf_counter():
        return 0.0 if next(readings) <= expire_on else 1000.0

    saved = astar.time
    astar.time = SimpleNamespace(perf_counter=perf_counter)

    try:
        return function()
    finally:
        astar.time = saved


# -------------------------------------------------------------------------
# Result interface
# -------------------------------------------------------------------------

def test_returns_an_astar_result():
    tasks = generate_tasks(5, 1)
    availability = create_availability()

    result = astar_search(tasks, availability)

    assert isinstance(result, AStarResult)
    assert isinstance(result.schedule, list)
    assert isinstance(result.penalty, int)
    assert isinstance(result.states_expanded, int)
    assert result.timed_out is False
    assert_valid_schedule(result.schedule, tasks, availability)


def test_empty_workload():
    result = astar_search([], create_availability())

    assert result.schedule == [None] * TOTAL_SLOTS
    assert result.penalty == 0
    assert result.timed_out is False
    # Greedy is already as good as the lower bound, so nothing is expanded
    assert result.states_expanded == 0


def test_single_task_with_no_penalty():
    tasks = [Task(0, 2, 20, 3, "math", "early")]

    result = astar_search(tasks, create_availability())

    assert result.penalty == 0
    assert result.timed_out is False
    assert result.schedule[:2] == [0, 0]


def test_single_task_that_cannot_fit():
    tasks = [Task(0, 2, 20, 4, "math", "early")]

    result = astar_search(tasks, [False] * TOTAL_SLOTS)

    assert result.schedule == [None] * TOTAL_SLOTS
    assert result.penalty == unfinished_penalty(tasks[0])
    assert result.timed_out is False


# -------------------------------------------------------------------------
# Hand calculated optima
# -------------------------------------------------------------------------

def test_three_slot_late_task_pays_one_preference_slot():
    # Any 3 slot block in a 4 slot day covers at least one early slot.
    # Starting at slot 1 covers slots 1, 2, 3: only slot 1 is early.
    tasks = [Task(0, 3, 20, 2, "reading", "late")]

    result = astar_search(tasks, create_availability())

    assert result.penalty == 1
    assert task_slots(result.schedule)[0][0] % SLOTS_PER_DAY == 1


def test_forced_switch_costs_one():
    # Both tasks have to finish on day 0, one early and one late, so they end
    # up next to each other: one category switch, nothing else.
    tasks = [
        Task(0, 2, 2, 3, "math", "early"),
        Task(1, 2, 4, 3, "coding", "late")
    ]

    result = astar_search(tasks, create_availability())

    assert result.penalty == 1
    assert result.schedule[:4] == [0, 0, 1, 1]


def test_same_category_neighbours_cost_nothing():
    tasks = [
        Task(0, 2, 2, 3, "math", "early"),
        Task(1, 2, 4, 3, "math", "late")
    ]

    assert astar_search(tasks, create_availability()).penalty == 0


def test_lateness_is_cheaper_than_leaving_a_task_out():
    # Slots 0 to 3 are blocked, so the task finishes at slot 5 at the
    # earliest, 2 slots late: 2 * 2 * 2 = 8, which beats the unfinished
    # penalty of 6 * 2 = 12. Slot 4 is early, so no preference penalty.
    tasks = [Task(0, 1, 3, 2, "math", "early")]
    availability = create_availability()

    for slot in range(4):
        availability[slot] = False

    result = astar_search(tasks, availability)

    assert result.penalty == 8
    assert result.schedule[4] == 0


# -------------------------------------------------------------------------
# Optimality
# -------------------------------------------------------------------------

def test_matches_brute_force_on_generated_tasks():
    availability = create_availability()

    for seed in range(8):
        tasks = generate_tasks(3, 300 + seed)
        result = astar_search(tasks, availability)

        assert result.timed_out is False
        assert result.penalty == brute_force_penalty(tasks, availability)


def test_matches_brute_force_with_blocked_slots():
    availability = create_availability()

    for slot in (1, 2, 5, 10, 11, 12, 17):
        availability[slot] = False

    for seed in range(6):
        tasks = generate_tasks(4, 400 + seed)
        result = astar_search(tasks, availability)

        assert result.timed_out is False
        assert_valid_schedule(result.schedule, tasks, availability)
        assert result.penalty == brute_force_penalty(tasks, availability)


def test_beats_greedy_when_the_earliest_deadline_is_the_wrong_choice():
    # Only slot 0 is free. Greedy takes the earliest deadline (task 0) and
    # leaves the priority 5 task out: 6 * 5 = 30. The optimum leaves out the
    # priority 1 task instead: 6 * 1 = 6.
    tasks = [
        Task(0, 1, 1, 1, "math", "early"),
        Task(1, 1, 2, 5, "math", "early")
    ]
    availability = [False] * TOTAL_SLOTS
    availability[0] = True

    result = astar_search(tasks, availability)

    assert greedy_penalty(tasks, availability) == 30
    assert result.penalty == 6
    assert result.schedule[0] == 1
    assert result.timed_out is False


def test_never_worse_than_greedy():
    availability = create_availability()

    for size in (5, 8, 12):
        for seed in range(5):
            tasks = generate_tasks(size, seed)
            result = astar_search(tasks, availability)

            assert result.penalty <= greedy_penalty(tasks, availability)


def test_penalty_matches_evaluate_schedule():
    availability = create_availability()

    for size in (5, 8, 12):
        for seed in range(5):
            tasks = generate_tasks(size, seed)
            result = astar_search(tasks, availability)

            assert result.penalty == evaluate_schedule(result.schedule, tasks)
            assert_valid_schedule(result.schedule, tasks, availability)


# -------------------------------------------------------------------------
# Duplicate states
# -------------------------------------------------------------------------

def test_equivalence_key_ignores_the_schedule():
    first = State(2, frozenset({0, 1}), (0, 1) + EMPTY[2:], "math", 4)
    second = State(2, frozenset({0, 1}), (1, 0) + EMPTY[2:], "math", 7)

    assert equivalence_key(first) == equivalence_key(second) == \
        (2, frozenset({0, 1}), "math")


def test_equal_or_worse_duplicates_are_discarded_and_cheaper_ones_kept():
    best_g = {}
    expensive = State(2, frozenset({0, 1}), (0, 1) + EMPTY[2:], "math", 5)
    same = State(2, frozenset({0, 1}), (1, 0) + EMPTY[2:], "math", 5)
    cheaper = State(2, frozenset({0, 1}), (1, 0) + EMPTY[2:], "math", 3)

    assert is_new_or_cheaper(expensive, best_g)
    best_g[equivalence_key(expensive)] = expensive.g

    assert not is_new_or_cheaper(same, best_g)
    assert is_new_or_cheaper(cheaper, best_g)
    best_g[equivalence_key(cheaper)] = cheaper.g

    assert not is_new_or_cheaper(expensive, best_g)


def test_different_orders_reach_the_same_key_at_different_costs():
    # Placing 0 then 1, or 1 then 0, reaches slot 2 with both done and a math
    # neighbour, but at different lateness: the cheaper order wins.
    tasks = [
        Task(0, 1, 1, 3, "math", "early"),
        Task(1, 1, 1, 1, "math", "early")
    ]
    availability = create_availability()
    initial = create_initial_state()

    ends = []

    for first in get_successors(initial, tasks, availability):
        if not first.completed:
            continue

        for second in get_successors(first, tasks, availability):
            if len(second.completed) == 2:
                ends.append(second)

    assert len(ends) == 2
    assert equivalence_key(ends[0]) == equivalence_key(ends[1])
    assert ends[0].g != ends[1].g

    result = astar_search(tasks, availability)

    # Task 0 first: task 1 is one slot late, 2 * 1 * 1 = 2
    assert result.penalty == 2
    assert result.schedule[:2] == [0, 1]


# Every key the search space can reach from the initial state
def reachable_keys(tasks, availability):
    seen = set()
    stack = [create_initial_state()]

    while stack:
        state = stack.pop()
        key = equivalence_key(state)

        if key in seen or is_goal(state):
            continue

        seen.add(key)
        stack.extend(get_successors(state, tasks, availability))

    return seen


def test_duplicates_are_not_expanded_again():
    availability = create_availability()

    for seed in range(5):
        tasks = generate_tasks(5, 500 + seed)
        result = astar_search(tasks, availability)

        # The heuristic is consistent, so every key is expanded at most once
        assert result.states_expanded <= len(reachable_keys(tasks, availability))


# -------------------------------------------------------------------------
# Priority queue
# -------------------------------------------------------------------------

def test_queue_ties_prefer_more_tasks_then_lower_g_then_insertion_order():
    tasks = [Task(task_id, 1, 20, 1, "math", "early") for task_id in range(3)]

    # All of these have f = g, since every task can still finish on time
    one_task = State(1, frozenset({0}), (0,) + EMPTY[1:], "math", 2)
    two_tasks = State(4, frozenset({0, 1}), EMPTY, None, 2)
    two_tasks_lower_g = State(6, frozenset({0, 2}), EMPTY, None, 1)
    two_tasks_lower_g_copy = State(6, frozenset({0, 2}), EMPTY, None, 1)

    frontier = []

    for counter, state in enumerate([one_task, two_tasks, two_tasks_lower_g_copy,
                                     two_tasks_lower_g]):
        heapq.heappush(frontier, queue_entry(state, tasks, counter))

    order = [heapq.heappop(frontier)[3] for _ in range(4)]

    # f = 2 for the first two, f = 1 for the lower g ones. Lower f wins, then
    # insertion order between identical states, then more tasks over fewer.
    assert order == [2, 3, 1, 0]


def test_queue_ties_on_f_and_tasks_prefer_lower_g():
    tasks = [
        Task(0, 1, 20, 1, "math", "early"),
        Task(1, 1, 1, 1, "math", "early")
    ]

    # Task 1 is one slot late from slot 1 (h = 2) and on time from slot 0
    # (h = 0), so both states have f = 4 and one completed task
    lower_g = State(1, frozenset({0}), (0,) + EMPTY[1:], "math", 2)
    higher_g = State(0, frozenset({0}), EMPTY, None, 4)

    first = queue_entry(higher_g, tasks, 0)
    second = queue_entry(lower_g, tasks, 1)

    assert first[:2] == second[:2] == (4, -1)
    assert second < first


def test_identical_priorities_never_compare_states():
    tasks = [Task(0, 1, 20, 1, "math", "early")]
    state = create_initial_state()
    frontier = []

    # Without the counter, heapq would compare State objects and fail
    for counter in range(10):
        heapq.heappush(frontier, queue_entry(state, tasks, counter))

    assert [heapq.heappop(frontier)[3] for _ in range(10)] == list(range(10))


def test_same_input_gives_the_same_result():
    tasks = generate_tasks(12, 8)

    first = astar_search(tasks, create_availability())
    second = astar_search(tasks, create_availability())

    assert first == second


# -------------------------------------------------------------------------
# Constraints
# -------------------------------------------------------------------------

def test_blocked_slots_are_respected():
    tasks = generate_tasks(8, 5)
    availability = create_availability()
    blocked = (0, 1, 6, 7, 9, 13)

    for slot in blocked:
        availability[slot] = False

    result = astar_search(tasks, availability)

    assert result.timed_out is False
    assert_valid_schedule(result.schedule, tasks, availability)

    for slot in blocked:
        assert result.schedule[slot] is None


def test_tasks_never_cross_the_night():
    # Only slots 3 and 4 are free: the end of day 0 and the start of day 1.
    # The two slot task would have to cross the night, so it is left out.
    tasks = [Task(0, 2, 20, 2, "math", "early")]
    availability = [False] * TOTAL_SLOTS
    availability[3] = availability[4] = True

    result = astar_search(tasks, availability)

    assert result.schedule == [None] * TOTAL_SLOTS
    assert result.penalty == unfinished_penalty(tasks[0])


def test_no_switching_penalty_across_the_night():
    # A late math task ends day 0 and an early coding task starts day 1.
    # They sit in neighbouring slots but on different days, so no switch.
    tasks = [
        Task(0, 1, 4, 3, "math", "late"),
        Task(1, 1, 5, 3, "coding", "early")
    ]
    availability = [False] * TOTAL_SLOTS
    availability[3] = availability[4] = True

    result = astar_search(tasks, availability)

    assert result.penalty == 0
    assert result.schedule[3:5] == [0, 1]


def test_overloaded_workload_leaves_the_cheapest_tasks_unfinished():
    # Only day 0 is free and every task takes 3 slots, so one task fits.
    # The highest priority one should be the one scheduled.
    tasks = [
        Task(0, 3, 20, 1, "math", "late"),
        Task(1, 3, 20, 5, "coding", "late"),
        Task(2, 3, 20, 2, "reading", "late"),
        Task(3, 3, 20, 3, "math", "late")
    ]
    availability = [False] * TOTAL_SLOTS

    for slot in range(SLOTS_PER_DAY):
        availability[slot] = True

    result = astar_search(tasks, availability)

    assert set(task_slots(result.schedule)) == {1}
    # Unfinished: 6 * (1 + 2 + 3) = 36, plus one early slot for task 1
    assert result.penalty == 37
    assert result.penalty == brute_force_penalty(tasks, availability)


def test_large_generated_workload_has_unfinished_tasks():
    tasks = generate_tasks(12, 3)
    availability = create_availability()

    for slot in range(0, TOTAL_SLOTS, 2):
        availability[slot] = False

    result = astar_search(tasks, availability)
    scheduled = set(task_slots(result.schedule))

    assert len(scheduled) < len(tasks)
    assert_valid_schedule(result.schedule, tasks, availability)
    assert result.penalty == evaluate_schedule(result.schedule, tasks)
    assert result.penalty <= greedy_penalty(tasks, availability)


def test_inputs_are_not_modified():
    tasks = generate_tasks(8, 7)
    availability = create_availability()
    availability[3] = False

    tasks_before = list(tasks)
    availability_before = list(availability)

    astar_search(tasks, availability)
    astar_search(tasks, availability, time_limit=0)

    assert tasks == tasks_before
    assert availability == availability_before


# -------------------------------------------------------------------------
# Time limit
# -------------------------------------------------------------------------

def test_negative_time_limit_is_rejected():
    try:
        astar_search(generate_tasks(3, 0), create_availability(), time_limit=-1)
        assert False, "a negative time limit should be rejected"
    except ValueError:
        pass


def test_zero_time_limit_returns_the_greedy_incumbent():
    tasks = generate_tasks(12, 0)
    availability = create_availability()

    result = astar_search(tasks, availability, time_limit=0)

    assert result.timed_out is True
    assert result.states_expanded == 0
    assert result.schedule == greedy_schedule(tasks, availability)
    assert result.penalty == evaluate_schedule(result.schedule, tasks)
    assert_valid_schedule(result.schedule, tasks, availability)


def test_zero_time_limit_still_reports_a_trivial_proof():
    # With no tasks, greedy already meets the lower bound of 0 before any
    # search, so optimality is established even with no time at all
    result = astar_search([], create_availability(), time_limit=0)

    assert result.timed_out is False
    assert result.penalty == 0


def test_interrupted_search_never_claims_optimality_wrongly():
    tasks = generate_tasks(5, 1)
    availability = create_availability()
    optimum = astar_search(tasks, availability).penalty
    greedy = greedy_penalty(tasks, availability)

    assert optimum < greedy

    improved_before_timeout = False
    expire_on = 1

    # Expire the clock at every reading in turn, including readings part way
    # through the successors of an expansion, until the search can finish
    while True:
        result = run_with_clock(expire_on,
                                lambda: astar_search(tasks, availability, time_limit=10))

        assert_valid_schedule(result.schedule, tasks, availability)
        assert result.penalty == evaluate_schedule(result.schedule, tasks)
        assert optimum <= result.penalty <= greedy

        if not result.timed_out:
            break

        if result.penalty < greedy:
            improved_before_timeout = True

        expire_on += 1

    # The first run allowed to finish is the full, optimal one
    assert expire_on > 1
    assert result.penalty == optimum
    assert result == astar_search(tasks, availability)

    # A timed out run still keeps the better schedules it had found
    assert improved_before_timeout


def test_finished_search_reports_no_timeout():
    for size in (5, 8):
        result = astar_search(generate_tasks(size, 2), create_availability(), time_limit=60)

        assert result.timed_out is False


# -------------------------------------------------------------------------
# Experiments
# -------------------------------------------------------------------------

def test_experiments_use_the_real_astar():
    assert experiments.astar is astar

    tasks = generate_tasks(5, 3)
    schedule, states_expanded, timed_out = experiments.run_astar(tasks, create_availability())

    assert isinstance(schedule, list) and len(schedule) == TOTAL_SLOTS
    assert states_expanded > 0
    assert timed_out is False


def test_comparison_with_astar_has_no_negative_gaps():
    rows = comparison_experiment([5], 3, [10], include_astar=True)

    assert {row["algorithm"] for row in rows} == {"greedy", "astar", "beam_10"}

    for row in rows:
        assert row["optimality_gap"] >= 0

        if row["algorithm"] == "astar":
            assert row["optimality_gap"] == 0
            assert row["timed_out"] is False


def test_ablations_are_optimal_under_their_own_weights():
    availability = create_availability()

    for preference, switching in [(False, True), (True, False), (False, False)]:
        for seed in range(3):
            tasks = generate_tasks(3, 600 + seed)

            with penalty_weights(preference, switching):
                result = astar_search(tasks, availability)

                assert result.timed_out is False
                assert result.penalty == evaluate_schedule(result.schedule, tasks)
                assert result.penalty == brute_force_penalty(tasks, availability)


def test_switching_ablation_removes_the_forced_switch():
    tasks = [
        Task(0, 2, 2, 3, "math", "early"),
        Task(1, 2, 4, 3, "coding", "late")
    ]

    with penalty_weights(switching=False):
        assert astar_search(tasks, create_availability()).penalty == 0

    assert astar_search(tasks, create_availability()).penalty == 1


def test_ablation_experiment_runs_with_astar():
    before = (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT)
    rows = ablation_experiment([5], 1, 10, include_astar=True)

    assert (cost.PREFERENCE_WEIGHT, cost.SWITCHING_WEIGHT) == before
    assert {row["algorithm"] for row in rows} == {"astar", "beam_10"}

    for row in rows:
        if row["algorithm"] == "astar":
            assert row["timed_out"] is False
            assert row["planned_penalty"] <= row["total_penalty"]


# -------------------------------------------------------------------------
# Starting from a partial state (adaptive rescheduling)
# -------------------------------------------------------------------------

def test_explicit_initial_state_matches_the_default():
    for seed in range(5):
        tasks = generate_tasks(8, seed)
        availability = create_availability()

        explicit = astar_search(tasks, availability, initial_state=create_initial_state())
        default = astar_search(tasks, availability)

        assert (explicit.schedule, explicit.penalty, explicit.states_expanded) == \
            (default.schedule, default.penalty, default.states_expanded)


def test_partial_state_penalty_covers_past_and_future():
    tasks = generate_tasks(8, 13)
    availability = create_availability()
    original = greedy_schedule(tasks, availability)
    state = create_partial_state(original, tasks, 8)

    result = astar_search(tasks, availability, initial_state=state)

    assert result.timed_out is False
    assert result.schedule[:8] == original[:8]
    assert result.penalty == evaluate_schedule(result.schedule, tasks)
    assert result.penalty >= state.g
    assert result.penalty <= evaluate_schedule(greedy_schedule(tasks, availability, state),
                                               tasks)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
