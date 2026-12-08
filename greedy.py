from environment import (
    TOTAL_SLOTS,
    create_schedule,
    can_schedule,
    place_task
)


# Sort key for the greedy choice: earliest deadline first, then higher
# priority, then lower task id so that ties are broken deterministically.
def selection_key(task):
    return (task.deadline, -task.priority, task.id)


# Earliest deadline first baseline.
# Walks the planning horizon one slot at a time and places the most urgent
# task that fits at the current slot. Deadlines are soft, so a task that can
# only finish late is still scheduled.
#
# With an `initial_state` (a search State, e.g. from create_partial_state)
# the slots it has already decided are kept, its completed tasks are left
# out, and the walk starts at its slot.
#
# `trace` is an optional search_trace.SearchTrace that records each slot's
# decision; it never changes one.
def greedy_schedule(tasks, availability, initial_state=None, trace=None):
    # Work on copies so the caller's task list and availability are untouched
    availability = list(availability)

    if initial_state is None:
        schedule = create_schedule()
        remaining = list(tasks)
        slot = 0
    else:
        schedule = list(initial_state.schedule)
        remaining = [task for task in tasks if task.id not in initial_state.completed]
        slot = initial_state.slot

    while slot < TOTAL_SLOTS and remaining:
        feasible = [task for task in remaining
                    if can_schedule(task, slot, schedule, availability)]

        # Nothing fits here, so leave the slot empty and try the next one.
        # Later slots may still fit a task, so we do not stop early.
        if not feasible:
            if trace is not None:
                trace.greedy_slot(slot, remaining, [], None, schedule)

            slot += 1
            continue

        chosen = min(feasible, key=selection_key)

        place_task(chosen, slot, schedule, availability)

        if trace is not None:
            trace.greedy_slot(slot, remaining, sorted(feasible, key=selection_key),
                              chosen, schedule)

        remaining.remove(chosen)
        slot += chosen.duration

    if trace is not None:
        trace.greedy_finish(schedule)

    return schedule
