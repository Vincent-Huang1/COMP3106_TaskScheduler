from dataclasses import dataclass

from environment import (
    SLOTS_PER_DAY,
    TOTAL_SLOTS,
    create_schedule,
    can_schedule,
    place_task,
    validate_schedule,
    validate_day_boundary
)
from cost import (
    lateness_penalty,
    unfinished_penalty,
    preference_penalty,
    switching_penalty,
    evaluate_schedule
)


# A single search node, shared by A* and beam search.
# Everything is immutable, so successors can never disturb their parent or
# their siblings, and states can be put in sets or used as dictionary keys.
@dataclass(frozen=True)
class State:
    slot: int               # the slot we are deciding about next
    completed: frozenset    # ids of the tasks already placed
    schedule: tuple         # the 20 schedule slots
    last_category: str      # category of the adjacent task before this slot
    g: int                  # penalty accumulated so far


# Empty schedule at slot 0, nothing done and nothing paid for yet
def create_initial_state():
    return State(
        slot=0,
        completed=frozenset(),
        schedule=tuple(create_schedule()),
        last_category=None,
        g=0
    )


# Starting state for replanning at `current_slot`, which must be a day
# boundary (0, 4, ..., TOTAL_SLOTS). Work before `current_slot` is assumed done
# as planned and is kept exactly, including empty slots; everything from
# `current_slot` on is cleared so it can be planned again.
#
# g is the penalty already incurred by the finished tasks: their lateness,
# preference and switching penalties. Tasks not finished yet are not charged,
# because the search may still place them. Only when `current_slot` is the end
# of the horizon is the state terminal, and then their unfinished penalties
# are added once, exactly as get_successors does on reaching a terminal state.
def create_partial_state(original_schedule, tasks, current_slot):
    validate_day_boundary(current_slot)
    validate_schedule(original_schedule, tasks)

    # A valid schedule never has a task across a day boundary, but replanning
    # relies on it, so a task cut in two by current_slot is rejected rather
    # than silently dropped or repeated
    if 0 < current_slot < TOTAL_SLOTS:
        before, after = original_schedule[current_slot - 1], original_schedule[current_slot]

        if before is not None and before == after:
            raise ValueError(f"task {before} is only partly done at slot {current_slot}")

    partial = list(original_schedule[:current_slot]) + \
        [None] * (TOTAL_SLOTS - current_slot)
    completed = frozenset(task_id for task_id in partial if task_id is not None)
    completed_tasks = [task for task in tasks if task.id in completed]

    return State(
        slot=current_slot,
        completed=completed,
        schedule=tuple(partial),
        # A day boundary breaks the run of adjacent tasks
        last_category=None,
        g=evaluate_schedule(partial, completed_tasks)
            + terminal_cost(current_slot, completed, tasks)
    )


# The horizon is used up, so no decisions are left
def is_goal(state):
    return state.slot >= TOTAL_SLOTS


# Tasks that have not been placed yet
def pending_tasks(completed, tasks):
    return [task for task in tasks if task.id not in completed]


# The task in the slot just before `slot`, but only when that slot is on the
# same day and is not empty. A skipped slot or an overnight break returns
# None, which is what stops switching penalties from crossing them.
def adjacent_task(schedule, slot, by_id):
    if slot == 0 or slot % SLOTS_PER_DAY == 0:
        return None

    previous_id = schedule[slot - 1]

    if previous_id is None:
        return None

    return by_id.get(previous_id)


# Unfinished tasks are charged exactly once, on entering a terminal state.
# Intermediate states must not carry this cost, or the search would think
# that tasks it has not reached yet are already lost.
def terminal_cost(slot, completed, tasks):
    if slot < TOTAL_SLOTS:
        return 0

    return sum(unfinished_penalty(task) for task in pending_tasks(completed, tasks))


# One successor for every unfinished task that fits at the current slot,
# plus one for deliberately leaving the slot empty. The parent state and the
# availability list are never modified.
def get_successors(state, tasks, availability):
    if is_goal(state):
        return []

    by_id = {task.id: task for task in tasks}
    previous = adjacent_task(state.schedule, state.slot, by_id)
    successors = []

    for task in pending_tasks(state.completed, tasks):
        if not can_schedule(task, state.slot, state.schedule, availability):
            continue

        # Copy before placing, so the parent schedule stays as it was
        schedule = list(state.schedule)
        place_task(task, state.slot, schedule, availability)

        finish = state.slot + task.duration
        completed = state.completed | {task.id}

        step = (lateness_penalty(task, finish)
                + preference_penalty(task, state.slot)
                + switching_penalty(previous, task))

        successors.append(State(
            slot=finish,
            completed=completed,
            schedule=tuple(schedule),
            # A new day breaks the run of adjacent tasks
            last_category=None if finish % SLOTS_PER_DAY == 0 else task.category,
            g=state.g + step + terminal_cost(finish, completed, tasks)
        ))

    # Skipping is always offered, even when tasks do fit, because an empty
    # slot can be cheaper than a bad placement
    skipped = state.slot + 1

    successors.append(State(
        slot=skipped,
        completed=state.completed,
        schedule=state.schedule,
        last_category=None,
        g=state.g + terminal_cost(skipped, state.completed, tasks)
    ))

    return successors


# Admissible estimate of the penalty still to come.
# Every unfinished task must eventually cost either its unfinished penalty or
# at least the lateness of finishing as early as physically possible, so the
# cheaper of the two is a lower bound. Competition for slots, availability,
# overnight boundaries, preferences and switches are all ignored.
def heuristic(state, tasks):
    # A terminal state already paid its unfinished penalties inside g
    if is_goal(state):
        return 0

    total = 0

    for task in pending_tasks(state.completed, tasks):
        earliest_finish = state.slot + task.duration

        total += min(lateness_penalty(task, earliest_finish),
                     unfinished_penalty(task))

    return total


# Estimated total penalty of the best schedule through this state
def f_score(state, tasks):
    return state.g + heuristic(state, tasks)
