NUM_DAYS = 5
SLOTS_PER_DAY = 4
TOTAL_SLOTS = NUM_DAYS * SLOTS_PER_DAY

# Creates schedule of 20 slots with [None]
def create_schedule():
    return [None] * TOTAL_SLOTS

# Creates schedule of 20 slotes with [True] Availability
def create_availability():
    return [True] * TOTAL_SLOTS

def can_schedule(task, start, schedule, availability):
    end = start + task.duration

    # Check planning horizon
    if start < 0 or end > TOTAL_SLOTS:
        return False

    # Check the task is not already on the schedule
    if task.id in schedule:
        return False

    # Check if the task crosses into another day
    if start // SLOTS_PER_DAY != (end - 1) // SLOTS_PER_DAY:
        return False

    # Check availability and overlaps
    for slot in range(start, end):
        if not availability[slot]:
            return False

        if schedule[slot] is not None:
            return False

    return True


def place_task(task, start, schedule, availability):
    if not can_schedule(task, start, schedule, availability):
        return False

    for slot in range(start, start + task.duration):
        schedule[slot] = task.id

    return True


# Raises ValueError unless `schedule` is a legal schedule for `tasks`:
# TOTAL_SLOTS long, only known task ids, every placed task complete, in
# consecutive slots inside a single day, and (when availability is given)
# only on available slots. A task appearing twice fails the consecutive check.
def validate_schedule(schedule, tasks, availability=None):
    if len(schedule) != TOTAL_SLOTS:
        raise ValueError(f"schedule must have {TOTAL_SLOTS} slots, not {len(schedule)}")

    if availability is not None and len(availability) != TOTAL_SLOTS:
        raise ValueError(f"availability must have {TOTAL_SLOTS} slots, "
                         f"not {len(availability)}")

    by_id = {task.id: task for task in tasks}
    occupied = {}

    for slot, task_id in enumerate(schedule):
        if task_id is not None:
            occupied.setdefault(task_id, []).append(slot)

    for task_id, slots in occupied.items():
        if task_id not in by_id:
            raise ValueError(f"unknown task id {task_id!r} in the schedule")

        task = by_id[task_id]

        if slots != list(range(slots[0], slots[0] + task.duration)):
            raise ValueError(f"task {task_id} does not occupy {task.duration} "
                             f"consecutive slots (has {slots})")

        if slots[0] // SLOTS_PER_DAY != slots[-1] // SLOTS_PER_DAY:
            raise ValueError(f"task {task_id} crosses an overnight boundary")

        if availability is not None:
            for slot in slots:
                if not availability[slot]:
                    raise ValueError(f"task {task_id} occupies unavailable slot {slot}")


# Raises ValueError unless `slot` is the start of a day, or the end of the
# horizon. Replanning only happens there, so no task is ever cut in half.
def validate_day_boundary(slot):
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise ValueError(f"slot must be an integer, not {slot!r}")

    if not 0 <= slot <= TOTAL_SLOTS:
        raise ValueError(f"slot {slot} is outside 0 to {TOTAL_SLOTS}")

    if slot % SLOTS_PER_DAY != 0:
        raise ValueError(f"slot {slot} is not a day boundary")
