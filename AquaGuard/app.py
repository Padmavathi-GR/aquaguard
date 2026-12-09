"""
AquaGuard - IoT-Based Water Leakage Detection and Localisation
for Apartment Communities  (software simulation)

VTU  |  BCS309P1 Community / Societal Project
SAHYADRI College of Engineering & Management, Mangaluru

Run:   python app.py        then open  http://127.0.0.1:5000
"""
import csv
import io
import os
from functools import wraps

from flask import (Flask, Response, jsonify, redirect, render_template,
                   request, session, url_for)

from database import Database
from engine import SAMPLE_INTERVAL_S
from evaluation import run_evaluation
from simulator import SCENARIOS, Simulator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.secret_key = os.environ.get("AQUAGUARD_SECRET", "aquaguard-college-demo-key")

db = Database(os.path.join(BASE_DIR, "data", "aquaguard.db"))
simulator = Simulator(db)
simulator.start()          # starts on import so it also works under gunicorn
last_evaluation = {"result": None}

PROJECT = {
    "title": "IoT-Based Water Leakage Detection and Localisation for Apartment Communities",
    "short": "AquaGuard",
    "course": "BCS309P1 - Community / Societal Project (Project-Based Learning)",
    "college": "SAHYADRI College of Engineering & Management, Mangaluru",
    "university": "Visvesvaraya Technological University, Belagavi",
    "year": "2026 - 27",
    "guide": "Dr. Joyline Germine D'sa",
    "guide_role": "Professor, Department of CSE",
    "team": [
        ("Dona Henry Pinto", "4SF25CS070"),
        ("Padmavathi G R", "4SF25CS142"),
        ("Raksha L Pai", "4SF25CS162"),
        ("Shraddha Acharya", "4SF25CS189"),
    ],
}


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user" not in session:
            if request.path.startswith("/api/"):
                return jsonify(error="Not logged in"), 401
            return redirect(url_for("login"))
        return f(*a, **kw)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if "user" not in session:
            return jsonify(error="Not logged in"), 401
        if session.get("role") != "admin":
            return jsonify(error="View-only account: administrator rights required"), 403
        return f(*a, **kw)
    return wrapper


@app.before_request
def auto_guest():
    """Anyone with the link gets a view-only guest session (no password)."""
    if "user" not in session and request.endpoint not in ("login", "static"):
        session.update(user="guest", role="viewer", full_name="Guest visitor")


@app.context_processor
def inject_globals():
    return {"project": PROJECT, "user": session.get("user"),
            "full_name": session.get("full_name"), "role": session.get("role")}


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = db.verify_user(request.form.get("username", "").strip(),
                           request.form.get("password", ""))
        if u:
            session.update(user=u["username"], role=u["role"],
                           full_name=u["full_name"])
            return redirect(url_for("dashboard"))
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("dashboard"))


@app.route("/")
@login_required
def dashboard():
    return render_template("dashboard.html", page="dashboard")


@app.route("/lab")
@login_required
def lab():
    return render_template("lab.html", page="lab", scenarios=SCENARIOS)


@app.route("/alerts")
@login_required
def alerts_page():
    return render_template("alerts.html", page="alerts")


@app.route("/evaluation")
@login_required
def evaluation_page():
    return render_template("evaluation.html", page="evaluation")


@app.route("/about")
@login_required
def about():
    return render_template("about.html", page="about")


# --------------------------------------------------------------------------
# API - read
# --------------------------------------------------------------------------
@app.get("/api/state")
@login_required
def api_state():
    with simulator.lock:
        snap = simulator.sim.snapshot()
        snap["paused"] = simulator.paused
    snap["sample_interval_s"] = SAMPLE_INTERVAL_S
    snap["alert_counts"] = db.counts()
    return jsonify(snap)


@app.get("/api/history")
@login_required
def api_history():
    n = max(20, min(600, request.args.get("n", 240, type=int)))
    with simulator.lock:
        return jsonify(simulator.sim.history_columns(n))


@app.get("/api/alerts")
@login_required
def api_alerts():
    return jsonify(db.list_alerts(request.args.get("status", "all"),
                                  request.args.get("limit", 200, type=int)))


