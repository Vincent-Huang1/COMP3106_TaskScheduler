import os
import tempfile
from dataclasses import FrozenInstanceError

import cost
from models import Task
from environment import (
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_availability,
    validate_schedule
)
from generator import generate_tasks
from cost import evaluate_schedule, task_slots, unfinished_penalty
from search import (
    State,
    create_initial_state,
    create_partial_state,
    get_successors,
    is_goal
)
from greedy import greedy_schedule
from astar import astar_search
from beam import BEAM_WIDTHS, beam_search
from experiments import (
    scenario_seed,
    interruption_seed,
    penalty_weights,
    rescheduling_experiment,
    summarize_rescheduling,
    write_csv
)
from reschedule import (
    REPLAN_SLOT,
    INTERRUPTED_SLOTS,
    RescheduleResult,
    apply_interruption,
    introduce_interruption,
    reschedule
)
from test_beam import assert_valid_schedule

try:
    import matplotlib
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

EMPTY = [None] * TOTAL_SLOTS
ALGORITHMS = ["greedy", "astar", "beam"]


def schedule_with(placements):
    schedule = list(EMPTY)

    for task_id, slots in placements.items():
        for slot in slots:
            schedule[slot] = task_id

    return schedule


# Exact optimum from any state, by dynamic programming over the shared
# successor function on the (slot, completed, adjacent category) key
def optimal_from(state, tasks, availability):
    memo = {}

    def best_remaining(state):
        if is_goal(state):
            return 0

        key = (state.slot, state.completed, state.last_category)

        if key not in memo:
            memo[key] = min(successor.g - state.g + best_remaining(successor)
                            for successor in get_successors(state, tasks, availability))

        return memo[key]

    return state.g + best_remaining(state)


def run(algorithm, tasks, availability, initial_state=None, **options):
    if algorithm == "greedy":
        schedule = greedy_schedule(tasks, availability, initial_state)
        return schedule, evaluate_schedule(schedule, tasks)

    if algorithm == "astar":
        found = astar_search(tasks, availability, initial_state=initial_state, **options)
    else:
        found = beam_search(tasks, availability, initial_state=initial_state, **options)

    return found.schedule, found.penalty


# Seeded scenarios: (tasks, original availability, blocked slots)
def scenarios(sizes=(5, 8, 12), count=2):
    for size in sizes:
        for index in range(count):
            tasks = generate_tasks(size, scenario_seed(size, index))
            availability = create_availability()
            _, blocked = introduce_interruption(availability, REPLAN_SLOT,
                                                interruption_seed(size, index))
            yield tasks, availability, blocked


# A small week used by several tests. Before replanning at slot 8:
#   task 0 is done on day 1, slots 2, 3 and all of day 2 were left empty.
# After: task 1 (slots 8, 9) and task 2 (slot 15) are planned, task 3 is not.
HAND_TASKS = [
    Task(0, 2, 4, 2, "math", "early"),
    Task(1, 2, 12, 3, "coding", "early"),
    Task(2, 1, 20, 1, "reading", "late"),
    Task(3, 1, 20, 1, "math", "late")
]
HAND_SCHEDULE = schedule_with({0: [0, 1], 1: [8, 9], 2: [15]})


# -------------------------------------------------------------------------
# Partial initial state
# -------------------------------------------------------------------------

def test_partial_state_keeps_the_past_and_clears_the_future():
    tasks = generate_tasks(12, 3)
    original = astar_search(tasks, create_availability()).schedule

    for slot in range(0, TOTAL_SLOTS + 1, SLOTS_PER_DAY):
        state = create_partial_state(original, tasks, slot)

        assert isinstance(state, State)
        assert state.slot == slot
        assert state.last_category is None
        assert list(state.schedule[:slot]) == original[:slot]
        assert list(state.schedule[slot:]) == [None] * (TOTAL_SLOTS - slot)
        assert isinstance(state.completed, frozenset)
        assert state.completed == {task_id for task_id in original[:slot]
                                   if task_id is not None}


def test_partial_state_is_immutable_and_independent_of_the_input():
    original = list(HAND_SCHEDULE)
    state = create_partial_state(original, HAND_TASKS, 8)

    original[0] = None
    assert state.schedule[0] == 0

    try:
        state.slot = 0
        assert False, "State should be frozen"
    except FrozenInstanceError:
        pass


