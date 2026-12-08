from models import Task
from environment import (
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_availability
)
from generator import generate_tasks
from cost import evaluate_schedule, task_slots
from search import create_initial_state, create_partial_state, get_successors, is_goal
from beam import (
    BEAM_WIDTHS,
    DEFAULT_BEAM_WIDTH,
    BeamResult,
    beam_search,
    equivalence_key
)

# Wide enough that nothing is ever cut, which makes beam search exact
UNLIMITED = 10 ** 6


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


# Exact optimum over the same search space, by dynamic programming on the
# same equivalence key the beam uses. Small task sets only.
def optimal_penalty(tasks, availability):
    memo = {}

    def best_remaining(state):
        if is_goal(state):
            return 0

        key = (state.slot,) + equivalence_key(state)

        if key not in memo:
            memo[key] = min(successor.g - state.g + best_remaining(successor)
                            for successor in get_successors(state, tasks, availability))

        return memo[key]

    return best_remaining(create_initial_state())


# -------------------------------------------------------------------------
# Result
# -------------------------------------------------------------------------

def test_returns_a_valid_complete_schedule():
    tasks = generate_tasks(8, 1)
    availability = create_availability()

    result = beam_search(tasks, availability)

    assert isinstance(result, BeamResult)
    assert_valid_schedule(result.schedule, tasks, availability)


def test_penalty_matches_evaluate_schedule():
    availability = create_availability()

    for size in (5, 8, 12):
        for seed in range(10):
            tasks = generate_tasks(size, seed)

            for width in BEAM_WIDTHS:
                result = beam_search(tasks, availability, width)

                assert result.penalty == evaluate_schedule(result.schedule, tasks)


def test_no_tasks_gives_an_empty_schedule():
    result = beam_search([], create_availability())

    assert result.schedule == [None] * TOTAL_SLOTS
    assert result.penalty == 0


def test_easy_tasks_are_all_scheduled_on_time():
    tasks = [
        Task(0, 2, 20, 3, "math", "early"),
        Task(1, 2, 20, 3, "math", "late")
    ]

    result = beam_search(tasks, create_availability())

    # One early and one late task fit on a single day with no penalty at all
    assert result.penalty == 0
    assert set(task_slots(result.schedule)) == {0, 1}


# -------------------------------------------------------------------------
# Beam width
# -------------------------------------------------------------------------

def test_default_width_is_one_of_the_experiment_widths():
    assert BEAM_WIDTHS == [10, 20, 40]
    assert DEFAULT_BEAM_WIDTH in BEAM_WIDTHS


def test_invalid_width_is_rejected():
    for width in (0, -1):
        try:
            beam_search(generate_tasks(3, 0), create_availability(), width)
            assert False, "width below 1 should be rejected"
        except ValueError:
            pass


def test_width_one_still_finishes():
    tasks = generate_tasks(12, 3)
    availability = create_availability()

    result = beam_search(tasks, availability, 1)

    assert_valid_schedule(result.schedule, tasks, availability)
    assert result.penalty == evaluate_schedule(result.schedule, tasks)


def test_expansions_are_bounded_by_the_width():
    tasks = generate_tasks(12, 4)

    for width in [1] + BEAM_WIDTHS:
        result = beam_search(tasks, create_availability(), width)

        # At most `width` states are expanded at each slot
        assert 0 < result.states_expanded <= width * TOTAL_SLOTS


# -------------------------------------------------------------------------
# Optimality
# -------------------------------------------------------------------------

def test_unlimited_width_is_optimal_on_generated_tasks():
    availability = create_availability()

    for seed in range(10):
        tasks = generate_tasks(5, seed)

        assert beam_search(tasks, availability, UNLIMITED).penalty == \
            optimal_penalty(tasks, availability)


def test_unlimited_width_is_optimal_with_blocked_slots():
    availability = create_availability()

    # Block the middle of every day
    for day in range(TOTAL_SLOTS // SLOTS_PER_DAY):
        availability[day * SLOTS_PER_DAY + 1] = False
        availability[day * SLOTS_PER_DAY + 2] = False

    for seed in range(5):
        tasks = generate_tasks(5, 100 + seed)

        result = beam_search(tasks, availability, UNLIMITED)

        assert_valid_schedule(result.schedule, tasks, availability)
        assert result.penalty == optimal_penalty(tasks, availability)


def test_limited_widths_are_never_better_than_optimal():
    availability = create_availability()

    for seed in range(5):
        tasks = generate_tasks(6, 200 + seed)
        best = optimal_penalty(tasks, availability)

        for width in [1] + BEAM_WIDTHS:
            assert beam_search(tasks, availability, width).penalty >= best


# -------------------------------------------------------------------------
# Constraints and side effects
# -------------------------------------------------------------------------

def test_unavailable_slots_are_respected():
    tasks = generate_tasks(8, 5)
    availability = create_availability()

    for slot in (0, 1, 6, 7, 9, 13):
        availability[slot] = False

    result = beam_search(tasks, availability)

    assert_valid_schedule(result.schedule, tasks, availability)

    for slot in (0, 1, 6, 7, 9, 13):
        assert result.schedule[slot] is None


def test_nothing_available_leaves_every_task_unfinished():
    tasks = generate_tasks(4, 6)

    result = beam_search(tasks, [False] * TOTAL_SLOTS)

    assert result.schedule == [None] * TOTAL_SLOTS
    assert result.penalty == evaluate_schedule(result.schedule, tasks)


def test_inputs_are_not_modified():
    tasks = generate_tasks(8, 7)
    availability = create_availability()
    availability[3] = False

    tasks_before = list(tasks)
    availability_before = list(availability)

    beam_search(tasks, availability)

    assert tasks == tasks_before
    assert availability == availability_before


def test_same_input_gives_the_same_result():
    tasks = generate_tasks(12, 8)

    first = beam_search(tasks, create_availability())
    second = beam_search(tasks, create_availability())

    assert first == second


def test_task_order_does_not_change_the_penalty_found_with_unlimited_width():
    tasks = generate_tasks(5, 9)
    availability = create_availability()

    forward = beam_search(tasks, availability, UNLIMITED)
    backward = beam_search(list(reversed(tasks)), availability, UNLIMITED)

    assert forward.penalty == backward.penalty


# -------------------------------------------------------------------------
# Starting from a partial state (adaptive rescheduling)
# -------------------------------------------------------------------------

def test_explicit_initial_state_matches_the_default():
    for seed in range(5):
        tasks = generate_tasks(8, seed)
        availability = create_availability()

        assert beam_search(tasks, availability, initial_state=create_initial_state()) == \
            beam_search(tasks, availability)


def test_partial_state_is_kept_and_only_the_future_is_searched():
    tasks = generate_tasks(8, 12)
    availability = create_availability()
    original = beam_search(tasks, availability).schedule
    state = create_partial_state(original, tasks, 8)

    result = beam_search(tasks, availability, UNLIMITED, initial_state=state)

    assert result.schedule[:8] == original[:8]
    assert result.penalty == evaluate_schedule(result.schedule, tasks)
    # Unlimited width from the original's own past finds it again or better
    assert result.penalty <= evaluate_schedule(original, tasks)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
