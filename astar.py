import heapq
import time
from dataclasses import dataclass

from cost import evaluate_schedule
from greedy import greedy_schedule
from search import (
    create_initial_state,
    get_successors,
    is_goal,
    f_score
)

DEFAULT_TIME_LIMIT = 10   # seconds


@dataclass(frozen=True)
class AStarResult:
    schedule: list          # the 20 schedule slots, like greedy_schedule returns
    penalty: int            # total penalty of that schedule
    states_expanded: int    # states whose successors were generated
    timed_out: bool         # True when optimality was not proven in time


# Two states at the same slot with the same completed tasks and the same
# adjacent category face exactly the same future, whatever was placed before.
# The full schedule is deliberately left out: different pasts with the same
# key would otherwise be searched again and again.
def equivalence_key(state):
    return (state.slot, state.completed, state.last_category)


# Priority queue entry. Lowest f first; on equal f the state that has placed
# more tasks, then the lower g. The insertion counter is unique, so ties end
# there and heapq never has to compare two State objects.
def queue_entry(state, tasks, counter):
    return (f_score(state, tasks), -len(state.completed), state.g, counter, state)


# True when no equivalent state has been reached with an equal or lower g.
# A strictly cheaper path to a known key is accepted, so it can be explored again.
def is_new_or_cheaper(state, best_g):
    key = equivalence_key(state)

    return key not in best_g or state.g < best_g[key]


# A* over the shared search space, with the greedy schedule as the starting
# incumbent (an upper bound on the optimum).
#
# The heuristic in search.py is admissible, so f never overestimates the best
# penalty through a state. A state with f >= incumbent therefore cannot lead
# to a strictly better schedule and is pruned. Search ends with a proven
# optimum when the frontier runs out or its lowest f reaches the incumbent.
#
# The time limit covers the greedy start and the search. If it runs out
# first, the incumbent is returned with timed_out=True. The incumbent is
# always a complete, legal schedule, never a partial search state.
#
# With an `initial_state` (from create_partial_state) the search and the
# greedy incumbent both start from it, so the work it has already decided is
# kept in every schedule returned, and the penalty covers past and future.
#
# `trace` is an optional search_trace.SearchTrace that records expansions,
# successor outcomes and incumbent changes; it never changes a decision.
def astar_search(tasks, availability, time_limit=DEFAULT_TIME_LIMIT, initial_state=None,
                 trace=None):
    if time_limit < 0:
        raise ValueError("time limit must not be negative")

    start_time = time.perf_counter()

    def out_of_time():
        return time.perf_counter() - start_time >= time_limit

    # Work on copies so the caller's task list and availability are untouched
    tasks = list(tasks)
    availability = list(availability)

    best_schedule = greedy_schedule(tasks, availability, initial_state)
    best_penalty = evaluate_schedule(best_schedule, tasks)
    states_expanded = 0

    def result(timed_out):
        if trace is not None:
            trace.astar_finish(best_schedule, best_penalty, states_expanded, timed_out)

        return AStarResult(
            schedule=list(best_schedule),
            penalty=best_penalty,
            states_expanded=states_expanded,
            timed_out=timed_out
        )

    initial = create_initial_state() if initial_state is None else initial_state
    best_g = {equivalence_key(initial): initial.g}
    frontier = []
    counter = 0

    if trace is not None:
        trace.astar_start(initial, best_schedule, best_penalty)

    # A terminal initial state has f = g = the incumbent penalty, so it is
    # never queued and nothing is expanded
    if f_score(initial, tasks) < best_penalty:
        heapq.heappush(frontier, queue_entry(initial, tasks, counter))
        counter += 1
    elif trace is not None:
        trace.astar_bound(f_score(initial, tasks), best_penalty)

    while frontier:
        if out_of_time():
            return result(timed_out=True)

        f, _, g, _, state = heapq.heappop(frontier)

        # A cheaper path to the same key was found after this entry was queued
        if g > best_g[equivalence_key(state)]:
            if trace is not None:
                trace.astar_stale()
            continue

        # Every remaining entry has f at least this large, so none of them
        # can beat the incumbent: it is optimal
        if f >= best_penalty:
            if trace is not None:
                trace.astar_bound(f, best_penalty)
            break

        states_expanded += 1

        if trace is not None:
            trace.astar_expand(state, f, best_penalty, len(frontier))

        for successor in get_successors(state, tasks, availability):
            # Stop part way through rather than finish an expansion late;
            # the frontier is incomplete, so optimality is not claimed
            if out_of_time():
                return result(timed_out=True)

            # Terminal states already include their unfinished penalties in g
            if is_goal(successor):
                improved = successor.g < best_penalty

                if improved:
                    best_schedule = list(successor.schedule)
                    best_penalty = successor.g

                if trace is not None:
                    trace.astar_successor(state, successor,
                                          "improved" if improved else "terminal", successor.g)
                continue

            successor_f = f_score(successor, tasks)

            if successor_f >= best_penalty:
                if trace is not None:
                    trace.astar_successor(state, successor, "pruned", successor_f)
                continue

            if not is_new_or_cheaper(successor, best_g):
                if trace is not None:
                    trace.astar_successor(state, successor, "dominated", successor_f)
                continue

            if trace is not None:
                cheaper = equivalence_key(successor) in best_g
                trace.astar_successor(state, successor,
                                      "cheaper_path" if cheaper else "queued", successor_f)

            best_g[equivalence_key(successor)] = successor.g
            heapq.heappush(frontier, queue_entry(successor, tasks, counter))
            counter += 1

        if trace is not None:
            trace.astar_expanded(frontier, best_g, equivalence_key, best_penalty)

    return result(timed_out=False)
