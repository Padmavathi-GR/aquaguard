"""
evaluation.py - automated performance evaluation of the leak detector
=====================================================================
Runs many headless simulations (no web server, no database) and reports

  * detection rate   (how often an injected leak was found and localised)
  * detection delay  (seconds from leak start to alert)
  * false alarms     (alerts raised during leak-free operation)

This supports Objective 4 of the project: "analyse and evaluate the
developed prototype".
"""
import random

from engine import MemorySink, Simulation, SAMPLE_INTERVAL_S

PIPE_ZONES = ["S0", "S1", "S2", "S3"]
FLAT_ZONES = ["S4", "S5", "S6"]
DEFAULT_RATES = [0.5, 1, 2, 3, 5, 10, 20]
FLAT_RATES = [0.3, 0.5, 1, 2]
ZONE_LABEL = {
    "S0": "Main line", "S1": "Block A", "S2": "Block B", "S3": "Block C",
    "S4": "Flat A-101", "S5": "Flat A-102", "S6": "Flat A-103",
}


def _trial(zone, rate, rng, settings, max_samples=80):
    """One experiment: inject a leak and wait for the matching alert."""
    is_flat = zone in FLAT_ZONES
    hour = 2.0 if is_flat else rng.uniform(0, 24)      # flats: night test
    sim = Simulation(seed=rng.randint(0, 10 ** 9), sink=MemorySink(),
                     settings=settings, start_hour=hour)
    sim.settings["auto_shutoff"] = False               # measure detection only
    sim.settings["clock_speed"] = 0.2 if is_flat else 1.0
    for _ in range(20):                                 # warm-up, no leak
        sim.step()
    sim.inject_leak(zone, rate)
    for k in range(1, max_samples + 1):
        sim.step()
        for a in sim.sink.alerts:
            if a["node"] == zone:
                return True, k * SAMPLE_INTERVAL_S
    return False, None


def run_evaluation(trials=10, seed=2026, settings=None, false_alarm_samples=6000):
    rng = random.Random(seed)
    settings = dict(settings or {})
    rows = []
    for zone in PIPE_ZONES + FLAT_ZONES:
        rates = FLAT_RATES if zone in FLAT_ZONES else DEFAULT_RATES
        for rate in rates:
            hits, delays = 0, []
            for _ in range(trials):
                ok, delay = _trial(zone, rate, rng, settings)
                if ok:
                    hits += 1
                    delays.append(delay)
            rows.append({
                "zone": zone, "label": ZONE_LABEL[zone], "rate": rate,
                "trials": trials, "detected": hits,
                "rate_pct": round(100.0 * hits / trials, 1),
                "mean_delay_s": round(sum(delays) / len(delays), 2) if delays else None,
                "max_delay_s": round(max(delays), 2) if delays else None,
            })

    # false-alarm test: leak-free operation across several simulated days
    sim = Simulation(seed=rng.randint(0, 10 ** 9), sink=MemorySink(),
                     settings=settings)
    sim.settings["auto_shutoff"] = False
    for _ in range(false_alarm_samples):
        sim.step()
    false_alarms = len(sim.sink.alerts)
    sim_days = false_alarm_samples * sim.settings["clock_speed"] / 1440.0

    detected = [r for r in rows if r["detected"] > 0 and r["mean_delay_s"] is not None]
    all_delays = [r["mean_delay_s"] for r in detected]
    overall = sum(r["detected"] for r in rows) / max(1, sum(r["trials"] for r in rows))
    return {
        "trials_per_cell": trials,
        "rows": rows,
        "pipe_zones": [{"id": z, "label": ZONE_LABEL[z]} for z in PIPE_ZONES],
        "flat_zones": [{"id": z, "label": ZONE_LABEL[z]} for z in FLAT_ZONES],
        "false_alarm": {
            "samples": false_alarm_samples,
            "sim_days": round(sim_days, 1),
            "alerts": false_alarms,
        },
        "summary": {
            "overall_detection_pct": round(100 * overall, 1),
            "mean_delay_s": round(sum(all_delays) / len(all_delays), 2) if all_delays else None,
            "total_experiments": sum(r["trials"] for r in rows),
        },
        "settings": {k: settings.get(k) for k in
                     ("abs_threshold", "pct_threshold", "confirm_samples")},
    }
