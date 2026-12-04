import random

from models import Task
from environment import TOTAL_SLOTS

# Ranges for the randomly generated task properties
MIN_DURATION = 1
MAX_DURATION = 3

MIN_DEADLINE = 1
MAX_DEADLINE = TOTAL_SLOTS

MIN_PRIORITY = 1
MAX_PRIORITY = 5

CATEGORIES = ["math", "coding", "reading"]
PREFERENCES = ["early", "late"]

# Workload sizes used in the experiments
WORKLOAD_SIZES = [5, 8, 12]


# Builds a list of random tasks with sequential ids starting from 0.
# The same seed always produces the same list of tasks.
def generate_tasks(num_tasks, seed):
    rng = random.Random(seed)
    tasks = []

    for task_id in range(num_tasks):
        duration = rng.randint(MIN_DURATION, MAX_DURATION)
        deadline = rng.randint(MIN_DEADLINE, MAX_DEADLINE)
        priority = rng.randint(MIN_PRIORITY, MAX_PRIORITY)
        category = rng.choice(CATEGORIES)
        preference = rng.choice(PREFERENCES)

        tasks.append(Task(task_id, duration, deadline, priority, category, preference))

    return tasks
