import os
import tempfile

from models import Task
from environment import TOTAL_SLOTS, create_availability
from generator import generate_tasks
from beam import beam_search
from experiments import comparison_experiment, ablation_experiment, write_csv
from visualize import (
    format_schedule,
    schedule_changes,
    parse_value,
    load_rows,
    ordered_algorithms,
    algorithm_colors
)

try:
    import matplotlib
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

TASKS = [
    Task(0, 2, 2, 1, "math", "early"),
    Task(1, 1, 1, 3, "coding", "late"),
    Task(2, 3, 20, 2, "reading", "late")
]


def example_schedule():
    schedule = [None] * TOTAL_SLOTS
    schedule[0] = schedule[1] = 0     # finishes at 2, on time
    schedule[2] = 1                   # finishes at 3, deadline 1, late
    return schedule


# -------------------------------------------------------------------------
# Text view
# -------------------------------------------------------------------------

def test_text_view_shows_tasks_blocks_and_lateness():
    availability = create_availability()
    availability[4] = False

    text = format_schedule(example_schedule(), TASKS, availability)
    lines = text.splitlines()

    assert lines[2].split() == ["Day", "1", "T0", "T0", "T1!", "--"]
    assert lines[3].split() == ["Day", "2", "##", "--", "--", "--"]
    assert "unfinished: T2" in text
    assert "! finishes after its deadline" in text


def test_text_view_has_one_row_per_day():
    tasks = generate_tasks(8, 0)
    text = format_schedule(beam_search(tasks, create_availability()).schedule, tasks)

    assert sum(1 for line in text.splitlines() if line.startswith("Day ")) == 5


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------

def test_schedule_changes():
    before = example_schedule()
    after = [None] * TOTAL_SLOTS
    after[4] = after[5] = 0           # task 0 moved
    after[8] = after[9] = after[10] = 2   # task 2 added, task 1 dropped

    moved, dropped, added = schedule_changes(before, after)

    assert moved == {0}
    assert dropped == {1}
    assert added == {2}


def test_csv_values_are_parsed_back():
    assert parse_value("") is None
    assert parse_value("12") == 12
    assert parse_value("0.25") == 0.25
    assert parse_value("True") is True
    assert parse_value("beam_10") == "beam_10"


def test_algorithms_keep_a_fixed_order():
    names = ["beam_40", "beam_80", "greedy", "beam_10", "astar", "beam_5"]

    assert ordered_algorithms(names) == ["greedy", "astar", "beam_5", "beam_10",
                                         "beam_40", "beam_80"]


def test_extra_widths_get_their_own_colors():
    colors = algorithm_colors(["greedy", "beam_10", "beam_1", "beam_80"])

    assert colors["greedy"] == algorithm_colors(["greedy"])["greedy"]
    assert len(set(colors.values())) == 4


# -------------------------------------------------------------------------
# Figures (only when matplotlib is installed)
# -------------------------------------------------------------------------

def test_every_figure_is_written():
    if not HAS_MATPLOTLIB:
        print("skipped: matplotlib is not installed")
        return

    from visualize import make_graphs, plot_schedules, plot_rescheduling

    with tempfile.TemporaryDirectory() as folder:
        write_csv(comparison_experiment([5, 8], 3, [10, 20], include_astar=False),
                  os.path.join(folder, "comparison.csv"))
        write_csv(ablation_experiment([5], 3, 10, include_astar=False),
                  os.path.join(folder, "ablation.csv"))

        figures = os.path.join(folder, "figures")
        make_graphs(folder, figures)

        tasks = generate_tasks(8, 1)
        availability = create_availability()
        schedule = beam_search(tasks, availability).schedule

        plot_schedules([("Beam", schedule, availability)], tasks,
                       os.path.join(figures, "schedule.png"))

        blocked = list(availability)
        blocked[9] = blocked[10] = False
        replanned = beam_search(tasks, blocked).schedule

        plot_rescheduling(schedule, replanned, tasks, availability, blocked,
                          os.path.join(figures, "rescheduling.png"))

        expected = ["penalty_comparison.png", "runtime_comparison.png",
                    "task_completion.png", "beam_width_comparison.png",
                    "ablation_beam_10.png", "schedule.png", "rescheduling.png"]

        for name in expected:
            assert os.path.getsize(os.path.join(figures, name)) > 0, name


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
