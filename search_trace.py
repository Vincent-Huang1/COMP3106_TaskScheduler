# Optional instrumentation for the search algorithms.
#
# greedy_schedule, astar_search and beam_search accept `trace=None`. With the
# default they behave and perform exactly as before: every hook call sits
# behind an `if trace is not None` check. Passing a SearchTrace records the
# decisions the algorithm actually makes, for the GUI's Search Explorer.
#
# Recording is bounded. The first `max_steps` steps (greedy slots, A*
# expansions, beam slots) are kept in full; after that only running totals
# are updated, and `truncated` says how many steps were left out. Lists
# inside a step (successors, frontier, beam candidates) are capped at
# `max_items`, again with the full counts kept alongside.
#
# Nothing here changes a decision. The hooks only read the states and data
# structures they are given.

import heapq

from cost import evaluate_schedule
from search import heuristic, is_goal
from beam import equivalence_key as beam_key

DEFAULT_MAX_STEPS = 400
DEFAULT_MAX_ITEMS = 40
MAX_BOUND_POINTS = 20000    # A* (expansion, f) points kept for the bound chart


class SearchTrace:
    def __init__(self, tasks, max_steps=DEFAULT_MAX_STEPS, max_items=DEFAULT_MAX_ITEMS):
        self.tasks = list(tasks)
        self.max_steps = max_steps
        self.max_items = max_items

        self.algorithm = None
        self.steps = []             # detailed steps, at most max_steps
        self.truncated = 0          # steps seen but not kept in detail
        self.totals = {}            # running counts, always complete
        self.nodes = []             # node table, indexed by node id
        self.node_ids = {}          # State -> node id
        self.result = None          # how the search ended

        # A* only
        self.start = None
        self.proof = None           # set when the incumbent is proven optimal by the bound
        self.incumbents = []        # every incumbent improvement
        self.bound_points = []      # (expansion number, f) of each expansion
        self.pending = None         # expansion being recorded
        self.stale_since_last = 0

    # ---------------------------------------------------------------------
    # Shared helpers
    # ---------------------------------------------------------------------

    def count(self, name, amount=1):
        self.totals[name] = self.totals.get(name, 0) + amount

    def recording(self):
        return len(self.steps) < self.max_steps

    # Registers a search state once and returns its id. States are frozen
    # and hashable, so equal states share one node.
    def node(self, state, parent=None):
        node_id = self.node_ids.get(state)

        if node_id is not None:
            return node_id

        h = heuristic(state, self.tasks)
        node_id = len(self.nodes)
        self.node_ids[state] = node_id
        self.nodes.append({
            "id": node_id,
            "parent": None if parent is None else self.node(parent),
            "slot": state.slot,
            "g": state.g,
            "h": h,
            "f": state.g + h,
            "completed": sorted(state.completed),
            "schedule": list(state.schedule),
            "last_category": state.last_category,
            "terminal": is_goal(state)
        })

        return node_id

    def keep(self, step):
        if self.recording():
            step["index"] = len(self.steps)
            self.steps.append(step)
        else:
            self.truncated += 1

    # ---------------------------------------------------------------------
    # Greedy
    # ---------------------------------------------------------------------

    # One slot of the greedy walk. `ranked` is the feasible tasks in greedy's
    # own selection order, so ranked[0] is the task it places.
    def greedy_slot(self, slot, remaining, ranked, chosen, schedule):
        self.algorithm = "greedy"
        self.count("slots")
        self.count("placed" if chosen is not None else "skipped")

        self.keep({
            "type": "greedy",
            "slot": slot,
            "pending": [task.id for task in remaining],
            "feasible": [task.id for task in ranked],
            "chosen": None if chosen is None else chosen.id,
            "schedule": list(schedule)
        })

    def greedy_finish(self, schedule):
        self.result = {"schedule": list(schedule),
                       "penalty": evaluate_schedule(schedule, self.tasks),
                       "reason": "complete"}

    # ---------------------------------------------------------------------
    # A*
    # ---------------------------------------------------------------------

    def astar_start(self, initial, incumbent_schedule, incumbent_penalty):
        self.algorithm = "astar"
        self.start = {
            "node": self.node(initial),
            "incumbent": incumbent_penalty,
            "incumbent_schedule": list(incumbent_schedule)
        }
        self.incumbents.append({"expansion": 0, "penalty": incumbent_penalty,
                                "source": "greedy", "schedule": list(incumbent_schedule)})

    def astar_stale(self):
        self.count("stale_skipped")
        self.stale_since_last += 1

    def astar_bound(self, lowest_f, incumbent_penalty):
        self.proof = {"reason": "bound", "lowest_f": lowest_f, "incumbent": incumbent_penalty}

    def astar_expand(self, state, f, incumbent_penalty, frontier_size):
        self.count("expanded")
        expansion = self.totals["expanded"]

        if len(self.bound_points) < MAX_BOUND_POINTS:
            self.bound_points.append((expansion, f))

        self.pending = None

        if self.recording():
            self.pending = {
                "type": "expand",
                "expansion": expansion,
                "node": self.node(state),
                "f": f,
                "incumbent_before": incumbent_penalty,
                "frontier_size_before": frontier_size,
                "stale_skipped": self.stale_since_last,
                "successors": [],
                "successor_counts": {}
            }
        else:
            self.truncated += 1

        self.stale_since_last = 0

    # outcome: queued, cheaper_path (a cheaper path to an equivalent state already seen),
    # dominated, pruned (f >= incumbent), improved (new incumbent), terminal
    def astar_successor(self, parent, successor, outcome, f):
        self.count(outcome)

        if outcome == "improved":
            self.incumbents.append({"expansion": self.totals["expanded"], "penalty": successor.g,
                                    "source": "search", "schedule": list(successor.schedule)})

        if self.pending is None:
            return

        counts = self.pending["successor_counts"]
        counts[outcome] = counts.get(outcome, 0) + 1

        if len(self.pending["successors"]) < self.max_items:
            self.pending["successors"].append({
                "node": self.node(successor, parent),
                "outcome": outcome,
                "f": f
            })

    # Called once every successor of the expansion has been handled
    def astar_expanded(self, frontier, best_g, key, incumbent_penalty):
        if self.pending is None:
            return

        live = (entry for entry in frontier if entry[2] <= best_g[key(entry[4])])
        top = heapq.nsmallest(min(self.max_items, 10), live)

        self.pending["frontier"] = [self.node(entry[4]) for entry in top]
        self.pending["frontier_size"] = len(frontier)
        self.pending["incumbent"] = incumbent_penalty
        self.steps.append(self.pending)
        self.pending["index"] = len(self.steps) - 1
        self.pending = None

    def astar_finish(self, schedule, penalty, states_expanded, timed_out):
        # An expansion cut short by the time limit is kept as it was
        if self.pending is not None:
            self.pending["interrupted"] = True
            self.pending["frontier"] = []
            self.pending["incumbent"] = penalty
            self.steps.append(self.pending)
            self.pending["index"] = len(self.steps) - 1
            self.pending = None

        proof = self.proof

        if timed_out:
            reason = "timeout"
        elif proof is not None:
            reason = "bound"
        else:
            reason = "exhausted"

        self.result = {
            "schedule": list(schedule),
            "penalty": penalty,
            "states_expanded": states_expanded,
            "timed_out": timed_out,
            "reason": reason,
            "lowest_f": proof["lowest_f"] if proof else None
        }

    # ---------------------------------------------------------------------
    # Beam search
    # ---------------------------------------------------------------------

    # One slot of beam search. `candidates` is every state waiting at the
    # slot, `ranking` the duplicate-free candidates in beam order (computed
    # by beam.select_beam itself), and `beam` the states actually kept.
    def beam_slot(self, slot, candidates, ranking, beam, beam_width):
        self.algorithm = "beam"
        self.count("slots")

        in_ranking = {id(state) for state in ranking}
        survivor = {}

        for state in ranking:
            survivor[beam_key(state)] = state

        duplicates = [state for state in candidates if id(state) not in in_ranking]
        dropped = len(ranking) - len(beam)

        self.count("candidates", len(candidates))
        self.count("duplicates", len(duplicates))
        self.count("dropped_by_width", dropped)
        self.count("kept", len(beam))

        self.pending = None

        if not self.recording():
            self.truncated += 1
            return

        self.pending = {
            "type": "slot",
            "slot": slot,
            "beam_width": beam_width,
            "candidates": len(candidates),
            "duplicates_removed": len(duplicates),
            "dropped_by_width": dropped,
            "kept": len(beam),
            "ranked": [{"node": self.node(state), "rank": rank, "kept": rank < len(beam)}
                       for rank, state in enumerate(ranking[:self.max_items])],
            "duplicates": [{"node": self.node(state),
                            "kept_instead": self.node(
                                survivor[beam_key(state)])}
                           for state in duplicates[:self.max_items]],
            "expansions": []
        }

    def beam_expand(self, state, successors):
        self.count("expanded")

        if self.pending is None:
            return

        self.pending["expansions"].append({
            "node": self.node(state),
            "successors": [{"node": self.node(successor, state), "slot": successor.slot}
                           for successor in successors[:self.max_items]],
            "successor_count": len(successors)
        })

    def beam_slot_done(self, waiting):
        if self.pending is None:
            return

        self.pending["buckets"] = [len(bucket) for bucket in waiting]
        self.keep(self.pending)
        self.pending = None

    def beam_finish(self, best, terminal_count, states_expanded):
        self.result = {
            "node": self.node(best),
            "schedule": list(best.schedule),
            "penalty": best.g,
            "states_expanded": states_expanded,
            "terminal_states": terminal_count,
            "reason": "complete"
        }

    # ---------------------------------------------------------------------
    # Output
    # ---------------------------------------------------------------------

    def to_dict(self):
        data = {
            "algorithm": self.algorithm,
            "max_steps": self.max_steps,
            "max_items": self.max_items,
            "steps": self.steps,
            "truncated": self.truncated,
            "totals": dict(self.totals),
            "nodes": self.nodes,
            "result": self.result
        }

        if self.algorithm == "astar":
            data["start"] = self.start
            data["incumbents"] = self.incumbents
            data["bound_points"] = self.bound_points

        return data