def test_partial_state_at_slot_zero_is_the_initial_state():
    assert create_partial_state(HAND_SCHEDULE, HAND_TASKS, 0) == create_initial_state()


def test_partial_state_charges_only_incurred_penalties():
    tasks = [
        Task(0, 1, 1, 1, "math", "late"),       # slot 1: 1 late (2) + early slot (1)
        Task(1, 1, 20, 1, "coding", "early"),   # slot 2: late slot (1), switch (1)
        Task(2, 1, 1, 5, "math", "early"),      # planned for later: not charged
        Task(3, 3, 2, 5, "reading", "late")     # never planned: not charged yet
    ]
    original = schedule_with({0: [1], 1: [2], 2: [10]})

    state = create_partial_state(original, tasks, 4)

    assert state.completed == {0, 1}
    assert state.g == 2 + 1 + 1 + 1
    assert state.g == evaluate_schedule(list(state.schedule), tasks[:2])


def test_terminal_partial_state_charges_unfinished_tasks_once():
    state = create_partial_state(HAND_SCHEDULE, HAND_TASKS, TOTAL_SLOTS)

    assert is_goal(state)
    assert list(state.schedule) == HAND_SCHEDULE
    assert state.g == evaluate_schedule(HAND_SCHEDULE, HAND_TASKS) == unfinished_penalty(HAND_TASKS[3])
    assert get_successors(state, HAND_TASKS, create_availability()) == []


def test_algorithms_return_a_terminal_initial_state_unchanged():
    tasks = generate_tasks(8, 4)
    availability = create_availability()
    original = beam_search(tasks, availability).schedule
    state = create_partial_state(original, tasks, TOTAL_SLOTS)
    penalty = evaluate_schedule(original, tasks)

    assert greedy_schedule(tasks, availability, state) == original

    found = astar_search(tasks, availability, initial_state=state)
    assert (found.schedule, found.penalty, found.states_expanded, found.timed_out) == \
        (original, penalty, 0, False)

    found = beam_search(tasks, availability, initial_state=state)
    assert (found.schedule, found.penalty, found.states_expanded) == (original, penalty, 0)


def assert_rejected(function, *args):
    try:
        function(*args)
    except ValueError:
        return

    assert False, f"expected ValueError for {args!r}"


def test_invalid_replanning_slots_are_rejected():
    for slot in (-4, 1, 3, 7, 21, 24, 8.0, True, None):
        assert_rejected(create_partial_state, HAND_SCHEDULE, HAND_TASKS, slot)


def test_malformed_schedules_are_rejected():
    tasks = HAND_TASKS
    malformed = [
        EMPTY[:-1],                                   # too short
        EMPTY + [None],                               # too long
        schedule_with({9: [0]}),                      # unknown task
        schedule_with({0: [0]}),                      # task 0 needs 2 slots
        schedule_with({0: [0, 2]}),                   # not consecutive
        schedule_with({0: [3, 4]}),                   # crosses the night
        schedule_with({0: [7, 8]}),                   # crosses the replanning boundary
        schedule_with({2: [1, 9]})                    # placed twice
    ]

    for schedule in malformed:
        assert_rejected(create_partial_state, schedule, tasks, 8)


# -------------------------------------------------------------------------
# Interruptions
# -------------------------------------------------------------------------

def test_random_interruptions_are_reproducible():
    availability = create_availability()

    first = introduce_interruption(availability, REPLAN_SLOT, 42)
    second = introduce_interruption(availability, REPLAN_SLOT, 42)

    assert first == second
    assert len({tuple(introduce_interruption(availability, REPLAN_SLOT, seed)[1])
                for seed in range(20)}) > 1


def test_interruptions_block_two_distinct_available_future_slots():
    availability = create_availability()
    availability[9] = availability[14] = False
    before = list(availability)

    for seed in range(50):
        updated, blocked = introduce_interruption(availability, REPLAN_SLOT, seed)

        assert len(blocked) == INTERRUPTED_SLOTS == 2
        assert blocked == sorted(set(blocked))

        for slot in blocked:
            assert REPLAN_SLOT <= slot < TOTAL_SLOTS
            assert availability[slot]
            assert not updated[slot]

        # Nothing else changes
        assert [slot for slot in range(TOTAL_SLOTS) if updated[slot] != availability[slot]] \
            == blocked

    assert availability == before


