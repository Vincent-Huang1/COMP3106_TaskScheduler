import random
from dataclasses import FrozenInstanceError

from models import Task
from environment import (
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_availability
)
from generator import generate_tasks
from cost import evaluate_schedule, unfinished_penalty
from search import (
    State,
    create_initial_state,
    is_goal,
    get_successors,
    heuristic,
    f_score,
    adjacent_task
)

EMPTY = (None,) * TOTAL_SLOTS


# Returns the successor that places the given task, or None
def successor_placing(successors, task_id):
    for successor in successors:
        if task_id in successor.completed:
            return successor

    return None


# Returns the successor that leaves the current slot empty
def skip_successor(state, successors):
    for successor in successors:
        if successor.completed == state.completed:
            return successor

    return None


# Ids of the tasks placed by each successor, for easy comparison
def placed_ids(state, successors):
    return sorted(next(iter(s.completed - state.completed))
                  for s in successors if s.completed != state.completed)


# -------------------------------------------------------------------------
# Initial state
# -------------------------------------------------------------------------

def test_initial_state():
    state = create_initial_state()

    assert state.slot == 0
    assert state.completed == frozenset()
    assert state.schedule == EMPTY
    assert len(state.schedule) == TOTAL_SLOTS
    assert state.last_category is None
    assert state.g == 0
    assert not is_goal(state)


def test_state_is_immutable():
    state = create_initial_state()

    for field, value in [("slot", 5), ("g", 10), ("last_category", "math")]:
        try:
            setattr(state, field, value)
            assert False, "state should be frozen"
        except FrozenInstanceError:
            pass


# -------------------------------------------------------------------------
# Successor generation
# -------------------------------------------------------------------------

def test_all_feasible_tasks_generate_successors():
    tasks = [
        Task(0, 1, 20, 1, "math", "early"),
        Task(1, 2, 20, 1, "math", "early"),
        Task(2, 3, 20, 1, "math", "early")
    ]

    state = create_initial_state()
    successors = get_successors(state, tasks, create_availability())

    # Three placements plus one skip
    assert len(successors) == 4
    assert placed_ids(state, successors) == [0, 1, 2]


def test_skip_successor_is_always_generated():
    tasks = [Task(0, 1, 20, 1, "math", "early")]
    state = create_initial_state()

    successors = get_successors(state, tasks, create_availability())
    skip = skip_successor(state, successors)

    # Offered even though task 0 fits here
    assert skip is not None
    assert skip.slot == 1
    assert skip.schedule == state.schedule
    assert skip.completed == state.completed
    assert skip.last_category is None
    assert skip.g == state.g

    # Still offered when nothing fits at all
    blocked = [False] * TOTAL_SLOTS
    only = get_successors(state, tasks, blocked)

    assert len(only) == 1
    assert only[0].slot == 1


def test_completed_tasks_are_not_rescheduled():
    tasks = [
        Task(0, 1, 20, 1, "math", "early"),
        Task(1, 1, 20, 1, "math", "early")
    ]

    state = State(slot=2, completed=frozenset({0}), schedule=(0,) + EMPTY[1:],
                  last_category=None, g=0)

    successors = get_successors(state, tasks, create_availability())

    # Only task 1 can still be placed
    assert placed_ids(state, successors) == [1]


def test_unavailable_slots_are_respected():
    tasks = [Task(0, 2, 20, 1, "math", "early")]
    availability = create_availability()

    availability[1] = False

    state = create_initial_state()
    successors = get_successors(state, tasks, availability)

    # Slot 1 is blocked, so only the skip remains
    assert len(successors) == 1
    assert successors[0].completed == frozenset()


def test_overnight_boundary_is_respected():
    tasks = [Task(0, 3, 20, 1, "math", "early")]

    # Starting at slot 2 would run into the next day
    state = State(slot=2, completed=frozenset(), schedule=EMPTY,
                  last_category=None, g=0)

    successors = get_successors(state, tasks, create_availability())

    assert len(successors) == 1
    assert successors[0].completed == frozenset()

    # The same task fits at the start of the next day
    next_day = State(slot=4, completed=frozenset(), schedule=EMPTY,
                     last_category=None, g=0)

    assert placed_ids(next_day, get_successors(next_day, tasks, create_availability())) == [0]


