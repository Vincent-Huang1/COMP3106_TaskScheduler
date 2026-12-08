# COMP3106_TaskScheduler

## Setup

The scheduler, search algorithms and experiments use only the Python standard
library. The figures need matplotlib:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Tests

Run the whole suite with pytest:

```
python3 -m pytest
```

Each test file also runs on its own, e.g.:

```
python3 test_astar.py
python3 test_beam.py
python3 test_experiments.py
python3 test_integration.py          # every algorithm on the same seeded workloads
python3 test_reschedule.py           # partial states, interruptions, replanning
.venv/bin/python test_visualize.py   # figure tests are skipped without matplotlib
```

`test_integration.py` runs greedy, A* and beam search (widths 10, 20, 40)
on the same seeded 5, 8 and 12 task workloads, with full availability and
with blocked slots. It checks every schedule is legal, that reported
penalties match `evaluate_schedule`, that nothing beats a proven A*
optimum, and it runs the experiment, ablation and figure pipeline end to end.

## Beam search

`beam.py` reuses the shared search state, successors and heuristic from
`search.py`. At each slot only the `beam_width` best states by f = g + h are
expanded (widths 10, 20 and 40 are used in the experiments). States with
the same slot, completed tasks and adjacent category are duplicates, and
only the cheapest is kept.

States are grouped by the time slot they are deciding about, not by search
depth (the number of decisions made). Task durations vary from 1 to 3 slots,
so after the same number of decisions two states can be at very different
points in the week, and their f scores are not fairly comparable. Grouping
by slot means every state in a beam has the same amount of the week left.

## A* search

`astar.py` provides `astar_search(tasks, availability, time_limit=10)`,
returning an `AStarResult` with `schedule`, `penalty`, `states_expanded` and
`timed_out`. It uses the same successors and admissible heuristic as beam
search, with a `heapq` frontier ordered by f, then more completed tasks,
then lower g, then insertion order.

- The greedy schedule is the starting incumbent. States whose f is at least
  the incumbent penalty are pruned, and the search stops once the lowest f
  in the frontier reaches it, which proves the incumbent optimal.
- States with the same slot, completed tasks and adjacent category are
  equivalent; only the cheapest path to each is kept (stale queue entries
  are skipped).
- The time limit covers the greedy start and the search. If it runs out,
  the best complete schedule found so far is returned with
  `timed_out=True`. `timed_out=False` always means the result is optimal.
- `states_expanded` counts states whose successors were generated, the same
  as beam search.

## Experiments

```
python3 experiments.py                          # everything, 30 scenarios per size
python3 experiments.py --scenarios 5            # quick run
python3 experiments.py --experiments comparison --widths 1 5 10 20 40 80
python3 experiments.py --experiments rescheduling --scenarios 3   # rescheduling only
```

Results go to `results/`:

| File | Contents |
|---|---|
| `comparison.csv` | one row per scenario and algorithm: penalty and its parts, runtime, on-time %, unfinished tasks, states expanded, A* timeouts, gap to the A* optimum |
| `comparison_summary.csv` | means per workload size and algorithm; the beam width comparison is the `beam_*` rows |
| `ablation.csv`, `ablation_summary.csv` | plans made with the preference and / or switching penalty off, scored with the full objective |
| `rescheduling.csv` | one row per scenario and algorithm: blocked slots, how many originally occupied slots they hit, original and revised penalty, signed change, replanning runtime, states expanded, original and replanning A* timeouts, tasks moved / dropped / added, on-time % and unfinished tasks before and after |
| `rescheduling_summary.csv` | means per workload size and algorithm |

Every comparison runs five configurations: greedy, A* and beam search at
widths 10, 20 and 40. Optimality gaps are measured against A* only in
scenarios where A* finished inside its time limit (10 s); otherwise they are
left blank. Pass `--no-astar` to leave A* out.

## Adaptive rescheduling

`reschedule.py` simulates an interruption part way through the week and
replans the rest of it with greedy, A* or beam search.

```python
from reschedule import introduce_interruption, reschedule

_, blocked = introduce_interruption(availability, current_slot=8, seed=1)
result = reschedule(original_schedule, tasks, availability, 8, blocked,
                    algorithm="astar")   # or "greedy", "beam" (beam_width=...)
```

Assumptions:

- **Replanning happens at a day boundary** (slot 0, 4, 8, 12, 16 or 20). Tasks
  never cross the night, so no task is ever half done when replanning starts.
  Other slots are rejected. The standard experiment replans at slot 8, the
  start of day 3 (Wednesday).
- Work before the replanning slot is assumed done exactly as planned. Those
  slots, empty ones included, are never changed, and tasks finished there
  are never scheduled again.
- The interruption makes two distinct future slots unavailable. They are
  drawn reproducibly from the slots that were still available
  (`introduce_interruption`), or given explicitly (`apply_interruption`).
- The rest of the week may be rearranged freely. The objective is the usual
  four penalties; moving a task costs nothing. Moved, dropped (planned
  before, unfinished after) and added (unfinished before, planned after)
  tasks are reported as metrics only.

`search.create_partial_state(schedule, tasks, slot)` builds the starting
state: the past is kept, the future cleared, and g is the penalty the
finished tasks have already incurred. `greedy_schedule`, `astar_search` and
`beam_search` all accept it as `initial_state=` and otherwise behave as
before. A* still returns a proven optimum, or the greedy plan from the same
state if it runs out of time, so the past is kept either way.

In the rescheduling experiment each algorithm replans **its own** original
schedule, with the same two blocked slots for every algorithm in a
scenario. Different algorithms usually finish different work in the first
two days, so the rows measure each algorithm's end-to-end adaptation, not
identical replanning problems. Scenarios where the interruption only hits
empty slots are kept (`affected_slots` is 0). Since a proven optimal plan
only loses slots, A*'s revised penalty can never be lower than its original
one. Greedy's sometimes is, because greedy's first plan was not optimal.

## Figures

```
.venv/bin/python visualize.py graphs                         # graphs from results/*.csv
.venv/bin/python visualize.py schedule --size 8 --scenario 0 # every algorithm on one scenario
.venv/bin/python visualize.py reschedule --size 12 --scenario 1 --algorithm astar
```

Figures go to `results/figures/`. `reschedule` draws one algorithm's
schedule before and after the scenario's interruption (`--algorithm` is
`greedy`, `astar` or `beam_<width>`), with the interrupted slots hatched
and moved tasks labelled. `graphs` also draws `rescheduling_summary.png`
when `rescheduling.csv` exists.