def test_not_enough_free_future_slots():
    availability = [False] * TOTAL_SLOTS
    availability[19] = True

    assert_rejected(introduce_interruption, availability, REPLAN_SLOT, 0)
    assert introduce_interruption(availability, REPLAN_SLOT, 0, count=1)[1] == [19]


def test_explicit_interruptions():
    availability = create_availability()
    availability[12] = False
    before = list(availability)

    updated = apply_interruption(availability, 8, [15, 8])

    assert availability == before
    assert not updated[8] and not updated[15]

    assert_rejected(apply_interruption, availability, 8, [7])           # past
    assert_rejected(apply_interruption, availability, 8, [9, 9])        # duplicate
    assert_rejected(apply_interruption, availability, 8, [12])          # already blocked
    assert_rejected(apply_interruption, availability, 8, [20])          # out of range
    assert_rejected(apply_interruption, availability, 8, [-1])
    assert_rejected(apply_interruption, availability, 6, [9])           # not a boundary
    assert_rejected(apply_interruption, availability[:-1], 8, [9])      # wrong length


# -------------------------------------------------------------------------
# Rescheduling
# -------------------------------------------------------------------------

def test_reschedule_keeps_the_past_and_respects_the_interruption():
    for tasks, availability, blocked in scenarios():
        for original_algorithm in ALGORITHMS:
            original = run(original_algorithm, tasks, availability)[0]
            done = {task_id for task_id in original[:REPLAN_SLOT] if task_id is not None}

            for algorithm in ALGORITHMS:
                result = reschedule(original, tasks, availability, REPLAN_SLOT,
                                    blocked, algorithm)

                assert isinstance(result, RescheduleResult)
                assert_valid_schedule(result.schedule, tasks, result.availability)

                # Elapsed slots, empty ones included, are exactly as planned
                assert result.schedule[:REPLAN_SLOT] == original[:REPLAN_SLOT]

                # Finished tasks are never placed again
                future = set(result.schedule[REPLAN_SLOT:]) - {None}
                assert not future & done

                for slot in blocked:
                    assert result.schedule[slot] is None
                    assert not result.availability[slot]

                assert result.blocked_slots == tuple(blocked)


def test_reschedule_penalties_agree_with_evaluate_schedule():
    for tasks, availability, blocked in scenarios():
        original = run("beam", tasks, availability)[0]

        for algorithm in ALGORITHMS:
            result = reschedule(original, tasks, availability, REPLAN_SLOT, blocked,
                                algorithm)

            assert result.original_penalty == evaluate_schedule(original, tasks)
            assert result.revised_penalty == evaluate_schedule(result.schedule, tasks)
            assert result.penalty_change == result.revised_penalty - result.original_penalty
            assert result.runtime_s >= 0

            if algorithm == "greedy":
                assert result.states_expanded is None and result.timed_out is None
            elif algorithm == "astar":
                assert result.timed_out is False
            else:
                assert result.timed_out is None and result.states_expanded > 0


def test_reschedule_does_not_modify_its_inputs():
    tasks = generate_tasks(8, 9)
    availability = create_availability()
    availability[2] = False
    original = run("astar", tasks, availability)[0]

    saved = (list(tasks), list(availability), list(original))

    for algorithm in ALGORITHMS:
        reschedule(original, tasks, availability, REPLAN_SLOT, [10, 17], algorithm)

    assert (tasks, availability, original) == saved


def test_moved_and_added_tasks_are_identified():
    # Slots 8 and 15 are blocked. Task 1 has to move off slot 8 (best: 9, 10)
    # and task 2 off slot 15. The freed late slots let task 3, which was
    # never planned, be added at no cost.
    for algorithm in ("astar", "beam"):
        result = reschedule(HAND_SCHEDULE, HAND_TASKS, create_availability(), 8,
                            [8, 15], algorithm)

        assert result.schedule[:8] == HAND_SCHEDULE[:8]
        assert result.moved == (1, 2)
        assert result.dropped == ()
        assert result.added == (3,)
        assert task_slots(result.schedule)[1] == [9, 10]

        # Original: task 3 unfinished (6). Revised: task 1 has one late slot (1).
        assert result.original_penalty == 6
        assert result.revised_penalty == 1
        assert result.penalty_change == -5


