import json

from environment import TOTAL_SLOTS, create_availability
from generator import generate_tasks
from cost import evaluate_schedule
from greedy import greedy_schedule, selection_key
from astar import astar_search
from beam import BEAM_WIDTHS, beam_search
from search import create_partial_state
from search_trace import SearchTrace

AVAILABILITY = create_availability()
CASES = [(size, seed) for size in (5, 8, 12) for seed in (size * 1000, size * 1000 + 1)]


def blocked_availability():
    availability = create_availability()

    for slot in (2, 3, 9, 12, 13):
        availability[slot] = False

    return availability


# -------------------------------------------------------------------------
# Tracing never changes a result
# -------------------------------------------------------------------------

def test_traced_greedy_matches_untraced():
    for availability in (AVAILABILITY, blocked_availability()):
        for size, seed in CASES:
            tasks = generate_tasks(size, seed)

            assert greedy_schedule(tasks, availability, trace=SearchTrace(tasks)) == \
                greedy_schedule(tasks, availability)


def test_traced_astar_matches_untraced():
    for availability in (AVAILABILITY, blocked_availability()):
        for size, seed in CASES:
            tasks = generate_tasks(size, seed)
            plain = astar_search(tasks, availability)
            traced = astar_search(tasks, availability, trace=SearchTrace(tasks, max_steps=50))

            assert plain.timed_out is False and traced.timed_out is False
            assert traced == plain


def test_traced_beam_matches_untraced():
    for availability in (AVAILABILITY, blocked_availability()):
        for size, seed in CASES:
            tasks = generate_tasks(size, seed)

            for width in [1] + BEAM_WIDTHS:
                assert beam_search(tasks, availability, width,
                                   trace=SearchTrace(tasks, max_steps=5)) == \
                    beam_search(tasks, availability, width)


def test_tracing_from_a_partial_state_matches_untraced():
    tasks = generate_tasks(12, 12001)
    original = astar_search(tasks, AVAILABILITY).schedule
    state = create_partial_state(original, tasks, 8)
    availability = list(AVAILABILITY)
    availability[13] = availability[16] = False

    assert astar_search(tasks, availability, initial_state=state,
                        trace=SearchTrace(tasks)) == \
        astar_search(tasks, availability, initial_state=state)
    assert beam_search(tasks, availability, initial_state=state,
                       trace=SearchTrace(tasks)) == \
        beam_search(tasks, availability, initial_state=state)


# -------------------------------------------------------------------------
# Greedy events
# -------------------------------------------------------------------------

def test_greedy_events_follow_the_schedule():
    tasks = generate_tasks(12, 12001)
    trace = SearchTrace(tasks)
    schedule = greedy_schedule(tasks, AVAILABILITY, trace=trace)
    data = trace.to_dict()
    by_id = {task.id: task for task in tasks}

    assert data["algorithm"] == "greedy"
    assert data["result"]["schedule"] == schedule
    assert data["result"]["penalty"] == evaluate_schedule(schedule, tasks)

    for step in data["steps"]:
        if step["chosen"] is None:
            assert step["feasible"] == []
            assert schedule[step["slot"]] is None
            continue

        # The chosen task is first in greedy's own order and sits at the slot
        assert step["feasible"][0] == step["chosen"]
        assert step["feasible"] == [task.id for task in sorted(
            (by_id[i] for i in step["feasible"]), key=selection_key)]
        assert schedule[step["slot"]] == step["chosen"]
        assert step["chosen"] in step["pending"]

    assert data["totals"]["placed"] == len({i for i in schedule if i is not None})


# -------------------------------------------------------------------------
# A* events
# -------------------------------------------------------------------------

