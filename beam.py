from dataclasses import dataclass

from environment import TOTAL_SLOTS
from search import (
    create_initial_state,
    get_successors,
    f_score
)

# Beam widths compared in the experiments
BEAM_WIDTHS = [10, 20, 40]
DEFAULT_BEAM_WIDTH = 20


@dataclass(frozen=True)
class BeamResult:
    schedule: list          # the 20 schedule slots, like greedy_schedule returns
    penalty: int            # total penalty of that schedule
    states_expanded: int    # states whose successors were generated


# Two states at the same slot with the same completed tasks and the same
# adjacent category face exactly the same future: the search only ever fills
# slots from left to right, and the next switching penalty depends only on
# the category just before the current slot. So the one with the lower g is
# never worse, and the other can be dropped without losing anything.
def equivalence_key(state):
    return (state.completed, state.last_category)


# Ranking used to fill the beam: lowest f first. Ties are common early on,
# when many states still have f = 0, so they go to the state that has placed
# more tasks, then to the lower g. Anything still tied keeps its generation
# order, which is deterministic.
def ranking_key(state, tasks):
    return (f_score(state, tasks), -len(state.completed), state.g)


# Removes duplicates and keeps the `beam_width` best of the remaining states
def select_beam(states, tasks, beam_width):
    best = {}

    for state in states:
        key = equivalence_key(state)

        if key not in best or state.g < best[key].g:
            best[key] = state

    ranked = sorted(best.values(), key=lambda state: ranking_key(state, tasks))

    return ranked[:beam_width]


# Beam search over the shared search space.
# States are grouped by the slot they are deciding about, and the slots are
# processed in order. Grouping by slot rather than by number of decisions
# matters because one decision can move forward 1 to 3 slots, and states at
# different points in the week are not fairly comparable. At each slot only
# the `beam_width` most promising states are expanded, and their successors
# wait in the group for the slot they reach.
# Skipping a slot is always a successor, so the search always reaches the end
# of the horizon and always returns a complete schedule.
# With an `initial_state` (from create_partial_state) the search starts from
# it at its slot, so the work it has already decided is kept.
# `trace` is an optional search_trace.SearchTrace that records each slot's
# candidates, duplicates, kept and dropped states; it never changes a decision.
def beam_search(tasks, availability, beam_width=DEFAULT_BEAM_WIDTH, initial_state=None,
                trace=None):
    if beam_width < 1:
        raise ValueError("beam width must be at least 1")

    # Work on copies so the caller's task list and availability are untouched
    tasks = list(tasks)
    availability = list(availability)

    # waiting[slot] holds the states that still have to decide about `slot`.
    # waiting[TOTAL_SLOTS] collects the finished schedules.
    waiting = [[] for _ in range(TOTAL_SLOTS + 1)]
    initial = create_initial_state() if initial_state is None else initial_state
    waiting[initial.slot].append(initial)

    states_expanded = 0

    # A terminal initial state skips the loop and is returned as it is
    for slot in range(initial.slot, TOTAL_SLOTS):
        beam = select_beam(waiting[slot], tasks, beam_width)

        if trace is not None:
            # The full duplicate-free ranking, from select_beam itself
            ranking = select_beam(waiting[slot], tasks, len(waiting[slot]))
            trace.beam_slot(slot, waiting[slot], ranking, beam, beam_width)

        waiting[slot] = []

        for state in beam:
            states_expanded += 1
            successors = get_successors(state, tasks, availability)

            if trace is not None:
                trace.beam_expand(state, successors)

            for successor in successors:
                waiting[successor.slot].append(successor)

        if trace is not None:
            trace.beam_slot_done(waiting)

    # Terminal states already include their unfinished penalties in g
    best = min(waiting[TOTAL_SLOTS], key=lambda state: state.g)

    if trace is not None:
        trace.beam_finish(best, len(waiting[TOTAL_SLOTS]), states_expanded)

    return BeamResult(
        schedule=list(best.schedule),
        penalty=best.g,
        states_expanded=states_expanded
    )
