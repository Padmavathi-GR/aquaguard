"""Unit tests for the detection engine.   Run:  python -m unittest discover tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import (ISOLATED, LEAK, NORMAL, MemorySink, Simulation,  # noqa: E402
                    demand_profile)
from evaluation import run_evaluation  # noqa: E402


def make(seed=1, hour=12.0, **settings):
    return Simulation(seed=seed, sink=MemorySink(), settings=settings,
                      start_hour=hour)


def run(sim, n):
    for _ in range(n):
        sim.step()


class DemandProfileTests(unittest.TestCase):
    def test_night_is_quiet_and_peaks_exist(self):
        self.assertEqual(demand_profile(2.0), 0.0)
        self.assertGreater(demand_profile(7.0), 0.9)
        self.assertGreater(demand_profile(20.0), 0.8)


class NoLeakTests(unittest.TestCase):
    def test_no_false_alarms_over_many_days(self):
        sim = make(seed=7, hour=0.0, clock_speed=1.0)
        run(sim, 6000)                         # ~4 simulated days
        self.assertEqual(sim.sink.alerts, [])
        self.assertEqual(sim.system_status(), "NORMAL")

    def test_inlet_matches_outlet_without_leak(self):
        sim = make(seed=3, hour=7.0, clock_speed=0.1)
        run(sim, 50)
        snap = sim.snapshot()
        self.assertLess(abs(snap["inlet"] - snap["outlet"]), 3.0)


class LeakDetectionTests(unittest.TestCase):
    def test_block_leak_is_detected_and_localised(self):
        sim = make(auto_shutoff=False, clock_speed=0.5)
        run(sim, 20)
        sim.inject_leak("S2", 6.0)
        run(sim, 30)
        nodes = {a["node"] for a in sim.sink.alerts}
        self.assertEqual(nodes, {"S2"})        # only Block B, nothing else
        self.assertEqual(sim.nodes["S2"].state, LEAK)

    def test_main_line_leak_localised_to_main(self):
        sim = make(auto_shutoff=False, hour=13.0, clock_speed=0.2)
        run(sim, 20)
        sim.inject_leak("S0", 8.0)
        run(sim, 30)
        self.assertEqual({a["node"] for a in sim.sink.alerts}, {"S0"})

    def test_detection_delay_is_confirm_samples_times_interval(self):
        sim = make(auto_shutoff=False, hour=2.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 12.0)
        run(sim, 10)
        delay = sim.sink.alerts[0]["detection_delay_s"]
        self.assertLessEqual(delay, 1.0)       # abstract: under one second

    def test_leak_below_threshold_is_not_reported(self):
        sim = make(auto_shutoff=False, abs_threshold=5.0, hour=2.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 1.0)
        run(sim, 60)
        self.assertEqual(sim.sink.alerts, [])

    def test_night_flat_leak_detected(self):
        sim = make(hour=2.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S5", 1.2)
        run(sim, 30)
        self.assertEqual({a["node"] for a in sim.sink.alerts}, {"S5"})
        self.assertEqual(sim.sink.alerts[0]["kind"], "Continuous night-time flow")


class AutoShutoffTests(unittest.TestCase):
    def test_valve_closes_and_flow_stops(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        self.assertTrue(sim.nodes["S1"].valve_closed)
        self.assertEqual(sim.nodes["S1"].state, ISOLATED)
        self.assertEqual(sim.nodes["S4"].flow, 0.0)     # flats below are cut off
        self.assertGreater(sim.nodes["S2"].flow, 0.0)   # other blocks unaffected
        self.assertEqual(sim.sink.alerts[0]["status"], "isolated")
        self.assertGreater(sim.stats["saved_l"], 0)

    def test_repair_then_reopen_resolves_alert(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        sim.fix_leak("S1")
        sim.set_valve("S1", False)                      # re-open valve
        run(sim, 30)
        self.assertEqual(sim.nodes["S1"].state, NORMAL)
        self.assertEqual(sim.sink.alerts[0]["status"], "resolved")

    def test_repair_reopens_auto_closed_valve(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        self.assertTrue(sim.nodes["S1"].valve_closed)
        sim.clear_leaks()                               # "Repair all leaks"
        self.assertFalse(sim.nodes["S1"].valve_closed)  # valve re-opens by itself
        run(sim, 30)
        self.assertEqual(sim.nodes["S1"].state, NORMAL)
        self.assertEqual(sim.sink.alerts[0]["status"], "resolved")
        self.assertGreater(sim.nodes["S4"].flow, 0.0)   # flats have water again

    def test_manual_valve_stays_closed_after_repair(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        sim.set_valve("S1", True)                       # person takes over
        sim.clear_leaks()
        self.assertTrue(sim.nodes["S1"].valve_closed)

    def test_leak_recurs_if_not_repaired(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S3", 10.0)
        run(sim, 20)
        sim.set_valve("S3", False)                      # re-open without repair
        run(sim, 20)
        self.assertEqual(len(sim.sink.alerts), 1)       # same alert, not a new one
        self.assertGreaterEqual(sim.sink.alerts[0]["recurrences"], 1)
        self.assertTrue(sim.nodes["S3"].valve_closed)

    def test_auto_shutoff_can_be_disabled(self):
        sim = make(auto_shutoff=False, hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        self.assertFalse(sim.nodes["S1"].valve_closed)
        self.assertEqual(sim.nodes["S1"].state, LEAK)


class NotificationTests(unittest.TestCase):
    def _who(self, sim):
        return [n["recipient"] for n in sim.sink.notifications]

    def test_block_leak_notifies_manager_and_its_flats_only(self):
        sim = make(hour=7.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S1", 15.0)
        run(sim, 20)
        who = self._who(sim)
        self.assertEqual(who.count("Estate Manager"), 2)          # push + SMS
        for flat in ("A-101", "A-102", "A-103"):
            self.assertIn("Resident, Flat " + flat, who)
        self.assertNotIn("Resident, Flat B-101", who)
        self.assertNotIn("Resident, Flat C-101", who)

    def test_flat_leak_notifies_manager_and_that_resident(self):
        sim = make(hour=2.0, clock_speed=0.1)
        run(sim, 10)
        sim.inject_leak("S5", 1.2)
        run(sim, 30)
        who = self._who(sim)
        self.assertIn("Resident, Flat A-102", who)
        self.assertEqual(sum(1 for w in who if w.startswith("Resident")), 1)
        self.assertIn("Estate Manager", who)

    def test_main_line_leak_notifies_every_flat(self):
        sim = make(hour=13.0, clock_speed=0.2)
        run(sim, 20)
        sim.inject_leak("S0", 12.0)
        run(sim, 30)
        residents = [w for w in self._who(sim) if w.startswith("Resident")]
        self.assertEqual(len(residents), 9)


class SettingsTests(unittest.TestCase):
    def test_settings_are_clamped(self):
        sim = make()
        sim.update_settings({"abs_threshold": 999, "confirm_samples": 0})
        self.assertEqual(sim.settings["abs_threshold"], 10.0)
        self.assertEqual(sim.settings["confirm_samples"], 1)

    def test_unknown_node_rejected(self):
        with self.assertRaises(ValueError):
            make().inject_leak("S99", 1.0)


class EvaluationTests(unittest.TestCase):
    def test_evaluation_runs_and_big_leaks_are_found(self):
        r = run_evaluation(trials=3, seed=5, false_alarm_samples=1500)
        big = [x for x in r["rows"] if x["zone"] in ("S1", "S2", "S3") and x["rate"] >= 10]
        self.assertTrue(all(x["rate_pct"] == 100.0 for x in big))
        self.assertEqual(r["false_alarm"]["alerts"], 0)


if __name__ == "__main__":
    unittest.main()