def test_astar_events_are_consistent_with_the_result():
    tasks = generate_tasks(8, 8000)
    trace = SearchTrace(tasks, max_steps=10 ** 6)
    result = astar_search(tasks, AVAILABILITY, trace=trace)
    data = trace.to_dict()

    assert data["truncated"] == 0
    assert len(data["steps"]) == result.states_expanded == data["totals"]["expanded"]
    assert data["result"]["penalty"] == result.penalty
    assert data["result"]["schedule"] == result.schedule
    assert data["result"]["reason"] in ("bound", "exhausted")
    assert data["result"]["timed_out"] is False

    # Expanded f values never decrease (the heuristic is consistent) and stay
    # below the incumbent at the time, which is what proves optimality
    fs = [step["f"] for step in data["steps"]]
    assert fs == sorted(fs)

    for step in data["steps"]:
        assert step["f"] < step["incumbent_before"]
        node = data["nodes"][step["node"]]
        assert node["f"] == step["f"] == node["g"] + node["h"]

        for successor in step["successors"]:
            child = data["nodes"][successor["node"]]

            if successor["outcome"] == "pruned":
                assert child["f"] >= step["incumbent_before"] or \
                    child["f"] >= step["incumbent"]
            if successor["outcome"] in ("improved", "terminal"):
                assert child["terminal"]

    # The incumbent only ever improves, ending at the returned penalty
    penalties = [entry["penalty"] for entry in data["incumbents"]]
    assert penalties == sorted(penalties, reverse=True)
    assert penalties[-1] == result.penalty
    assert data["incumbents"][0]["source"] == "greedy"
    assert data["incumbents"][0]["schedule"] == greedy_schedule(tasks, AVAILABILITY)

    for entry in data["incumbents"]:
        assert evaluate_schedule(entry["schedule"], tasks) == entry["penalty"]


def test_astar_trace_is_bounded():
    tasks = generate_tasks(12, 12000)
    trace = SearchTrace(tasks, max_steps=25, max_items=5)
    result = astar_search(tasks, AVAILABILITY, trace=trace)
    data = trace.to_dict()

    assert len(data["steps"]) == 25
    assert data["truncated"] == result.states_expanded - 25
    assert data["totals"]["expanded"] == result.states_expanded

    for step in data["steps"]:
        assert len(step["successors"]) <= 5
        assert len(step["frontier"]) <= 5
        assert sum(step["successor_counts"].values()) >= len(step["successors"])

    # Nodes are only registered for recorded steps
    assert len(data["nodes"]) <= 1 + 25 * (5 + 5) + len(data["incumbents"])
    json.dumps(data)


def test_astar_timeout_is_reported():
    tasks = generate_tasks(12, 12000)
    trace = SearchTrace(tasks)
    result = astar_search(tasks, AVAILABILITY, time_limit=0, trace=trace)
    data = trace.to_dict()

    assert result.timed_out is True
    assert data["result"]["reason"] == "timeout"
    assert data["result"]["timed_out"] is True
    assert data["result"]["schedule"] == greedy_schedule(tasks, AVAILABILITY)
    assert data["steps"] == []


def test_astar_trivial_proof_is_reported():
    trace = SearchTrace([])
    result = astar_search([], AVAILABILITY, trace=trace)

    assert result.timed_out is False
    assert trace.to_dict()["result"]["reason"] == "bound"


# -------------------------------------------------------------------------
# Beam events
# -------------------------------------------------------------------------

def test_beam_events_respect_the_width_and_slot_buckets():
    tasks = generate_tasks(12, 12000)

    for width in (1, 10, 20):
        trace = SearchTrace(tasks, max_items=10 ** 6)
        result = beam_search(tasks, AVAILABILITY, width, trace=trace)
        data = trace.to_dict()

        assert [step["slot"] for step in data["steps"]] == list(range(TOTAL_SLOTS))
        assert data["result"]["penalty"] == result.penalty
        assert data["totals"]["expanded"] == result.states_expanded

        for step in data["steps"]:
            kept = [entry for entry in step["ranked"] if entry["kept"]]

            assert step["kept"] == len(kept) <= width
            assert step["candidates"] == step["duplicates_removed"] + len(step["ranked"])
            assert step["dropped_by_width"] == len(step["ranked"]) - step["kept"]
            assert [entry["rank"] for entry in step["ranked"]] == \
                list(range(len(step["ranked"])))

            # Kept states are the ones expanded, in rank order
            assert [entry["node"] for entry in kept] == \
                [expansion["node"] for expansion in step["expansions"]]

            # A duplicate shares slot, completed tasks and adjacent category
            # with the state kept instead, and is no cheaper
            for duplicate in step["duplicates"]:
                removed = data["nodes"][duplicate["node"]]
                kept_node = data["nodes"][duplicate["kept_instead"]]

                assert (removed["slot"], removed["completed"], removed["last_category"]) == \
                    (kept_node["slot"], kept_node["completed"], kept_node["last_category"])
                assert removed["g"] >= kept_node["g"]

            # Successors wait in the bucket of the slot they reach
            for expansion in step["expansions"]:
                for successor in expansion["successors"]:
                    assert successor["slot"] > step["slot"]
                    assert data["nodes"][successor["node"]]["slot"] == successor["slot"]

            assert step["buckets"][step["slot"]] == 0


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]

    for test in tests:
        test()
        print("passed:", test.__name__)

    print(len(tests), "tests passed")