def test_parent_and_siblings_stay_independent():
    tasks = [
        Task(0, 1, 20, 1, "math", "early"),
        Task(1, 2, 20, 1, "reading", "late")
    ]

    state = create_initial_state()
    availability = create_availability()

    successors = get_successors(state, tasks, availability)

    # The parent is untouched
    assert state == create_initial_state()
    assert state.schedule == EMPTY
    assert availability == create_availability()

    first = successor_placing(successors, 0)
    second = successor_placing(successors, 1)

    # Siblings do not share each other's placements
    assert first.schedule[0] == 0
    assert second.schedule[0] == 1
    assert first.schedule != second.schedule
    assert first.completed == frozenset({0})
    assert second.completed == frozenset({1})


def test_slot_advancement():
    tasks = [
        Task(0, 1, 20, 1, "math", "early"),
        Task(1, 3, 20, 1, "math", "early")
    ]

    state = create_initial_state()
    successors = get_successors(state, tasks, create_availability())

    # Each placement advances by its own duration, a skip by one slot
    assert successor_placing(successors, 0).slot == 1
    assert successor_placing(successors, 1).slot == 3
    assert skip_successor(state, successors).slot == 1


# -------------------------------------------------------------------------
# Incremental path cost
# -------------------------------------------------------------------------

def test_incremental_lateness_cost():
    # Slots 0 and 1 are both early, so preference costs nothing here
    task = Task(0, 2, 1, 3, "math", "early")
    state = create_initial_state()

    successor = successor_placing(get_successors(state, [task], create_availability()), 0)

    # Finishes at slot 2 with deadline 1 -> 2 * 3 * 1
    assert successor.g == 6


def test_incremental_preference_cost():
    # On time, but both slots are in the early half of the day
    task = Task(0, 2, 20, 1, "math", "late")
    state = create_initial_state()

    successor = successor_placing(get_successors(state, [task], create_availability()), 0)

    assert successor.g == 2


def test_incremental_switching_cost():
    first = Task(0, 1, 20, 1, "math", "early")
    same = Task(1, 1, 20, 1, "math", "early")
    different = Task(2, 1, 20, 1, "reading", "early")
    tasks = [first, same, different]

    state = create_initial_state()
    after_first = successor_placing(get_successors(state, tasks, create_availability()), 0)

    assert after_first.slot == 1
    assert after_first.last_category == "math"
    assert after_first.g == 0

    successors = get_successors(after_first, tasks, create_availability())

    # Same category costs nothing, a different one costs a single switch
    assert successor_placing(successors, 1).g == 0
    assert successor_placing(successors, 2).g == 1


def test_no_switching_cost_across_a_skipped_slot():
    first = Task(0, 1, 20, 1, "math", "early")

    # Prefers "late" so that landing on slot 2 costs no preference penalty,
    # leaving the switch as the only thing that could be charged
    second = Task(1, 1, 20, 1, "reading", "late")
    tasks = [first, second]
    availability = create_availability()

    state = create_initial_state()
    after_first = successor_placing(get_successors(state, tasks, availability), 0)
    after_skip = skip_successor(after_first, get_successors(after_first, tasks, availability))

    assert after_skip.slot == 2
    assert after_skip.last_category is None
    assert after_skip.g == 0

    # Slot 1 is empty, so slots 0 and 2 are not adjacent
    second_cost = successor_placing(get_successors(after_skip, tasks, availability), 1).g

    assert second_cost == after_skip.g
    assert second_cost == 0


def test_no_switching_cost_across_an_overnight_break():
    first = Task(0, 1, 20, 1, "math", "late")
    second = Task(1, 1, 20, 1, "reading", "early")
    tasks = [first, second]
    availability = create_availability()

    # Place the first task in the last slot of day 0
    state = State(slot=SLOTS_PER_DAY - 1, completed=frozenset(), schedule=EMPTY,
                  last_category=None, g=0)

    after_first = successor_placing(get_successors(state, tasks, availability), 0)

    assert after_first.slot == SLOTS_PER_DAY
    assert after_first.last_category is None

    # Slots 3 and 4 are adjacent numbers but sit on different days
    second_cost = successor_placing(get_successors(after_first, tasks, availability), 1).g

    assert second_cost == after_first.g


