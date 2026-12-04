from environment import NUM_DAYS, SLOTS_PER_DAY

# Number of slots at the start / end of a day that count as "early" / "late"
PREFERRED_WINDOW = 2

# Penalty weights
LATENESS_WEIGHT = 2
UNFINISHED_WEIGHT = 6
PREFERENCE_WEIGHT = 1
SWITCHING_WEIGHT = 1


# Penalty for finishing a task after its deadline.
# Deadlines are exclusive, so a task that ends exactly at its deadline is on time.
def lateness_penalty(task, finish):
    return LATENESS_WEIGHT * task.priority * max(0, finish - task.deadline)


# Penalty for a task that never gets fully scheduled
def unfinished_penalty(task):
    return UNFINISHED_WEIGHT * task.priority


# Returns the period ("early" or "late") that a slot belongs to
def slot_period(slot):
    slot_in_day = slot % SLOTS_PER_DAY

    if slot_in_day < PREFERRED_WINDOW:
        return "early"

    if slot_in_day >= SLOTS_PER_DAY - PREFERRED_WINDOW:
        return "late"

    return None


# Penalty of 1 for every slot the task occupies outside its preferred period.
# A task with no "early" / "late" preference is never penalised.
def preference_penalty(task, start):
    if task.preference not in ("early", "late"):
        return 0

    penalty = 0

    for slot in range(start, start + task.duration):
        if slot_period(slot) != task.preference:
            penalty += PREFERENCE_WEIGHT

    return penalty


# Penalty for switching between task categories
def switching_penalty(previous_task, current_task):
    if previous_task is None or current_task is None:
        return 0

    if previous_task.category != current_task.category:
        return SWITCHING_WEIGHT

    return 0


# Returns {task id: [slots the task occupies, in order]}
def task_slots(schedule):
    slots = {}

    for slot, task_id in enumerate(schedule):
        if task_id is not None:
            slots.setdefault(task_id, []).append(slot)

    return slots


# Total penalty of a valid schedule.
# Completed tasks are charged lateness and preference penalties; tasks that are
# not fully scheduled are charged a single unfinished penalty instead.
def evaluate_schedule(schedule, tasks):
    by_id = {task.id: task for task in tasks}
    occupied = task_slots(schedule)
    total = 0

    for task in tasks:
        slots = occupied.get(task.id, [])

        # A task is only complete once all of its slots are on the schedule
        if len(slots) == task.duration:
            start = slots[0]
            finish = slots[-1] + 1

            total += lateness_penalty(task, finish)
            total += preference_penalty(task, start)
        else:
            total += unfinished_penalty(task)

    # Category switches, between adjacent occupied slots inside the same day
    for day in range(NUM_DAYS):
        day_start = day * SLOTS_PER_DAY

        for slot in range(day_start, day_start + SLOTS_PER_DAY - 1):
            current_id = schedule[slot]
            next_id = schedule[slot + 1]

            if current_id is None or next_id is None:
                continue

            total += switching_penalty(by_id.get(current_id), by_id.get(next_id))

    return total
