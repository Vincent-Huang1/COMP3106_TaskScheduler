import random
import time
from dataclasses import dataclass

from environment import (
    TOTAL_SLOTS,
    validate_schedule,
    validate_day_boundary
)
from cost import evaluate_schedule
from search import create_partial_state
from greedy import greedy_schedule
from astar import DEFAULT_TIME_LIMIT, astar_search
from beam import DEFAULT_BEAM_WIDTH, beam_search
from visualize import schedule_changes

# Standard interruption experiment: replan at the start of Wednesday (day 3)
# after two future study slots become unavailable
REPLAN_SLOT = 8
INTERRUPTED_SLOTS = 2

ALGORITHMS = ("greedy", "astar", "beam")


@dataclass(frozen=True)
class RescheduleResult:
    schedule: list              # revised 20 slot schedule
    availability: list          # availability after the interruption
    blocked_slots: tuple        # the slots the interruption made unavailable
    original_penalty: int
    revised_penalty: int
    penalty_change: int         # revised - original; positive means worse
    moved: tuple                # ids placed in both schedules, at different slots
    dropped: tuple              # ids only in the original schedule
    added: tuple                # ids only in the revised schedule
    runtime_s: float            # time to build the partial state and replan
    states_expanded: int        # None for greedy
    timed_out: bool             # None unless A* replanned


def validate_availability(availability):
    if len(availability) != TOTAL_SLOTS:
        raise ValueError(f"availability must have {TOTAL_SLOTS} slots, "
                         f"not {len(availability)}")


# Returns a copy of `availability` with `blocked_slots` made unavailable.
# Every blocked slot must be in the future (at or after `current_slot`),
# listed once, and available before the interruption.
def apply_interruption(availability, current_slot, blocked_slots):
    validate_availability(availability)
    validate_day_boundary(current_slot)

    blocked_slots = list(blocked_slots)

    if len(set(blocked_slots)) != len(blocked_slots):
        raise ValueError(f"blocked slots must be distinct: {blocked_slots}")

    updated = list(availability)

    for slot in blocked_slots:
        if isinstance(slot, bool) or not isinstance(slot, int) \
                or not 0 <= slot < TOTAL_SLOTS:
            raise ValueError(f"blocked slot {slot!r} is outside 0 to {TOTAL_SLOTS - 1}")

        if slot < current_slot:
            raise ValueError(f"blocked slot {slot} is in the past (before {current_slot})")

        if not availability[slot]:
            raise ValueError(f"blocked slot {slot} was already unavailable")

        updated[slot] = False

    return updated


# Picks `count` distinct future slots that are still available, reproducibly
# from `seed`, and blocks them. Returns (updated availability, sorted slots).
def introduce_interruption(availability, current_slot, seed, count=INTERRUPTED_SLOTS):
    validate_availability(availability)
    validate_day_boundary(current_slot)

    if count < 0:
        raise ValueError("count must not be negative")

    eligible = [slot for slot in range(current_slot, TOTAL_SLOTS) if availability[slot]]

    if len(eligible) < count:
        raise ValueError(f"only {len(eligible)} available future slots, "
                         f"cannot block {count}")

    blocked = sorted(random.Random(seed).sample(eligible, count))

    return apply_interruption(availability, current_slot, blocked), blocked


# Replans after an interruption.
#
# Everything before `current_slot` (a day boundary) is assumed to have been
# done as planned in `original_schedule`, and is kept exactly, empty slots
# included. The slots in `blocked_slots` become unavailable, and the rest of
# the week is planned again with the chosen algorithm, which may rearrange
# the future freely. The objective is the usual four penalties: moving a task
# costs nothing in itself, and moved / dropped / added are only reported.
def reschedule(original_schedule, tasks, original_availability, current_slot,
               blocked_slots, algorithm="astar", time_limit=DEFAULT_TIME_LIMIT,
               beam_width=DEFAULT_BEAM_WIDTH):
    if algorithm not in ALGORITHMS:
        raise ValueError(f"algorithm must be one of {ALGORITHMS}, not {algorithm!r}")

    # Work on copies so the caller's lists are untouched
    original_schedule = list(original_schedule)
    tasks = list(tasks)

    validate_availability(original_availability)
    validate_schedule(original_schedule, tasks, original_availability)

    availability = apply_interruption(original_availability, current_slot, blocked_slots)

    start = time.perf_counter()
    initial = create_partial_state(original_schedule, tasks, current_slot)
    states_expanded, timed_out = None, None

    if algorithm == "greedy":
        schedule = greedy_schedule(tasks, availability, initial)
    elif algorithm == "astar":
        found = astar_search(tasks, availability, time_limit, initial)
        schedule, states_expanded, timed_out = found.schedule, found.states_expanded, \
            found.timed_out
    else:
        found = beam_search(tasks, availability, beam_width, initial)
        schedule, states_expanded = found.schedule, found.states_expanded

    runtime = time.perf_counter() - start
    schedule = list(schedule)

    # The algorithms guarantee these; checked here so the change counts
    # below are always computed from two legal schedules
    validate_schedule(schedule, tasks, availability)

    if schedule[:current_slot] != original_schedule[:current_slot]:
        raise RuntimeError("replanning changed work that was already done")

    original_penalty = evaluate_schedule(original_schedule, tasks)
    revised_penalty = evaluate_schedule(schedule, tasks)
    moved, dropped, added = schedule_changes(original_schedule, schedule)

    return RescheduleResult(
        schedule=schedule,
        availability=availability,
        blocked_slots=tuple(sorted(blocked_slots)),
        original_penalty=original_penalty,
        revised_penalty=revised_penalty,
        penalty_change=revised_penalty - original_penalty,
        moved=tuple(sorted(moved)),
        dropped=tuple(sorted(dropped)),
        added=tuple(sorted(added)),
        runtime_s=runtime,
        states_expanded=states_expanded,
        timed_out=timed_out
    )
