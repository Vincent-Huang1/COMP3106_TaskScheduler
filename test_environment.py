from models import Task
from environment import (
    NUM_DAYS,
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_schedule,
    create_availability,
    can_schedule,
    place_task
)
from generator import generate_tasks
from cost import evaluate_schedule


def test_empty_schedule():
    schedule = create_schedule()

    assert len(schedule) == 20
    assert schedule == [None] * 20
    assert len(schedule) == TOTAL_SLOTS


def test_initial_availability():
    availability = create_availability()

    assert len(availability) == 20
    assert availability == [True] * 20


def test_valid_placement_accepted():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 8, 1, "math", "early")

    # Fits inside day 0
    assert can_schedule(task, 0, schedule, availability)

    # Fits inside the second half of the last day
    assert can_schedule(task, TOTAL_SLOTS - 2, schedule, availability)


def test_negative_start_rejected():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 8, 1, "math", "early")

    assert not can_schedule(task, -1, schedule, availability)
    assert not can_schedule(task, -5, schedule, availability)


def test_beyond_horizon_rejected():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 8, 1, "math", "early")

    # Would end at slot 21, one past the horizon
    assert not can_schedule(task, TOTAL_SLOTS - 1, schedule, availability)
    assert not can_schedule(task, TOTAL_SLOTS, schedule, availability)


def test_overnight_boundary_rejected():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 20, 1, "math", "early")

    # The last slot of each day cannot start a task longer than one slot
    for day in range(NUM_DAYS):
        last_slot_of_day = day * SLOTS_PER_DAY + SLOTS_PER_DAY - 1

        assert not can_schedule(task, last_slot_of_day, schedule, availability)

    # A three slot task only fits at the first two starts of a day
    long_task = Task(1, 3, 20, 1, "math", "early")

    assert can_schedule(long_task, 0, schedule, availability)
    assert can_schedule(long_task, 1, schedule, availability)
    assert not can_schedule(long_task, 2, schedule, availability)


def test_unavailable_slots_rejected():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 20, 1, "math", "early")

    availability[1] = False

    # Blocked slot is the first slot of the task, then the second
    assert not can_schedule(task, 1, schedule, availability)
    assert not can_schedule(task, 0, schedule, availability)

    # A different day is still free
    assert can_schedule(task, 4, schedule, availability)


def test_overlapping_tasks_rejected():
    schedule = create_schedule()
    availability = create_availability()
    first = Task(0, 2, 20, 1, "math", "early")
    second = Task(1, 2, 20, 1, "math", "early")

    assert place_task(first, 0, schedule, availability)

    # Fully overlapping, then partially overlapping
    assert not can_schedule(second, 0, schedule, availability)
    assert not can_schedule(second, 1, schedule, availability)

    # Starting right after the first task is fine
    assert can_schedule(second, 2, schedule, availability)


def test_deadlines_are_soft():
    schedule = create_schedule()
    availability = create_availability()

    # Deadline of 1 means only slot 0 is on time, but later slots are still legal
    task = Task(0, 2, 1, 5, "math", "early")

    assert can_schedule(task, 10, schedule, availability)
    assert place_task(task, 10, schedule, availability)
    assert schedule[10] == 0
    assert schedule[11] == 0

    # The cost function is what charges for being late, not the environment
    assert evaluate_schedule(schedule, [task]) > 0


def test_task_cannot_be_scheduled_twice():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 20, 1, "math", "early")

    assert place_task(task, 0, schedule, availability)

    # Same slots, and free slots elsewhere, are both refused
    assert not can_schedule(task, 0, schedule, availability)
    assert not can_schedule(task, 2, schedule, availability)
    assert not place_task(task, 4, schedule, availability)

    assert schedule == [0, 0] + [None] * (TOTAL_SLOTS - 2)


def test_place_task_updates_schedule():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 3, 20, 1, "math", "early")

    assert place_task(task, 4, schedule, availability)

    assert schedule[4] == 0
    assert schedule[5] == 0
    assert schedule[6] == 0

    # Exactly duration slots are written and nothing else changes
    assert schedule.count(0) == task.duration
    assert schedule[3] is None
    assert schedule[7] is None

    # place_task does not consume availability
    assert availability == [True] * TOTAL_SLOTS


def test_invalid_placement_leaves_schedule_unchanged():
    schedule = create_schedule()
    availability = create_availability()
    task = Task(0, 2, 20, 1, "math", "early")

    availability[19] = False

    # Overnight boundary, past the horizon, negative start, unavailable slot
    for start in (3, TOTAL_SLOTS - 1, -1, 18):
        assert not place_task(task, start, schedule, availability)

    assert schedule == [None] * TOTAL_SLOTS


def test_schedules_are_independent():
    first_schedule = create_schedule()
    second_schedule = create_schedule()
    first_availability = create_availability()
    second_availability = create_availability()

    assert first_schedule is not second_schedule
    assert first_availability is not second_availability

    task = Task(0, 2, 20, 1, "math", "early")

    place_task(task, 0, first_schedule, first_availability)
    first_availability[5] = False

    assert second_schedule == [None] * TOTAL_SLOTS
    assert second_availability == [True] * TOTAL_SLOTS


# Places each task at the earliest slot the environment accepts.
# This is only a fixed rule for the test, not one of the scheduling algorithms.
def place_first_fit(tasks, schedule, availability):
    for task in tasks:
        for start in range(TOTAL_SLOTS):
            if place_task(task, start, schedule, availability):
                break

    return schedule


def test_integration_generate_place_and_evaluate():
    tasks = generate_tasks(5, 42)
    schedule = create_schedule()
    availability = create_availability()

    place_first_fit(tasks, schedule, availability)

    # Every generated task fits somewhere in an empty five day schedule
    assert schedule == [0, 0, 0, 1, 2, 2, 2, 3, 4, 4, 4] + [None] * 9

    # Expected penalty, worked out by hand from the generated tasks:
    #   task 0 (dur 3, dl 4,  pri 1, reading, late)  slots 0-2: on time, 2 early slots   -> 2
    #   task 1 (dur 1, dl 8,  pri 2, reading, early) slot 3:    on time, 1 late slot     -> 1
    #   task 2 (dur 3, dl 18, pri 1, reading, late)  slots 4-6: on time, 2 early slots   -> 2
    #   task 3 (dur 1, dl 1,  pri 1, math,    early) slot 7:    ends at 8, 2*1*7 = 14
    #                                                           plus 1 late slot         -> 15
    #   task 4 (dur 3, dl 20, pri 1, reading, early) slots 8-10: on time, 1 late slot    -> 1
    #   switches: reading -> math between slots 6 and 7, same day                        -> 1
    #   nothing unfinished
    assert evaluate_schedule(schedule, tasks) == 2 + 1 + 2 + 15 + 1 + 1


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
