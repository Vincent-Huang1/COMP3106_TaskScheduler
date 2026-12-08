from models import Task
from environment import (
    NUM_DAYS,
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_availability
)
from generator import generate_tasks
from greedy import greedy_schedule
from cost import evaluate_schedule, task_slots
from search import create_initial_state, create_partial_state

EMPTY = [None] * TOTAL_SLOTS


# Checks the schedule only contains legal, non duplicated placements
def assert_valid_schedule(schedule, tasks, availability):
    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)

    assert len(schedule) == TOTAL_SLOTS

    for task_id, slots in occupied.items():
        # Only known tasks appear, and each appears exactly once
        assert task_id in by_id

        task = by_id[task_id]

        assert len(slots) == task.duration
        assert slots == list(range(slots[0], slots[0] + task.duration))

        # Inside one day and only on available slots
        assert slots[0] // SLOTS_PER_DAY == slots[-1] // SLOTS_PER_DAY

        for slot in slots:
            assert availability[slot]


def test_earliest_deadline_first():
    tasks = [
        Task(0, 1, 10, 1, "math", "early"),
        Task(1, 1, 2, 1, "math", "early"),
        Task(2, 1, 5, 1, "math", "early")
    ]

    schedule = greedy_schedule(tasks, create_availability())

    # Deadlines 2, 5, 10 -> tasks 1, 2, 0
    assert schedule[:3] == [1, 2, 0]


def test_priority_breaks_deadline_ties():
    tasks = [
        Task(0, 1, 5, 1, "math", "early"),
        Task(1, 1, 5, 4, "math", "early"),
        Task(2, 1, 5, 2, "math", "early")
    ]

    schedule = greedy_schedule(tasks, create_availability())

    # Same deadline, so highest priority goes first
    assert schedule[:3] == [1, 2, 0]


def test_task_id_breaks_remaining_ties():
    tasks = [
        Task(2, 1, 5, 3, "math", "early"),
        Task(0, 1, 5, 3, "math", "early"),
        Task(1, 1, 5, 3, "math", "early")
    ]

    schedule = greedy_schedule(tasks, create_availability())

    # Identical deadline and priority, so the lowest id goes first,
    # regardless of the order the tasks were handed in
    assert schedule[:3] == [0, 1, 2]


def test_unavailable_slots_are_respected():
    tasks = [Task(0, 1, 20, 1, "math", "early")]
    availability = create_availability()

    # Block the whole first day
    for slot in range(SLOTS_PER_DAY):
        availability[slot] = False

    schedule = greedy_schedule(tasks, availability)

    assert schedule[:SLOTS_PER_DAY] == [None] * SLOTS_PER_DAY
    assert schedule[SLOTS_PER_DAY] == 0
    assert_valid_schedule(schedule, tasks, availability)


def test_overnight_boundary_is_respected():
    tasks = [Task(0, 3, 20, 1, "math", "early")]
    availability = create_availability()

    # Slots 0 and 1 are the only starts in day 0 that fit a three slot task
    availability[0] = False
    availability[1] = False

    schedule = greedy_schedule(tasks, availability)

    # Slots 2 and 3 would run past midnight, so the task waits for day 1
    assert schedule[:4] == [None] * 4
    assert schedule[4:7] == [0, 0, 0]


def test_skips_slots_where_nothing_fits():
    tasks = [Task(0, 2, 20, 1, "math", "early")]
    availability = create_availability()

    availability[1] = False

    schedule = greedy_schedule(tasks, availability)

    # Slot 0 cannot hold the task because slot 1 is blocked, so greedy
    # advances instead of giving up, and places the task at slot 2
    assert schedule[:4] == [None, None, 0, 0]


def test_overloaded_workload_leaves_tasks_unfinished():
    # A three slot task fills all but the last slot of a day, so only one
    # fits per day and five of these ten tasks can be scheduled
    tasks = [Task(i, 3, i + 1, 1, "math", "early") for i in range(10)]

    schedule = greedy_schedule(tasks, create_availability())

    assert schedule == [
        0, 0, 0, None,
        1, 1, 1, None,
        2, 2, 2, None,
        3, 3, 3, None,
        4, 4, 4, None
    ]

    # The five most urgent tasks were the ones that made it
    assert sorted(task_slots(schedule)) == [0, 1, 2, 3, 4]
    assert_valid_schedule(schedule, tasks, create_availability())


