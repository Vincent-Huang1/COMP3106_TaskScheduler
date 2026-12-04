from models import Task
from environment import TOTAL_SLOTS
from generator import (
    generate_tasks,
    MIN_DURATION,
    MAX_DURATION,
    MIN_DEADLINE,
    MAX_DEADLINE,
    MIN_PRIORITY,
    MAX_PRIORITY,
    CATEGORIES,
    PREFERENCES,
    WORKLOAD_SIZES
)


def test_reproducible_with_same_seed():
    assert generate_tasks(8, 42) == generate_tasks(8, 42)


def test_different_seeds_differ():
    # Not guaranteed in theory, but 8 tasks make a collision very unlikely
    assert generate_tasks(8, 1) != generate_tasks(8, 2)


def test_unique_sequential_ids():
    tasks = generate_tasks(12, 7)
    ids = [task.id for task in tasks]

    assert ids == list(range(12))
    assert len(set(ids)) == len(ids)


def test_task_counts():
    for num_tasks in WORKLOAD_SIZES:
        assert len(generate_tasks(num_tasks, 0)) == num_tasks

    assert generate_tasks(0, 0) == []


def test_returns_task_objects():
    for task in generate_tasks(5, 3):
        assert isinstance(task, Task)


def test_properties_in_range():
    # Several seeds, so the ranges are checked over a decent number of tasks
    for seed in range(20):
        for task in generate_tasks(12, seed):
            assert MIN_DURATION <= task.duration <= MAX_DURATION
            assert MIN_DEADLINE <= task.deadline <= MAX_DEADLINE
            assert MIN_PRIORITY <= task.priority <= MAX_PRIORITY
            assert task.category in CATEGORIES
            assert task.preference in PREFERENCES


def test_deadlines_fit_the_planning_horizon():
    assert MAX_DEADLINE == TOTAL_SLOTS

    for task in generate_tasks(12, 5):
        assert task.deadline <= TOTAL_SLOTS


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