def test_unfinished_penalties_are_not_charged_early():
    # Both tasks are expensive to drop, and neither is late or misplaced
    tasks = [
        Task(0, 1, 20, 5, "math", "early"),
        Task(1, 1, 20, 5, "math", "early")
    ]

    state = create_initial_state()
    successors = get_successors(state, tasks, create_availability())

    # Task 1 is still outstanding, but nothing is charged for it yet
    assert successor_placing(successors, 0).g == 0
    assert skip_successor(state, successors).g == 0


def test_adjacent_task_helper():
    tasks = [Task(0, 1, 20, 1, "math", "early")]
    by_id = {task.id: task for task in tasks}
    schedule = (0,) + EMPTY[1:]

    # Nothing before slot 0, and nothing before the start of a day
    assert adjacent_task(schedule, 0, by_id) is None
    assert adjacent_task(schedule, SLOTS_PER_DAY, by_id) is None

    # Slot 0 is occupied, so it is adjacent to slot 1
    assert adjacent_task(schedule, 1, by_id) == tasks[0]

    # Slot 1 is empty
    assert adjacent_task(schedule, 2, by_id) is None


# -------------------------------------------------------------------------
# Heuristic
# -------------------------------------------------------------------------

def test_heuristic_hand_calculated():
    # Finishing at slot 2 costs 2 * 3 * (2 - 1) = 6, dropping it costs 6 * 3 = 18
    late = Task(0, 2, 1, 3, "math", "early")

    # Can still finish on time, so it contributes nothing
    comfortable = Task(1, 1, 20, 2, "math", "early")

    state = create_initial_state()

    assert heuristic(state, [late]) == 6
    assert heuristic(state, [comfortable]) == 0
    assert heuristic(state, [late, comfortable]) == 6


def test_heuristic_prefers_the_cheaper_of_the_two_options():
    # From slot 10 the earliest finish is 13, so lateness is 2 * 1 * 12 = 24,
    # while abandoning the task only costs 6 * 1 = 6
    hopeless = Task(0, 3, 1, 1, "math", "early")

    state = State(slot=10, completed=frozenset(), schedule=EMPTY,
                  last_category=None, g=0)

    assert heuristic(state, [hopeless]) == 6
    assert heuristic(state, [hopeless]) == unfinished_penalty(hopeless)


def test_heuristic_ignores_completed_tasks():
    tasks = [
        Task(0, 2, 1, 3, "math", "early"),
        Task(1, 2, 1, 3, "math", "early")
    ]

    both_pending = create_initial_state()
    one_done = State(slot=0, completed=frozenset({0}), schedule=EMPTY,
                     last_category=None, g=0)

    assert heuristic(both_pending, tasks) == 12
    assert heuristic(one_done, tasks) == 6


def test_f_score():
    task = Task(0, 2, 1, 3, "math", "early")
    state = State(slot=0, completed=frozenset(), schedule=EMPTY,
                  last_category=None, g=7)

    assert f_score(state, [task]) == 7 + heuristic(state, [task])
    assert f_score(state, [task]) == 13


# -------------------------------------------------------------------------
# Terminal states
# -------------------------------------------------------------------------

def test_terminal_state_has_no_successors_and_zero_heuristic():
    tasks = [Task(0, 1, 20, 5, "math", "early")]

    terminal = State(slot=TOTAL_SLOTS, completed=frozenset(), schedule=EMPTY,
                     last_category=None, g=30)

    assert is_goal(terminal)
    assert get_successors(terminal, tasks, create_availability()) == []
    assert heuristic(terminal, tasks) == 0
    assert f_score(terminal, tasks) == 30


def test_terminal_cost_with_everything_completed():
    # One task, placed at slot 0, then skipped all the way to the horizon
    task = Task(0, 1, 20, 5, "math", "early")
    availability = create_availability()

    state = successor_placing(get_successors(create_initial_state(), [task], availability), 0)

    while not is_goal(state):
        state = skip_successor(state, get_successors(state, [task], availability))

    assert state.slot == TOTAL_SLOTS

    # Nothing outstanding, so no unfinished penalty is added
    assert state.g == 0
    assert state.g == evaluate_schedule(list(state.schedule), [task])