def test_late_tasks_are_still_scheduled():
    # Deadline 1 with duration 3 can never finish on time anywhere
    hopeless = Task(0, 3, 1, 1, "math", "early")
    normal = Task(1, 1, 20, 1, "math", "early")

    schedule = greedy_schedule([hopeless, normal], create_availability())

    # Deadlines are soft, so the late task is placed first, not discarded
    assert schedule[:4] == [0, 0, 0, 1]
    assert evaluate_schedule(schedule, [hopeless, normal]) > 0


def test_empty_task_list():
    schedule = greedy_schedule([], create_availability())

    assert schedule == EMPTY


def test_no_duplicates_or_invalid_placements():
    availability = create_availability()

    # Block a few scattered slots to make the placements less trivial
    for slot in (2, 7, 8, 15):
        availability[slot] = False

    for seed in range(20):
        tasks = generate_tasks(12, seed)
        schedule = greedy_schedule(tasks, availability)

        assert_valid_schedule(schedule, tasks, availability)


def test_inputs_are_not_mutated():
    tasks = generate_tasks(8, 3)
    availability = create_availability()
    availability[5] = False

    original_tasks = list(tasks)
    original_availability = list(availability)

    greedy_schedule(tasks, availability)

    assert tasks == original_tasks
    assert availability == original_availability
    assert len(tasks) == 8


def test_integration_with_evaluate_schedule():
    tasks = generate_tasks(5, 42)
    schedule = greedy_schedule(tasks, create_availability())

    # Generated tasks:
    #   task 0 (dur 3, dl 4,  pri 1, reading, late)
    #   task 1 (dur 1, dl 8,  pri 2, reading, early)
    #   task 2 (dur 3, dl 18, pri 1, reading, late)
    #   task 3 (dur 1, dl 1,  pri 1, math,    early)
    #   task 4 (dur 3, dl 20, pri 1, reading, early)
    # Earliest deadline first gives task 3, 0, 1, 2, 4
    assert schedule == [3, 0, 0, 0, 1, 2, 2, 2, 4, 4, 4] + [None] * 9

    # Expected penalty, worked out by hand:
    #   task 3 slot 0:     ends at 1, deadline 1 -> on time, early slot    -> 0
    #   task 0 slots 1-3:  ends at 4, deadline 4 -> on time, slot 1 early  -> 1
    #   task 1 slot 4:     ends at 5, deadline 8 -> on time, early slot    -> 0
    #   task 2 slots 5-7:  ends at 8, deadline 18 -> on time, slot 5 early -> 1
    #   task 4 slots 8-10: ends at 11, deadline 20 -> on time, slot 10 late -> 1
    #   switches: math -> reading between slots 0 and 1, same day          -> 1
    #   nothing unfinished
    assert evaluate_schedule(schedule, tasks) == 0 + 1 + 0 + 1 + 1 + 1


# -------------------------------------------------------------------------
# Starting from a partial state (adaptive rescheduling)
# -------------------------------------------------------------------------

def test_explicit_initial_state_matches_the_default():
    for seed in range(5):
        tasks = generate_tasks(8, seed)
        availability = create_availability()

        assert greedy_schedule(tasks, availability, create_initial_state()) == \
            greedy_schedule(tasks, availability)


def test_partial_state_keeps_the_past_and_skips_completed_tasks():
    tasks = [
        Task(0, 1, 1, 5, "math", "early"),
        Task(1, 1, 2, 1, "math", "early"),
        Task(2, 2, 20, 1, "coding", "early")
    ]
    # Task 1 was done at slot 2; slots 0, 1 and 3 were left empty
    original = list(EMPTY)
    original[2] = 1
    original[12] = original[13] = 2

    state = create_partial_state(original, tasks, 4)
    availability = create_availability()
    availability[4] = False

    schedule = greedy_schedule(tasks, availability, state)

    # The past is untouched even though task 0 would fit at slot 0
    assert schedule[:4] == [None, None, 1, None]
    # Most urgent first from slot 5, since slot 4 is now unavailable
    assert schedule[5] == 0
    assert schedule[6:8] == [2, 2]
    assert schedule.count(1) == 1


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