@app.get("/api/notifications")
@login_required
def api_notifications():
    return jsonify(db.list_notifications(request.args.get("limit", 50, type=int)))


@app.get("/api/export/<kind>.csv")
@login_required
def api_export(kind):
    if kind == "readings":
        rows = db.export_readings()
        cols = ["ts", "sim_time", "node", "flow", "loss"]
    elif kind == "alerts":
        rows = db.list_alerts("all", 5000)
        cols = ["id", "ts", "sim_time", "node", "zone", "kind", "severity",
                "status", "peak_loss", "detection_delay_s", "action",
                "est_saved_l", "resolved_ts"]
    else:
        return jsonify(error="unknown export"), 404
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c, "") for c in cols])
    return Response(buf.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": "attachment; filename=aquaguard_%s.csv" % kind})


# --------------------------------------------------------------------------
# API - control (administrator only)
# --------------------------------------------------------------------------
@app.post("/api/leak")
@admin_required
def api_leak_add():
    d = request.get_json(force=True)
    try:
        with simulator.lock:
            simulator.sim.inject_leak(d.get("node"), d.get("rate", 2))
    except (ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True)


@app.delete("/api/leak/<node>")
@admin_required
def api_leak_fix(node):
    with simulator.lock:
        if node == "all":
            simulator.sim.clear_leaks()
        else:
            simulator.sim.fix_leak(node)
    return jsonify(ok=True)


@app.post("/api/valve")
@admin_required
def api_valve():
    d = request.get_json(force=True)
    with simulator.lock:
        if d.get("node") not in simulator.sim.nodes:
            return jsonify(error="Unknown valve"), 400
        simulator.sim.set_valve(d["node"], not d.get("open", False))
    return jsonify(ok=True)


@app.post("/api/settings")
@admin_required
def api_settings():
    with simulator.lock:
        s = simulator.sim.update_settings(request.get_json(force=True))
    return jsonify(s)


@app.post("/api/sim")
@admin_required
def api_sim():
    d = request.get_json(force=True)
    action = d.get("action")
    if action == "pause":
        simulator.paused = True
    elif action == "resume":
        simulator.paused = False
    elif action == "reset":
        simulator.reset()
    elif action == "clock":
        with simulator.lock:
            simulator.sim.set_clock(int(d.get("hour", 6)), int(d.get("minute", 0)))
    else:
        return jsonify(error="unknown action"), 400
    return jsonify(ok=True)


@app.post("/api/scenario")
@admin_required
def api_scenario():
    name = request.get_json(force=True).get("name")
    if name not in SCENARIOS:
        return jsonify(error="unknown scenario"), 400
    simulator.apply_scenario(name)
    return jsonify(ok=True)


@app.post("/api/alerts/<int:alert_id>/ack")
@login_required
def api_alert_ack(alert_id):
    db.update_alert(alert_id, acknowledged=1)
    return jsonify(ok=True)


@app.post("/api/alerts/<int:alert_id>/resolve")
@admin_required
def api_alert_resolve(alert_id):
    with simulator.lock:
        if db.get_alert(alert_id) is None:
            return jsonify(error="no such alert"), 404
        simulator.sim.resolve_alert(alert_id)
    db.update_alert(alert_id, status="resolved")
    return jsonify(ok=True)


@app.post("/api/evaluation/run")
@admin_required
def api_eval_run():
    trials = max(2, min(25, int((request.get_json(silent=True) or {}).get("trials", 10))))
    with simulator.lock:
        settings = dict(simulator.sim.settings)
    result = run_evaluation(trials=trials, settings=settings)
    last_evaluation["result"] = result
    return jsonify(result)


@app.get("/api/evaluation/last")
@login_required
def api_eval_last():
    return jsonify(last_evaluation["result"])


if __name__ == "__main__":
    # HOST=0.0.0.0 lets other devices on your network connect
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    print("\n  AquaGuard is running  ->  http://127.0.0.1:%d" % port)
    print("  Login: admin / admin123   (full control)")
    print("         warden / warden123 (view only)\n")
    app.run(host=host, port=port, debug=False, threaded=True)
