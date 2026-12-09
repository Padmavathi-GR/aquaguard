"""
simulator.py - runs the simulation engine in a background thread
=================================================================
Plays the role of the whole hardware node: it samples the (virtual) flow
sensors 4 times per second, runs the detector, and uploads readings and
alerts to the database ("cloud").
"""
import threading
import time

from engine import SAMPLE_INTERVAL_S, Simulation

SCENARIOS = {
    "normal": {
        "title": "Normal operation",
        "desc": "Repair every leak, open all valves and clear alerts.",
        "leaks": {},
    },
    "slow_drip_b": {
        "title": "Slow leak in Block B",
        "desc": "1.5 L/min seepage in the Block B riser.",
        "leaks": {"S2": 1.5},
    },
    "burst_a": {
        "title": "Pipe burst in Block A",
        "desc": "15 L/min burst: auto shut-off should isolate Block A.",
        "leaks": {"S1": 15.0},
    },
    "main_leak": {
        "title": "Main line leak",
        "desc": "6 L/min leak between the inlet and the block risers.",
        "leaks": {"S0": 6.0},
    },
    "night_tap": {
        "title": "Night-time dripping tap",
        "desc": "Clock set to 02:00, 1.2 L/min running in flat A-102.",
        "leaks": {"S5": 1.2},
        "clock": (2, 0),
    },
    "multiple": {
        "title": "Multiple simultaneous leaks",
        "desc": "Block B (3 L/min) and Block C (9 L/min) leak together.",
        "leaks": {"S2": 3.0, "S3": 9.0},
    },
}


class Simulator:
    def __init__(self, db):
        self.db = db
        self.lock = threading.RLock()
        self.sim = Simulation(sink=db)
        self.paused = False
        self._stop = threading.Event()
        self._thread = None
        db.close_stale_alerts("previous session ended")

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="aquaguard-sim")
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        next_t = time.perf_counter()
        while not self._stop.is_set():
            if not self.paused:
                with self.lock:
                    sim = self.sim
                    sim.step()
                    if sim.tick % 4 == 0:           # store at 1 Hz
                        self.db.add_readings(
                            sim.snapshot()["clock"],
                            [(n.id, round(n.flow, 3), round(n.loss, 3))
                             for n in sim.order])
                    if sim.tick % 400 == 0:
                        self.db.prune_readings()
            next_t += SAMPLE_INTERVAL_S
            delay = next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.perf_counter()

    # ---- operations used by the API -----------------------------------------
    def reset(self):
        with self.lock:
            self.db.close_stale_alerts("simulation reset")
            self.sim.settings_backup = dict(self.sim.settings)
            self.sim.reset()
            self.paused = False

    def apply_scenario(self, name):
        sc = SCENARIOS[name]
        with self.lock:
            self.sim.restore_normal()
            if "clock" in sc:
                self.sim.set_clock(*sc["clock"])
            for node, rate in sc["leaks"].items():
                self.sim.inject_leak(node, rate)
