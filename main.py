from models import Task
from environment import (
    create_schedule,
    create_availability,
    can_schedule,
    place_task
)

schedule = create_schedule()
availability = create_availability()

task = Task(0, 2, 8, 5, "math", "early")

print(can_schedule(task, 0, schedule, availability))
print(can_schedule(task, 3, schedule, availability))

availability[5] = False

print(can_schedule(task, 4, schedule, availability))

place_task(task, 0, schedule, availability)

print(can_schedule(task, 0, schedule, availability))
print(schedule)
