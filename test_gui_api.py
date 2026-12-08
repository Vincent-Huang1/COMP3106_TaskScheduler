"""
Tests for the demo GUI's JSON API (gui/api.py) and HTTP server (gui/server.py).

The GUI must show exactly what the project's own modules compute, so most
tests compare an API response with a direct call to the core code.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from astar import astar_search
from beam import beam_search
from cost import evaluate_schedule
from environment import create_availability
from experiments import interruption_seed, schedule_metrics
from greedy import greedy_schedule
from reschedule import introduce_interruption, reschedule
from generator import generate_tasks

from gui import api
from gui.server import create_server


def body(size=8, seed=8000, **extra):
    request = {"size": size, "seed": seed, "availability": create_availability(),
               "beam_width": 20, "time_limit": 10}
    request.update(extra)
    return request


def run(result, key):
    return next(item for item in result["runs"] if item["key"] == key)


class TestScenario(unittest.TestCase):

    def test_tasks_match_the_generator(self):
        result = api.scenario(body(12, 12001))
        tasks = generate_tasks(12, 12001)

        self.assertEqual([task["id"] for task in result["tasks"]], [task.id for task in tasks])
        self.assertEqual([task["deadline"] for task in result["tasks"]], [task.deadline for task in tasks])

    def test_repeated_generation_is_deterministic(self):
        self.assertEqual(api.scenario(body(8, 77)), api.scenario(body(8, 77)))

    def test_invalid_requests_are_rejected(self):
        for request in [body(size=0), body(size=99), body(seed=-1), body(seed="x"),
                        body(availability=[True] * 5), body(availability=[1] * 20)]:
            with self.subTest(request=request):
                with self.assertRaises(ValueError):
                    api.scenario(request)

        with self.assertRaises(ValueError):
            api.compare(body(beam_width=0))

        with self.assertRaises(ValueError):
            api.compare(body(time_limit=-1))

        with self.assertRaises(ValueError):
            api.trace(body(algorithm="dijkstra"))


class TestCompare(unittest.TestCase):

    def test_results_match_the_core_algorithms(self):
        tasks = generate_tasks(8, 8003)
        availability = create_availability()
        availability[5] = False
        result = api.compare(body(8, 8003, availability=availability, extra_widths=[5]))

        self.assertEqual(run(result, "greedy")["schedule"], greedy_schedule(tasks, availability))
        self.assertEqual(run(result, "astar")["schedule"], astar_search(tasks, availability).schedule)
        self.assertEqual(run(result, "beam_20")["schedule"], beam_search(tasks, availability, 20).schedule)
        self.assertEqual(run(result, "beam_5")["schedule"], beam_search(tasks, availability, 5).schedule)

    def test_penalties_and_breakdown_match_evaluate_schedule(self):
        tasks = generate_tasks(12, 12001)
        result = api.compare(body(12, 12001))

        for item in result["runs"]:
            with self.subTest(algorithm=item["key"]):
                evaluation = schedule_metrics(item["schedule"], tasks)
                self.assertEqual(item["penalty"], evaluate_schedule(item["schedule"], tasks))
                self.assertEqual(item["penalty"], evaluation["total_penalty"])
                self.assertEqual(sum(task["total"] for task in item["tasks"]), item["penalty"])

                parts = ["lateness", "unfinished", "preference", "switching"]
                for part in parts:
                    self.assertEqual(sum(task[part] for task in item["tasks"]),
                                     evaluation[f"{part}_penalty"])

    def test_timeout_is_reported(self):
        result = api.compare(body(12, 12001, time_limit=0))
        astar = run(result, "astar")

        self.assertTrue(astar["timed_out"])
        self.assertEqual(astar["penalty"], evaluate_schedule(astar["schedule"], generate_tasks(12, 12001)))


class TestPresets(unittest.TestCase):
    """The presets' reference values are checked here against live results;
    the GUI itself never displays them as results."""

    def preset(self, name):
        return next(preset for preset in api.PRESETS if preset["id"] == name)

    def test_beam_limits_preset(self):
        preset = self.preset("beam-limits")
        result = api.compare(body(preset["size"], preset["seed"], extra_widths=preset["extra_widths"]))
        penalties = {item["key"]: item["penalty"] for item in result["runs"]}

        self.assertEqual(penalties, preset["reference"])

    def test_improvement_preset(self):
        preset = self.preset("improvement")
        result = api.compare(body(preset["size"], preset["seed"]))
        penalties = {item["key"]: item["penalty"] for item in result["runs"]}

        self.assertEqual(penalties, preset["reference"])

    def test_rescheduling_preset(self):
        preset = self.preset("rescheduling")
        self.assertEqual(preset["interruption_seed"], interruption_seed(12, 1))

        request = body(preset["size"], preset["seed"])
        original = run(api.compare(request), "astar")["schedule"]
        blocked = api.interruption(dict(request, current_slot=preset["replan_slot"],
                                        interruption_seed=preset["interruption_seed"]))["blocked_slots"]
        result = api.replan(dict(request, algorithm="astar", original_schedule=original,
                                 current_slot=preset["replan_slot"], blocked_slots=blocked))

        self.assertEqual(result["original_penalty"], preset["reference"]["original"])
        self.assertEqual(result["revised_penalty"], preset["reference"]["revised"])


class TestReplan(unittest.TestCase):

    def setUp(self):
        self.tasks = generate_tasks(12, 12001)
        self.availability = create_availability()
        self.original = astar_search(self.tasks, self.availability).schedule
        self.request = body(12, 12001)

    def test_matches_reschedule(self):
        for algorithm in ["greedy", "astar", "beam"]:
            with self.subTest(algorithm=algorithm):
                result = api.replan(dict(self.request, algorithm=algorithm, original_schedule=self.original,
                                         current_slot=8, blocked_slots=[9, 14]))
                direct = reschedule(self.original, self.tasks, self.availability, 8, [9, 14],
                                    algorithm=algorithm, beam_width=20)

                self.assertEqual(result["revised"]["schedule"], direct.schedule)
                self.assertEqual(result["revised_penalty"], direct.revised_penalty)
                self.assertEqual(result["moved"], list(direct.moved))

    def test_prefix_is_kept_and_interrupted_slots_are_empty(self):
        for current_slot in [4, 8, 12, 16]:
            _, blocked = introduce_interruption(self.availability, current_slot, 500 + current_slot)

            with self.subTest(current_slot=current_slot):
                result = api.replan(dict(self.request, algorithm="astar", original_schedule=self.original,
                                         current_slot=current_slot, blocked_slots=blocked))
                revised = result["revised"]["schedule"]

                self.assertEqual(revised[:current_slot], self.original[:current_slot])
                for slot in blocked:
                    self.assertIsNone(revised[slot])
                    self.assertFalse(result["availability"][slot])

                self.assertEqual(result["revised_penalty"],
                                 evaluate_schedule(revised, self.tasks))

    def test_invalid_interruptions_are_rejected(self):
        unavailable = create_availability()
        unavailable[10] = False
        cases = [
            (8, [3, 12]),       # a slot in the past
            (8, [12, 12]),      # duplicate
            (8, [12, "13"]),    # not an integer
            (8, [12, 20]),      # out of range
            (7, [12, 13]),      # not a day boundary
            (24, [12, 13]),     # past the end of the week
        ]

        for current_slot, blocked in cases:
            with self.subTest(current_slot=current_slot, blocked=blocked):
                with self.assertRaises(ValueError):
                    api.replan(dict(self.request, algorithm="astar", original_schedule=self.original,
                                    current_slot=current_slot, blocked_slots=blocked))

        with self.assertRaises(ValueError):
            api.check_interruption(dict(self.request, availability=unavailable,
                                        current_slot=8, blocked_slots=[10, 12]))

    def test_random_interruption_matches_reschedule_module(self):
        result = api.interruption(dict(self.request, current_slot=8, interruption_seed=12501))
        expected, blocked = introduce_interruption(self.availability, 8, 12501)

        self.assertEqual(result["blocked_slots"], blocked)
        self.assertEqual(result["availability"], expected)


class TestTrace(unittest.TestCase):

    def test_trace_result_matches_the_uninstrumented_run(self):
        tasks = generate_tasks(8, 8001)
        availability = create_availability()
        expected = {
            "greedy": greedy_schedule(tasks, availability),
            "astar": astar_search(tasks, availability).schedule,
            "beam": beam_search(tasks, availability, 20).schedule
        }

        for algorithm, schedule in expected.items():
            with self.subTest(algorithm=algorithm):
                data = api.trace(body(8, 8001, algorithm=algorithm))
                self.assertEqual(data["result"]["schedule"], schedule)
                self.assertEqual(data["summary"]["penalty"], evaluate_schedule(schedule, tasks))
                json.dumps(data)

    def test_large_trace_is_bounded(self):
        data = api.trace(body(12, 12000, algorithm="astar"))

        self.assertLessEqual(len(data["steps"]), api.TRACE_STEPS)
        self.assertGreater(data["truncated"], 0)
        self.assertLess(len(json.dumps(data)), 5_000_000)


class TestExperiments(unittest.TestCase):

    def test_no_results_gives_an_empty_list(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(api.experiment_sources(folder)["sources"], [])

    def test_smoke_results_are_labelled_as_such(self):
        header = "size,scenario,seed,algorithm,beam_width,runtime_s,states_expanded,timed_out," \
                 "total_penalty,lateness_penalty,unfinished_penalty,preference_penalty," \
                 "switching_penalty,on_time_tasks,late_tasks,unfinished_tasks,on_time_pct," \
                 "preference_violations,category_switches,optimal_penalty,optimality_gap," \
                 "optimality_gap_pct"

        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "results_smoke"))
            with open(os.path.join(folder, "results_smoke", "comparison.csv"), "w") as handle:
                handle.write(header + "\n")
                handle.write("5,0,5000,greedy,,1.5e-05,,,6,0,0,6,0,5,0,0,100.0,6,0,2,4,200.0\n")
                handle.write("5,0,5000,astar,,0.00086,98,False,2,0,0,2,0,5,0,0,100.0,2,0,2,0,0.0\n")

            sources = api.experiment_sources(folder)["sources"]

        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["kind"], "smoke")
        self.assertIn("comparison", sources[0]["summary"])


class TestServer(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = create_server(0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def post(self, endpoint, data):
        request = urllib.request.Request(self.url(f"/api/{endpoint}"), data=json.dumps(data).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())

    def test_pages_and_meta(self):
        with urllib.request.urlopen(self.url("/"), timeout=10) as response:
            self.assertIn(b"<html", response.read())

        with urllib.request.urlopen(self.url("/static/js/main.js"), timeout=10) as response:
            self.assertIn("javascript", response.headers["Content-Type"])

        with urllib.request.urlopen(self.url("/api/meta"), timeout=10) as response:
            meta = json.loads(response.read())
        self.assertEqual(len(meta["presets"]), 4)

    def test_compare_over_http(self):
        result = self.post("compare", body(5, 5000))
        self.assertEqual(run(result, "greedy")["schedule"], greedy_schedule(generate_tasks(5, 5000), create_availability()))

    def test_errors(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("compare", body(size=0))
        self.assertEqual(caught.exception.code, 400)

        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.url("/static/../api.py"), timeout=10)
        self.assertEqual(caught.exception.code, 404)

        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("nothing", {})
        self.assertEqual(caught.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
