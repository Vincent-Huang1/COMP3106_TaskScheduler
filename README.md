# COMP3106_TaskScheduler

## Setup

The scheduler, search algorithms and experiments use only the Python standard
library. The figures need matplotlib:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Demo GUI

An interactive, local web interface for presenting the project. It needs
nothing beyond the Python standard library: no install step, no build step,
no internet connection.

```
python3 demo.py                    # starts http://127.0.0.1:8765 and opens the browser
python3 demo.py --port 9000        # another port (the next free one is tried if it is taken)
python3 demo.py --no-browser       # start the server only
python3 demo.py --results-root DIR # read experiment CSVs from DIR/results*/ instead
```

Stop it with Ctrl+C. It listens on 127.0.0.1 only.

### Architecture

```
demo.py              starts the server
gui/server.py        standard-library HTTP server: static files + JSON endpoints
gui/api.py           validates requests and calls the project's modules
gui/static/          HTML, CSS and plain JavaScript modules (no framework)
search_trace.py      optional recorder for the Search Explorer
```

Every schedule, penalty, metric and search event in the interface is
computed by the existing Python code (`generator`, `cost`, `greedy`, `astar`,
`beam`, `reschedule`, `experiments`). The JavaScript only draws what the API
returns; it contains no scheduling logic. Penalty breakdowns per task are
derived from `cost.py` and always sum to `evaluate_schedule`.

### Views

- **Planner**: generate a 5, 8 or 12 task workload from a seed, block or
  unblock slots by clicking them, and compare greedy, A* and beam search on
  the same tasks. Shows the week calendar (hover a task for its penalty
  contributions), the task list, and a comparison table with the penalty
  breakdown, optimality gap, on-time rate, states expanded and runtime. A*
  is marked "Proven optimal" or "Timed out".
- **Search Explorer**: replays an instrumented run step by step (play,
  pause, step, jump, speed, timeline; Space and arrow keys work).
  Greedy shows each slot's feasible tasks and its earliest-deadline choice.
  A* shows the expanded state with g + h = f, its successors and what
  happened to each (queued, dominated, pruned, new incumbent), the lowest-f
  part of the frontier, and a chart of f against the incumbent that ends
  where optimality is proven (or where the time limit ran out). Beam search
  shows the slot buckets, the ranked candidates with the width cut,
  merged duplicates and the states dropped. Any listed state can be
  clicked to inspect its partial schedule.
- **Rescheduling**: pick which algorithm made the original plan, which one
  replans, and the day boundary to replan from; then click two future slots
  (or draw them from a seed) and press Replan. This calls
  `reschedule.reschedule()` and animates the real difference: interrupted
  slots, moved tasks, dropped and added tasks. Elapsed days are locked and
  cannot be interrupted. Before and after can be shown side by side.
- **Experiments**: charts and tables of the CSV files `experiments.py`
  writes, using its own summaries. Folders with fewer than 30 scenarios per
  size are labelled as smoke tests. The view never runs experiments itself;
  with no CSV files it shows the commands below.

### Presets

The sidebar holds four presets that load a scenario and the matching view.
Their outcomes are computed live each time; the reference values in
`gui/api.py` are only used to say whether the live result matches them.

1. Small educational workload: 5 tasks, seed 5000, opens the Search Explorer.
2. Beam search limitations: 12 tasks, seed 12000, beam widths 10, 20, 40 and 160.
3. Intelligent scheduling improvement: 12 tasks, seed 12001, greedy against A* and beam.
4. Adaptive rescheduling: 12 tasks, seed 12001, replan from Wednesday (slot 8)
   with interruption seed 12501 (the workload seed + 500, as in `experiments.py`).

### Experiment results for the Experiments view

```
python3 experiments.py --scenarios 3 --out results_smoke   # quick smoke test
python3 experiments.py                                      # final run, 30 scenarios per size
```

The view reads `results/` and every `results_*/` folder; reload the view
after a run.

### Search instrumentation

`greedy_schedule`, `astar_search` and `beam_search` accept an optional
`trace` argument (default `None`). With no trace, each hook is a single
`if trace is not None` check, so results and runtimes are unchanged
(benchmarked: no measurable difference). When a `SearchTrace` is passed,
the algorithms report events as they happen: no event is reconstructed or
simulated afterwards, and tracing does not change the objective, the
heuristic or any ranking (`test_search_trace.py` checks traced and
untraced runs return identical results).

Limitations of the visualization:

- Traces are bounded. The first 400 steps are recorded in full, at most
  40 successors or candidates per step are listed, and later steps are
  kept only as totals (plus up to 20,000 expansion f values for the A* chart).
  The Explorer says when this happens.
- Runtimes in the Explorer come from the instrumented run and are slower
  than normal; the Planner and Rescheduling views report uninstrumented
  runtimes.
- A* frontier lists show the lowest-f open states after each expansion,
  not the whole queue.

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
python3 test_search_trace.py         # tracing never changes results; trace invariants
python3 test_gui_api.py              # GUI API matches the core modules; HTTP server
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