def test_dropped_tasks_are_identified():
    # Only slots 8 and 9 exist; blocking 9 leaves room for one task, which
    # should be the priority 5 one
    tasks = [Task(0, 1, 20, 5, "math", "early"), Task(1, 1, 20, 1, "math", "early")]
    availability = [False] * TOTAL_SLOTS
    availability[8] = availability[9] = True
    original = schedule_with({0: [8], 1: [9]})

    for algorithm in ALGORITHMS:
        result = reschedule(original, tasks, availability, 8, [9], algorithm)

        assert result.schedule == schedule_with({0: [8]})
        assert (result.moved, result.dropped, result.added) == ((), (1,), ())
        assert result.penalty_change == unfinished_penalty(tasks[1])


def test_interruption_on_empty_slots_only_need_not_change_anything():
    tasks = [Task(0, 2, 20, 1, "math", "early")]
    original = schedule_with({0: [8, 9]})

    for algorithm in ALGORITHMS:
        result = reschedule(original, tasks, create_availability(), 8, [14, 19], algorithm)

        assert result.penalty_change == 0
        assert (result.dropped, result.added) == ((), ())

        # Moving costs nothing, so beam may return a different schedule of
        # equal penalty; greedy and A* (whose greedy incumbent is already
        # at the lower bound) keep the plan as it was
        if algorithm != "beam":
            assert result.schedule == original
            assert result.moved == ()


def test_reschedule_rejects_bad_input():
    availability = create_availability()
    blocked_original = list(availability)
    blocked_original[0] = False

    # The original schedule uses a slot that was never available
    assert_rejected(reschedule, HAND_SCHEDULE, HAND_TASKS, blocked_original, 8, [10])
    assert_rejected(reschedule, HAND_SCHEDULE, HAND_TASKS, availability, 8, [10], "dfs")
    assert_rejected(reschedule, HAND_SCHEDULE, HAND_TASKS, availability, 8, [3])
    assert_rejected(reschedule, HAND_SCHEDULE, HAND_TASKS, availability, 6, [10])


def test_astar_timeout_keeps_the_past():
    timeouts = 0

    for tasks, availability, blocked in scenarios(sizes=(12,), count=3):
        original = run("beam", tasks, availability)[0]
        updated = apply_interruption(availability, REPLAN_SLOT, blocked)
        state = create_partial_state(original, tasks, REPLAN_SLOT)

        result = reschedule(original, tasks, availability, REPLAN_SLOT, blocked,
                            "astar", time_limit=0)

        # Without time, nothing is expanded. Optimality may still be proven
        # if greedy already meets the lower bound of the partial state.
        timeouts += result.timed_out
        assert result.states_expanded == 0
        assert result.schedule[:REPLAN_SLOT] == original[:REPLAN_SLOT]
        # The fallback is greedy from the same partial state
        assert result.schedule == greedy_schedule(tasks, updated, state)
        assert result.revised_penalty == evaluate_schedule(result.schedule, tasks)

    assert timeouts > 0


# -------------------------------------------------------------------------
# Replanning quality from the same partial state
# -------------------------------------------------------------------------

def test_replanning_astar_is_optimal_and_beats_greedy_and_beam():
    for tasks, availability, blocked in scenarios(sizes=(5, 8, 12), count=3):
        original = run("greedy", tasks, availability)[0]
        updated = apply_interruption(availability, REPLAN_SLOT, blocked)
        state = create_partial_state(original, tasks, REPLAN_SLOT)

        found = astar_search(tasks, updated, initial_state=state)
        greedy = run("greedy", tasks, updated, state)[1]

        assert found.timed_out is False
        assert found.penalty == evaluate_schedule(found.schedule, tasks)
        assert found.penalty == optimal_from(state, tasks, updated)
        assert found.penalty <= greedy

        for width in BEAM_WIDTHS:
            assert found.penalty <= run("beam", tasks, updated, state,
                                        beam_width=width)[1]


