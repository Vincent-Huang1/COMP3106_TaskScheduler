# COMP3106_TaskScheduler

## Setup

The scheduler, search algorithms and experiments use only the Python standard
library. The figures need matplotlib:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Tests

Each test file runs on its own:

```
python3 test_beam.py
python3 test_experiments.py
.venv/bin/python test_visualize.py   # figure test is skipped without matplotlib
```

## Beam search

`beam.py` reuses the shared search state, successors and heuristic from
`search.py`. States are grouped by the slot they are deciding about, and at
each slot only the `beam_width` best states by f = g + h are expanded
(widths 10, 20 and 40 are used in the experiments). States with the same
slot, completed tasks and adjacent category are duplicates, and only the
cheapest is kept.

## Experiments

```
python3 experiments.py                          # everything, 30 scenarios per size
python3 experiments.py --scenarios 5            # quick run
python3 experiments.py --experiments comparison --widths 1 5 10 20 40 80
```

Results go to `results/`:

| File | Contents |
|---|---|
| `comparison.csv` | one row per scenario and algorithm: penalty and its parts, runtime, on-time %, unfinished tasks, states expanded, A* timeouts, gap to the A* optimum |
| `comparison_summary.csv` | means per workload size and algorithm; the beam width comparison is the `beam_*` rows |
| `ablation.csv`, `ablation_summary.csv` | plans made with the preference and / or switching penalty off, scored with the full objective |

A* and optimality gaps are included once `astar.py` provides
`astar_search(tasks, availability, time_limit)` returning `.schedule`,
`.states_expanded` and `.timed_out`.

## Figures

```
.venv/bin/python visualize.py graphs                         # graphs from results/*.csv
.venv/bin/python visualize.py schedule --size 8 --scenario 0 # every algorithm on one scenario
```

Figures go to `results/figures/`. `plot_rescheduling` draws a schedule
before and after an interruption.
