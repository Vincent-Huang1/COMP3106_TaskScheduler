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
def greedy_schedule(tasks, availability):
    schedule = create_schedule()

    # Work on copies so the caller's task list and availability are untouched
    remaining = list(tasks)
    availability = list(availability)

    slot = 0

    while slot < TOTAL_SLOTS and remaining:
        feasible = [task for task in remaining
                    if can_schedule(task, slot, schedule, availability)]

        # Nothing fits here, so leave the slot empty and try the next one.
        # Later slots may still fit a task, so we do not stop early.
        if not feasible:
            slot += 1
            continue

        chosen = min(feasible, key=selection_key)

        place_task(chosen, slot, schedule, availability)
        remaining.remove(chosen)
        slot += chosen.duration

    return schedule