def test_proven_optimal_plan_is_never_improved_by_replanning():
    # The revised plan keeps the optimal plan's past and only loses slots,
    # so under the same objective it cannot be cheaper
    for tasks, availability, _ in scenarios(sizes=(5, 8, 12), count=3):
        original = astar_search(tasks, availability)
        assert original.timed_out is False

        for seed in range(5):
            _, blocked = introduce_interruption(availability, REPLAN_SLOT, seed)

            for algorithm in ALGORITHMS:
                result = reschedule(original.schedule, tasks, availability, REPLAN_SLOT,
                                    blocked, algorithm)

                assert result.revised_penalty >= original.penalty


def test_replanning_at_slot_zero_is_planning_from_scratch():
    for tasks, availability, _ in scenarios(sizes=(5, 8), count=2):
        original = run("greedy", tasks, availability)[0]
        _, blocked = introduce_interruption(availability, 0, 7)
        updated = apply_interruption(availability, 0, blocked)

        result = reschedule(original, tasks, availability, 0, blocked, "astar")

        assert result.revised_penalty == astar_search(tasks, updated).penalty


def test_replanning_works_under_penalty_ablations():
    tasks = generate_tasks(8, 11)
    availability = create_availability()
    original = run("astar", tasks, availability)[0]

    with penalty_weights(preference=False, switching=False):
        state = create_partial_state(original, tasks, REPLAN_SLOT)
        updated = apply_interruption(availability, REPLAN_SLOT, [9, 14])
        found = astar_search(tasks, updated, initial_state=state)

        assert found.penalty == evaluate_schedule(found.schedule, tasks)
        assert found.penalty == optimal_from(state, tasks, updated)


# -------------------------------------------------------------------------
# Experiment and figures
# -------------------------------------------------------------------------

def test_rescheduling_experiment_rows():
    rows = rescheduling_experiment([5, 8], 2, [20], include_astar=True)

    assert len(rows) == 2 * 2 * 3
    assert {row["algorithm"] for row in rows} == {"greedy", "astar", "beam_20"}

    for size in (5, 8):
        for index in range(2):
            scenario = [row for row in rows
                        if row["size"] == size and row["scenario"] == index]
            tasks = generate_tasks(size, scenario_seed(size, index))
            _, blocked = introduce_interruption(create_availability(), REPLAN_SLOT,
                                                interruption_seed(size, index))

            # Same interruption for every algorithm, kept even if it misses
            # every planned task
            assert len(scenario) == 3
            assert {row["blocked_slots"] for row in scenario} == \
                {" ".join(map(str, blocked))}

            for row in scenario:
                assert row["penalty_change"] == row["revised_penalty"] - row["original_penalty"]
                assert 0 <= row["affected_tasks"] <= row["affected_slots"] <= 2
                assert row["moved_tasks"] + row["dropped_tasks"] <= size
                assert row["revised_unfinished"] <= size

                if row["algorithm"] == "astar":
                    assert row["original_timed_out"] is False
                    assert row["timed_out"] is False
                    assert row["penalty_change"] >= 0
                elif row["algorithm"] == "greedy":
                    assert row["original_timed_out"] is None
                    assert row["states_expanded"] is None


def test_rescheduling_summary():
    rows = rescheduling_experiment([5], 3, [20], include_astar=True)
    summary = summarize_rescheduling(rows)

    assert len(summary) == 3

    for line in summary:
        group = [row for row in rows if row["algorithm"] == line["algorithm"]]

        assert line["runs"] == 3
        assert line["disrupted_runs"] == sum(1 for row in group if row["affected_slots"])
        assert line["mean_penalty_change"] == round(
            sum(row["penalty_change"] for row in group) / 3, 4)
        assert line["replan_timeouts"] == 0


def test_rescheduling_figures():
    if not HAS_MATPLOTLIB:
        print("skipped: matplotlib is not installed")
        return

    from visualize import make_graphs, show_rescheduling

    with tempfile.TemporaryDirectory() as folder:
        write_csv(rescheduling_experiment([5, 8], 2, [20], include_astar=True),
                  os.path.join(folder, "rescheduling.csv"))

        figures = os.path.join(folder, "figures")
        make_graphs(folder, figures)
        result, path = show_rescheduling(8, 0, "astar", figures)

        assert os.path.getsize(os.path.join(figures, "rescheduling_summary.png")) > 0
        assert os.path.getsize(path) > 0
        validate_schedule(result.schedule, generate_tasks(8, scenario_seed(8, 0)),
                          result.availability)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
