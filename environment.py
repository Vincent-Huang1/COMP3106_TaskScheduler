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
