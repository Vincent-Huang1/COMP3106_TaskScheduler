from models import Task
from environment import create_schedule, create_availability, place_task
from cost import (
    lateness_penalty,
    unfinished_penalty,
    preference_penalty,
    switching_penalty,
    evaluate_schedule
)


# Builds a schedule by placing (task, start) pairs with the existing environment code
def build_schedule(placements):
    schedule = create_schedule()
    availability = create_availability()

    for task, start in placements:
        assert place_task(task, start, schedule, availability)

    return schedule


def test_lateness_penalty():
    task = Task(0, 2, 4, 3, "math", "any")

    # Deadlines are exclusive, so finishing early or exactly on the deadline is free
    assert lateness_penalty(task, 2) == 0
    assert lateness_penalty(task, 4) == 0

    # Two slots late, priority 3 -> 2 * 3 * 2
    assert lateness_penalty(task, 6) == 12


def test_unfinished_penalty():
    assert unfinished_penalty(Task(0, 2, 4, 5, "math", "any")) == 30
    assert unfinished_penalty(Task(1, 1, 4, 1, "essay", "any")) == 6


def test_preference_penalty():
    early_task = Task(0, 2, 20, 1, "math", "early")
    late_task = Task(1, 2, 20, 1, "math", "late")
    any_task = Task(2, 2, 20, 1, "math", "any")

    # Slots 0 and 1 are early, slots 2 and 3 are late (first day)
    assert preference_penalty(early_task, 0) == 0
    assert preference_penalty(early_task, 2) == 2
    assert preference_penalty(late_task, 2) == 0

    # Straddles the middle of the day: slot 1 is early, slot 2 is late
    assert preference_penalty(late_task, 1) == 1

    # Preferences repeat every day, slot 4 is the start of day 1
    assert preference_penalty(early_task, 4) == 0
    assert preference_penalty(early_task, 6) == 2

    # No preference is never penalised
    assert preference_penalty(any_task, 2) == 0


def test_switching_penalty():
    math = Task(0, 1, 20, 1, "math", "any")
    other_math = Task(1, 1, 20, 1, "math", "any")
    essay = Task(2, 1, 20, 1, "essay", "any")

    assert switching_penalty(math, other_math) == 0
    assert switching_penalty(math, essay) == 1

    # Nothing to switch away from at the start of a day
    assert switching_penalty(None, essay) == 0


def test_evaluate_early_completion():
    task = Task(0, 2, 4, 3, "math", "early")
    schedule = build_schedule([(task, 0)])

    # On time, in its preferred period, no switches
    assert evaluate_schedule(schedule, [task]) == 0


def test_evaluate_late_completion():
    task = Task(0, 2, 2, 3, "math", "any")
    schedule = build_schedule([(task, 2)])

    # Finishes at slot 4 with a deadline of 2 -> 2 * 3 * 2
    assert evaluate_schedule(schedule, [task]) == 12


def test_evaluate_unfinished_task():
    placed = Task(0, 2, 20, 1, "math", "any")
    unplaced = Task(1, 3, 20, 4, "essay", "any")
    schedule = build_schedule([(placed, 0)])

    # The unfinished task is charged once: 6 * 4
    assert evaluate_schedule(schedule, [placed, unplaced]) == 24


def test_evaluate_preference_violation():
    task = Task(0, 2, 20, 1, "math", "early")
    schedule = build_schedule([(task, 2)])

    # Both slots fall in the late half of the day
    assert evaluate_schedule(schedule, [task]) == 2


def test_evaluate_category_switch():
    math = Task(0, 2, 20, 1, "math", "any")
    essay = Task(1, 2, 20, 1, "essay", "any")
    schedule = build_schedule([(math, 0), (essay, 2)])

    # One switch, between slots 1 and 2
    assert evaluate_schedule(schedule, [math, essay]) == 1


def test_evaluate_switches_only_within_a_day():
    math = Task(0, 2, 20, 1, "math", "any")
    essay = Task(1, 2, 20, 1, "essay", "any")
    schedule = build_schedule([(math, 2), (essay, 4)])

    # Slots 3 and 4 are adjacent but sit on different days
    assert evaluate_schedule(schedule, [math, essay]) == 0


def test_evaluate_switches_need_adjacent_slots():
    math = Task(0, 1, 20, 1, "math", "any")
    essay = Task(1, 1, 20, 1, "essay", "any")
    schedule = build_schedule([(math, 0), (essay, 2)])

    # Slot 1 is empty, so the two tasks are not adjacent
    assert evaluate_schedule(schedule, [math, essay]) == 0


def test_evaluate_all_penalties_together():
    on_time = Task(0, 2, 2, 2, "math", "early")
    late = Task(1, 2, 2, 1, "essay", "early")
    unfinished = Task(2, 1, 20, 3, "code", "any")
    schedule = build_schedule([(on_time, 0), (late, 2)])

    # lateness 4 + preference 2 + unfinished 18 + one switch 1
    assert evaluate_schedule(schedule, [on_time, late, unfinished]) == 25


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
