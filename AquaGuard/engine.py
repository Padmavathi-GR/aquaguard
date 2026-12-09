"""
engine.py  -  AquaGuard simulation and detection engine
=======================================================
Software model of the IoT water-leakage detection system described in the
project abstract (BCS309P1).

Hardware element in the abstract      ->  Software equivalent in this file
---------------------------------------------------------------------------
Water-flow sensors on pipes           ->  Node.flow (true flow + sensor noise)
ATmega328 threshold comparison        ->  Simulation._detect()
Relay + motor / valve (future work)   ->  Node.valve_closed (auto shut-off)
Cloud alerts / mobile notifications   ->  sink.create_alert() / sink.notify()

Pipe network (apartment community)
----------------------------------
                 +--> S1 Block A --> S4, S5, S6   (flats)
    S0 Main Inlet +--> S2 Block B --> S7, S8, S9
                 +--> S3 Block C --> S10, S11, S12

Every node has one flow sensor.  For each node that feeds other nodes the
detector compares   inflow  -  sum(outflows).   A persistent mismatch above
the threshold means water is escaping in the pipe section between that node
and its children, which also *localises* the leak.

Flats (leaf nodes) have no downstream sensor, so an internal leak (dripping
tap, running toilet) is detected by the night-time continuous-flow rule.
"""
import math
import random
from collections import deque
from datetime import datetime

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------
SAMPLE_INTERVAL_S = 0.25      # one sensor sample every 250 ms (4 Hz)
PEAK_FLAT_DEMAND = 6.0        # L/min for an average flat at peak hour
MANUAL_RESPONSE_MIN = 30.0    # assumed delay of a manual inspection (minutes)
NIGHT_START, NIGHT_END = 1.0, 4.5   # hours in which flats should be idle

NORMAL, SUSPECT, LEAK, ISOLATED, VERIFY = (
    "NORMAL", "SUSPECT", "LEAK", "ISOLATED", "VERIFY")

DEFAULT_SETTINGS = {
    "abs_threshold": 1.0,         # L/min   minimum mismatch to be suspicious
    "pct_threshold": 6.0,         # %       mismatch relative to inflow
    "confirm_samples": 3,         # consecutive samples before alert
    "clear_samples": 8,           # consecutive normal samples to clear alert
    "night_flow_threshold": 0.5,  # L/min   continuous flow in a flat at night
    "night_confirm_samples": 6,
    "auto_shutoff": True,         # close valve when a leak is confirmed
    "shutoff_flats": False,       # also auto-close flat valves
    "clock_speed": 1.0,           # simulated minutes of "day" per sample
    "noise_level": 1.0,           # sensor-noise multiplier
}
SETTING_LIMITS = {
    "abs_threshold": (0.2, 10.0),
    "pct_threshold": (1.0, 30.0),
    "confirm_samples": (1, 20),
    "clear_samples": (1, 40),
    "night_flow_threshold": (0.1, 5.0),
    "night_confirm_samples": (1, 40),
    "clock_speed": (0.1, 10.0),
    "noise_level": (0.0, 4.0),
}
BOOL_SETTINGS = ("auto_shutoff", "shutoff_flats")
INT_SETTINGS = ("confirm_samples", "clear_samples", "night_confirm_samples")

# id, display name, parent id, type, size factor, short label (LCD)
NODE_DEFS = [
    ("S0", "Main Inlet", None, "inlet", 0.0, "MAIN"),
    ("S1", "Block A", "S0", "block", 0.0, "BLK A"),
    ("S2", "Block B", "S0", "block", 0.0, "BLK B"),
    ("S3", "Block C", "S0", "block", 0.0, "BLK C"),
    ("S4", "Flat A-101", "S1", "flat", 1.0, "A-101"),
    ("S5", "Flat A-102", "S1", "flat", 1.2, "A-102"),
    ("S6", "Flat A-103", "S1", "flat", 0.8, "A-103"),
    ("S7", "Flat B-101", "S2", "flat", 1.1, "B-101"),
    ("S8", "Flat B-102", "S2", "flat", 0.9, "B-102"),
    ("S9", "Flat B-103", "S2", "flat", 1.3, "B-103"),
    ("S10", "Flat C-101", "S3", "flat", 1.0, "C-101"),
    ("S11", "Flat C-102", "S3", "flat", 0.8, "C-102"),
    ("S12", "Flat C-103", "S3", "flat", 1.2, "C-103"),
]