def test_terminal_cost_with_unfinished_tasks():
    tasks = [
        Task(0, 1, 20, 5, "math", "early"),
        Task(1, 1, 20, 2, "math", "early")
    ]

    availability = create_availability()
    state = create_initial_state()

    # Skip every slot, so both tasks are abandoned
    while not is_goal(state):
        state = skip_successor(state, get_successors(state, tasks, availability))

    # Charged once each: 6 * 5 + 6 * 2
    assert state.g == 42
    assert state.g == evaluate_schedule(list(state.schedule), tasks)


def test_unfinished_penalty_is_charged_only_once():
    tasks = [Task(0, 1, 20, 5, "math", "early")]
    availability = create_availability()

    state = create_initial_state()
    charges = 0

    while not is_goal(state):
        successor = skip_successor(state, get_successors(state, tasks, availability))

        if successor.g != state.g:
            charges += 1

        state = successor

    # The penalty appears on exactly one transition, the last one
    assert charges == 1
    assert state.g == 30


def test_terminal_g_matches_evaluate_schedule():
    rng = random.Random(0)

    for seed in range(100):
        tasks = generate_tasks(rng.choice([5, 8, 12]), seed)
        availability = create_availability()

        # Block a few slots on some runs
        if seed % 3 == 0:
            for slot in (2, 7, 15):
                availability[slot] = False

        state = create_initial_state()

        while not is_goal(state):
            successors = get_successors(state, tasks, availability)
            state = rng.choice(successors)

            # last_category must agree with what the schedule says
            expected = adjacent_task(state.schedule, state.slot,
                                     {task.id: task for task in tasks})
            assert state.last_category == (expected.category if expected else None)

        assert state.g == evaluate_schedule(list(state.schedule), tasks)


# -------------------------------------------------------------------------
# Admissibility, checked exhaustively on small examples
# -------------------------------------------------------------------------

# Collects every state reachable from `state`, keyed without g
def reachable_states(state, tasks, availability, seen):
    key = (state.slot, state.completed, state.schedule, state.last_category)

    if key in seen:
        return

    seen[key] = state

    for successor in get_successors(state, tasks, availability):
        reachable_states(successor, tasks, availability, seen)


# Cheapest penalty still payable from `state`, by exhaustive search
def min_remaining_cost(state, tasks, availability, memo):
    if is_goal(state):
        return 0

    key = (state.slot, state.completed, state.schedule, state.last_category)

    if key in memo:
        return memo[key]

    best = min((successor.g - state.g)
               + min_remaining_cost(successor, tasks, availability, memo)
               for successor in get_successors(state, tasks, availability))

    memo[key] = best

    return best


def assert_admissible(tasks, availability):
    seen = {}
    reachable_states(create_initial_state(), tasks, availability, seen)

    memo = {}

    for state in seen.values():
        estimate = heuristic(state, tasks)
        actual = min_remaining_cost(state, tasks, availability, memo)

        # The heuristic may never overestimate the true remaining cost
        assert estimate <= actual, (state, estimate, actual)

    return len(seen)


def test_heuristic_is_admissible_with_full_availability():
    tasks = [
        Task(0, 2, 3, 2, "math", "early"),
        Task(1, 1, 1, 3, "reading", "late")
    ]

    # Both tasks are already tight, so lateness really does bite here
    assert assert_admissible(tasks, create_availability()) > 100


def test_heuristic_is_admissible_on_a_crowded_single_day():
    tasks = [
        Task(0, 2, 3, 2, "math", "early"),
        Task(1, 1, 1, 3, "reading", "late"),
        Task(2, 3, 20, 1, "math", "late")
    ]

    # Only day 0 is available, so the tasks compete and some must be dropped
    availability = [slot < SLOTS_PER_DAY for slot in range(TOTAL_SLOTS)]

    assert assert_admissible(tasks, availability) > 100


def test_heuristic_is_admissible_on_generated_tasks():
    # Two generated tasks, so the exhaustive check stays small
    tasks = generate_tasks(2, 42)

    assert assert_admissible(tasks, create_availability()) > 100


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