def demand_profile(hour):
    """Relative household demand (0..1) for a given hour of day."""
    def bump(mu, sd, amp):
        d = abs(hour - mu)
        d = min(d, 24 - d)
        return amp * math.exp(-(d * d) / (2 * sd * sd))

    p = bump(7.0, 1.2, 1.0) + bump(13.0, 1.5, 0.45) + bump(20.0, 1.6, 0.9)
    if 0.5 <= hour < 5.0:
        return 0.0                      # quiet night
    if 5.0 <= hour < 6.0:
        p *= (hour - 5.0)               # morning ramp-up
    return min(p, 1.0)


def severity_for(loss):
    if loss < 2:
        return "Low"
    if loss < 6:
        return "Medium"
    if loss < 15:
        return "High"
    return "Critical"


def fmt_clock(minutes):
    m = int(minutes) % 1440
    return "%02d:%02d" % (m // 60, m % 60)


# --------------------------------------------------------------------------
# Sink (alert storage).  The database class implements the same interface.
# --------------------------------------------------------------------------
class MemorySink:
    def __init__(self):
        self.alerts = []
        self.notifications = []

    def create_alert(self, alert):
        alert = dict(alert)
        alert["id"] = len(self.alerts) + 1
        self.alerts.append(alert)
        return alert["id"]

    def update_alert(self, alert_id, **fields):
        for a in self.alerts:
            if a["id"] == alert_id:
                a.update(fields)

    def notify(self, note):
        self.notifications.append(dict(note))


class Node:
    def __init__(self, nid, name, parent, ntype, size, short):
        self.id, self.name, self.parent_id = nid, name, parent
        self.type, self.size, self.short = ntype, size, short
        self.parent = None
        self.children = []
        self.reset()

    def reset(self):
        self.valve_closed = False
        self.auto_closed = False      # True if the system (not a person) closed it
        self.blocked = False
        self.true_flow = 0.0
        self.flow = 0.0
        self.loss = 0.0
        self.limit = 0.0
        self.state = NORMAL
        self.viol = 0
        self.ok = 0
        self.alert_id = None
        self.peak_loss = 0.0
        self.recurrences = 0

    @property
    def section(self):
        if self.type == "inlet":
            return "Main line (inlet to block risers)"
        if self.type == "block":
            return "%s riser (to flats)" % self.name
        return "%s internal plumbing" % self.name


# --------------------------------------------------------------------------
# The simulation
# --------------------------------------------------------------------------
class Simulation:
    def __init__(self, seed=None, sink=None, settings=None, start_hour=6.0):
        self.sink = sink if sink is not None else MemorySink()
        self.settings = dict(DEFAULT_SETTINGS)
        if settings:
            self.settings.update(settings)
        self.seed = seed
        self.start_hour = start_hour
        self.reset()

    # ---- lifecycle -------------------------------------------------------
    def reset(self):
        self.rng = random.Random(self.seed)
        self.nodes = {}
        self.order = []
        for nid, name, parent, ntype, size, short in NODE_DEFS:
            n = Node(nid, name, parent, ntype, size, short)
            self.nodes[nid] = n
            self.order.append(n)
        for n in self.order:
            if n.parent_id:
                n.parent = self.nodes[n.parent_id]
                n.parent.children.append(n)
        self.rev_order = list(reversed(self.order))
        self.tick = 0
        self.clock_min = self.start_hour * 60.0
        self.leaks = {}                 # node id -> {"rate", "start_tick"}
        self.history = deque(maxlen=600)
        self.events = deque(maxlen=200)
        self.stats = {
            "leaked_l": 0.0, "supplied_l": 0.0, "alerts_raised": 0,
            "auto_shutoffs": 0, "saved_l": 0.0, "delays": [],
        }
        self._log("Simulation started", "info")

    def _log(self, msg, level="info"):
        self.events.appendleft({
            "t": fmt_clock(self.clock_min), "tick": self.tick,
            "level": level, "msg": msg})

    # ---- configuration ---------------------------------------------------
    def update_settings(self, new):
        for k, v in new.items():
            if k in BOOL_SETTINGS:
                self.settings[k] = bool(v)
            elif k in SETTING_LIMITS:
                lo, hi = SETTING_LIMITS[k]
                v = float(v)
                v = max(lo, min(hi, v))
                self.settings[k] = int(round(v)) if k in INT_SETTINGS else v
        return self.settings

    def set_clock(self, hour, minute=0):
        self.clock_min = (int(hour) * 60 + int(minute)) % 1440

    # ---- fault injection (simulation "ground truth") ----------------------
    def inject_leak(self, node_id, rate):
        if node_id not in self.nodes:
            raise ValueError("Unknown node")
        rate = max(0.1, min(60.0, float(rate)))
        self.leaks[node_id] = {"rate": rate, "start_tick": self.tick}
        n = self.nodes[node_id]
        self._log("LEAK INJECTED: %.1f L/min in %s" % (rate, n.section), "warn")

    def fix_leak(self, node_id):
        if node_id in self.leaks:
            del self.leaks[node_id]
            n = self.nodes[node_id]
            self._log("Leak repaired in %s" % n.section, "ok")
            # a valve closed automatically is re-opened once its leak is repaired;
            # the detector then verifies the repair (VERIFY state)
            if n.valve_closed and n.auto_closed:
                n.valve_closed = False
                n.auto_closed = False
                self._log("Valve V%s re-opened after repair" % n.id[1:], "ok")

    def clear_leaks(self):
        for nid in list(self.leaks):
            self.fix_leak(nid)

    def set_valve(self, node_id, closed):
        n = self.nodes[node_id]
        closed = bool(closed)
        n.auto_closed = False             # a person took control of this valve
        if n.valve_closed != closed:
            n.valve_closed = closed
            self._log("Valve V%s %s manually" % (
                node_id[1:], "CLOSED" if closed else "OPENED"), "info")

    def resolve_alert(self, alert_id):
        """Operator marks an alert as resolved (leak repaired)."""
        for n in self.order:
            if n.alert_id == alert_id:
                n.state, n.alert_id = NORMAL, None
                n.viol = n.ok = 0
                n.peak_loss = 0.0
        self.sink.update_alert(alert_id, status="resolved",
                               resolved_ts=_now())

    def restore_normal(self):
        """Repair everything, open all valves, close all alerts."""
        self.clear_leaks()
        for n in self.order:
            n.valve_closed = False
            n.auto_closed = False
            if n.alert_id is not None:
                self.sink.update_alert(n.alert_id, status="resolved",
                                       resolved_ts=_now())
            n.state, n.alert_id = NORMAL, None
            n.viol = n.ok = 0
            n.peak_loss = 0.0
        self._log("System restored to normal operation", "ok")

    # ---- main loop -------------------------------------------------------
    def step(self):
        s = self.settings
        self.tick += 1
        self.clock_min = (self.clock_min + s["clock_speed"]) % 1440
        hour = self.clock_min / 60.0
        prof = demand_profile(hour)
        dt_min = SAMPLE_INTERVAL_S / 60.0

        # 1) which pipes are cut off by closed valves (top-down)
        for n in self.order:
            n.blocked = n.valve_closed or (n.parent is not None
                                           and n.parent.blocked)

        # 2) true physical flows (bottom-up)
        leaked_now = 0.0
        for n in self.rev_order:
            if n.blocked:
                n.true_flow = 0.0
                continue
            leak = self.leaks.get(n.id, {}).get("rate", 0.0)
            leaked_now += leak
            if n.type == "flat":
                demand = (n.size * PEAK_FLAT_DEMAND * prof
                          * max(0.0, 1 + 0.3 * self.rng.gauss(0, 1)))
                n.true_flow = demand + leak
            else:
                n.true_flow = sum(c.true_flow for c in n.children) + leak
        self.stats["leaked_l"] += leaked_now * dt_min
        self.stats["supplied_l"] += self.nodes["S0"].true_flow * dt_min

        # 3) sensor readings = truth + noise
        k = s["noise_level"]
        for n in self.order:
            if n.true_flow <= 0:
                n.flow = 0.0
            else:
                n.flow = max(0.0, n.true_flow * (1 + self.rng.gauss(0, 0.015 * k))
                             + self.rng.gauss(0, 0.03 * k))

        # 4) detection (top-down)
        for n in self.order:
            self._detect(n, hour)

        # 5) record history
        self.history.append({
            "tick": self.tick,
            "flows": {n.id: n.flow for n in self.order},
            "loss": self.nodes["S0"].loss,
            "limit": self.nodes["S0"].limit,
        })

    # ---- detection logic (what the ATmega328 would execute) ---------------
    def _detect(self, n, hour):
        s = self.settings
        if n.valve_closed:
            n.viol = 0
            if n.state == LEAK:
                n.state = ISOLATED
                self.sink.update_alert(n.alert_id, status="isolated",
                                       action="Valve V%s closed manually" % n.id[1:])
            elif n.state == SUSPECT:
                n.state = NORMAL
            n.loss = n.limit = 0.0
            return
        if n.blocked:               # an upstream valve is closed
            n.loss = n.limit = 0.0
            return

        if n.state == ISOLATED:     # valve re-opened -> verify the repair
            n.state, n.viol, n.ok = VERIFY, 0, 0
            self.sink.update_alert(n.alert_id, status="verifying")
            self._log("Valve V%s re-opened: verifying repair in %s"
                      % (n.id[1:], n.section), "info")

        if n.children:
            out = sum(c.flow for c in n.children)
            loss = n.flow - out
            limit = max(s["abs_threshold"], s["pct_threshold"] / 100.0 * n.flow)
            viol = loss > limit
            need, kind = s["confirm_samples"], "Pipeline leak"
        else:
            night = NIGHT_START <= hour < NIGHT_END
            loss = n.flow if night else 0.0
            limit = s["night_flow_threshold"]
            viol = night and n.flow > limit
            need, kind = s["night_confirm_samples"], "Continuous night-time flow"
        n.loss, n.limit = loss, limit

        if viol:
            n.ok = 0
            n.viol += 1
            if n.state in (NORMAL, SUSPECT, VERIFY):
                if n.viol >= need:
                    self._raise(n, loss, kind)
                elif n.state == NORMAL:
                    n.state = SUSPECT
            elif n.state == LEAK and loss > n.peak_loss:
                n.peak_loss = loss
                self.sink.update_alert(n.alert_id, peak_loss=round(loss, 2))
        else:
            n.viol = 0
            if n.state == SUSPECT:
                n.state = NORMAL
            elif n.state in (LEAK, VERIFY):
                n.ok += 1
                if n.ok >= s["clear_samples"]:
                    self.sink.update_alert(n.alert_id, status="resolved",
                                           resolved_ts=_now())
                    self._log("Alert cleared: %s back to normal" % n.section, "ok")
                    n.state, n.alert_id, n.ok = NORMAL, None, 0
                    n.peak_loss = 0.0

    def _raise(self, n, loss, kind):
        s = self.settings
        n.state = LEAK
        n.peak_loss = max(n.peak_loss, loss)
        truth = self.leaks.get(n.id)
        delay = None
        if truth:
            delay = round((self.tick - truth["start_tick"]) * SAMPLE_INTERVAL_S, 2)

        if n.alert_id is None:
            alert = {
                "ts": _now(), "sim_time": fmt_clock(self.clock_min),
                "node": n.id, "zone": n.section, "kind": kind,
                "severity": severity_for(loss), "status": "active",
                "peak_loss": round(loss, 2), "in_flow": round(n.flow, 2),
                "detection_delay_s": delay, "action": "Notification sent",
                "est_saved_l": 0.0, "recurrences": 0, "acknowledged": 0,
                "resolved_ts": None,
            }
            n.alert_id = self.sink.create_alert(alert)
            self.stats["alerts_raised"] += 1
            if delay is not None:
                self.stats["delays"].append(delay)
            self._log("%s detected in %s: %.1f L/min lost" % (
                kind.upper(), n.section, loss), "alert")
            self._notify(n, alert)
        else:
            n.recurrences += 1
            self.sink.update_alert(n.alert_id, status="active",
                                   recurrences=n.recurrences,
                                   action="Leak persists after valve re-opened")
            self._log("Leak persists in %s after re-opening valve" % n.section,
                      "alert")

        allowed = s["auto_shutoff"] and (n.type != "flat" or s["shutoff_flats"])
        if allowed:
            n.valve_closed = True
            n.auto_closed = True
            n.state = ISOLATED
            saved = max(0.0, loss * (MANUAL_RESPONSE_MIN - (delay or 0) / 60.0))
            self.stats["auto_shutoffs"] += 1
            self.stats["saved_l"] += saved
            self.sink.update_alert(
                n.alert_id, status="isolated", est_saved_l=round(saved, 1),
                action="Valve V%s closed automatically" % n.id[1:])
            self._log("AUTO SHUT-OFF: valve V%s closed" % n.id[1:], "alert")
        elif n.type == "flat":
            self.sink.update_alert(n.alert_id,
                                   action="Resident notified (flat valve not auto-closed)")
        else:
            self.sink.update_alert(n.alert_id,
                                   action="Auto shut-off disabled: manual action required")

    def _flats_under(self, node):
        """All flats that get their water through this node (itself if a flat)."""
        if node.type == "flat":
            return [node]
        out = []
        for c in node.children:
            out.extend(self._flats_under(c))
        return out

    def _notify(self, n, alert):
        """Tell the estate manager, and every resident the leak concerns."""
        s = self.settings
        will_close = s["auto_shutoff"] and (n.type != "flat" or s["shutoff_flats"])
        where = n.section
        loss = alert["peak_loss"]

        # --- estate manager: push + SMS with technical details -------------
        if will_close:
            action = "Valve V%s is being closed automatically." % n.id[1:]
        elif n.type == "flat":
            action = "The resident of %s has been informed." % n.name
        else:
            action = "Auto shut-off is off: manual action required."
        mgr = "%s alert: %s - %.1f L/min lost at %s. %s" % (
            alert["severity"], alert["kind"], loss, where, action)
        for channel in ("Mobile app push", "SMS"):
            self.sink.notify({"ts": alert["ts"], "channel": channel,
                              "recipient": "Estate Manager", "message": mgr,
                              "alert_id": n.alert_id})

        # --- concerned residents: SMS in plain words ------------------------
        for flat in self._flats_under(n):
            if n.type == "flat":
                msg = ("Possible leak inside your flat: water is running "
                       "continuously (%.1f L/min) while it should be idle. "
                       "Please check taps, flush tanks and pipes. "
                       "The manager has been informed." % loss)
                if will_close:
                    msg += " Your flat's valve was closed automatically."
            elif will_close:
                msg = ("Water supply to your flat is temporarily cut off because "
                       "of a leak in the %s. The manager has been informed and "
                       "supply will be restored after repair." % where)
            else:
                msg = ("A leak was detected in the %s. Your water supply may be "
                       "interrupted for repairs. Please use water sparingly. "
                       "The manager has been informed." % where)
            self.sink.notify({"ts": alert["ts"], "channel": "SMS",
                              "recipient": "Resident, %s" % flat.name,
                              "message": msg, "alert_id": n.alert_id})

    # ---- views -------------------------------------------------------------
    def lcd(self):
        root = self.nodes["S0"]
        out = sum(c.flow for c in root.children)
        l1 = "IN:%4.1f OUT:%4.1f" % (min(root.flow, 99.9), min(out, 99.9))
        bad = [n for n in self.order if n.state in (LEAK, ISOLATED)]
        sus = [n for n in self.order if n.state in (SUSPECT, VERIFY)]
        if bad:
            n = bad[0]
            l2 = ("SHUT %s" if n.state == ISOLATED else "LEAK! %s") % n.short
        elif sus:
            l2 = "CHECKING..."
        else:
            l2 = "STATUS: NORMAL"
        return [l1[:16].ljust(16), l2[:16].ljust(16)]

    def system_status(self):
        states = {n.state for n in self.order}
        if LEAK in states:
            return "LEAK DETECTED"
        if ISOLATED in states:
            return "SECTION ISOLATED"
        if VERIFY in states:
            return "VERIFYING"
        if SUSPECT in states:
            return "CHECKING"
        return "NORMAL"

    def snapshot(self):
        root = self.nodes["S0"]
        out = sum(c.flow for c in root.children)
        st = self.stats
        delays = st["delays"]
        return {
            "tick": self.tick,
            "clock": fmt_clock(self.clock_min),
            "status": self.system_status(),
            "inlet": round(root.flow, 2),
            "outlet": round(out, 2),
            "loss": round(root.loss, 2),
            "loss_pct": round(100 * root.loss / root.flow, 1) if root.flow > 0.5 else 0.0,
            "limit": round(root.limit, 2),
            "lcd": self.lcd(),
            "nodes": [{
                "id": n.id, "name": n.name, "parent": n.parent_id,
                "type": n.type, "short": n.short, "section": n.section,
                "flow": round(n.flow, 2), "loss": round(n.loss, 2),
                "limit": round(n.limit, 2), "state": n.state,
                "valve_closed": n.valve_closed, "blocked": n.blocked,
            } for n in self.order],
            "leaks": {k: v["rate"] for k, v in self.leaks.items()},
            "settings": self.settings,
            "events": list(self.events)[:25],
            "stats": {
                "leaked_l": round(st["leaked_l"], 2),
                "supplied_l": round(st["supplied_l"], 1),
                "alerts_raised": st["alerts_raised"],
                "auto_shutoffs": st["auto_shutoffs"],
                "saved_l": round(st["saved_l"], 0),
                "avg_delay_s": round(sum(delays) / len(delays), 2) if delays else None,
            },
        }

    def history_columns(self, n=240):
        rows = list(self.history)[-n:]
        flows = {nid: [r["flows"][nid] for r in rows] for nid in self.nodes}
        outlet = [sum(r["flows"][c.id] for c in self.nodes["S0"].children)
                  for r in rows]
        return {
            "t": [round(r["tick"] * SAMPLE_INTERVAL_S, 2) for r in rows],
            "inlet": flows["S0"], "outlet": outlet,
            "loss": [r["loss"] for r in rows],
            "limit": [r["limit"] for r in rows],
            "flows": flows,
        }


def _now():
    return datetime.now().isoformat(timespec="seconds")
