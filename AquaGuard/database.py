"""
database.py - SQLite storage (the "cloud database" of the prototype)
====================================================================
Tables: users, readings, alerts, notifications.
Implements the same sink interface as engine.MemorySink so the simulation
engine can write alerts straight into the database.
"""
import os
import sqlite3
import threading
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

ALERT_COLUMNS = {
    "ts", "sim_time", "node", "zone", "kind", "severity", "status",
    "peak_loss", "in_flow", "detection_delay_s", "action", "est_saved_l",
    "recurrences", "acknowledged", "resolved_ts",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, sim_time TEXT NOT NULL,
    node TEXT NOT NULL, flow REAL NOT NULL, loss REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, sim_time TEXT, node TEXT, zone TEXT, kind TEXT,
    severity TEXT, status TEXT, peak_loss REAL, in_flow REAL,
    detection_delay_s REAL, action TEXT, est_saved_l REAL DEFAULT 0,
    recurrences INTEGER DEFAULT 0, acknowledged INTEGER DEFAULT 0,
    resolved_ts TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, channel TEXT, recipient TEXT, message TEXT, alert_id INTEGER
);
"""

# The admin password can be set with the AQUAGUARD_ADMIN_PASSWORD environment
# variable (do this when hosting online). Local default: admin123.
ADMIN_PASSWORD = os.environ.get("AQUAGUARD_ADMIN_PASSWORD", "admin123")
DEMO_USERS = [
    ("admin", ADMIN_PASSWORD, "System Administrator", "admin"),
    ("warden", "warden123", "Hostel Warden (view only)", "viewer"),
]


def _now():
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.executescript(SCHEMA)
            for u, p, name, role in DEMO_USERS:
                if not self.conn.execute(
                        "SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
                    self.conn.execute(
                        "INSERT INTO users(username,password_hash,full_name,role)"
                        " VALUES (?,?,?,?)",
                        (u, generate_password_hash(p), name, role))
            # keep the admin password in sync with the environment variable
            self.conn.execute(
                "UPDATE users SET password_hash=? WHERE username='admin'",
                (generate_password_hash(ADMIN_PASSWORD),))
            self.conn.commit()

    # ---- users -----------------------------------------------------------
    def verify_user(self, username, password):
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            return dict(row)
        return None

    # ---- sink interface (used by the engine) -------------------------------
    def create_alert(self, alert):
        cols = [c for c in alert if c in ALERT_COLUMNS]
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO alerts(%s) VALUES (%s)" % (
                    ",".join(cols), ",".join("?" * len(cols))),
                [alert[c] for c in cols])
            self.conn.commit()
            return cur.lastrowid

    def update_alert(self, alert_id, **fields):
        fields = {k: v for k, v in fields.items() if k in ALERT_COLUMNS}
        if not fields or alert_id is None:
            return
        with self.lock:
            self.conn.execute(
                "UPDATE alerts SET %s WHERE id=?" % ",".join(
                    "%s=?" % k for k in fields),
                list(fields.values()) + [alert_id])
            self.conn.commit()

    def notify(self, note):
        with self.lock:
            self.conn.execute(
                "INSERT INTO notifications(ts,channel,recipient,message,alert_id)"
                " VALUES (?,?,?,?,?)",
                (note["ts"], note["channel"], note["recipient"],
                 note["message"], note.get("alert_id")))
            self.conn.commit()

    # ---- readings ---------------------------------------------------------
    def add_readings(self, sim_time, rows):
        ts = _now()
        with self.lock:
            self.conn.executemany(
                "INSERT INTO readings(ts,sim_time,node,flow,loss) VALUES (?,?,?,?,?)",
                [(ts, sim_time, n, f, l) for n, f, l in rows])
            self.conn.commit()

    def prune_readings(self, keep=30000):
        with self.lock:
            self.conn.execute(
                "DELETE FROM readings WHERE id <= "
                "(SELECT COALESCE(MAX(id),0) FROM readings) - ?", (keep,))
            self.conn.commit()

    def export_readings(self, limit=5000):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT ts,sim_time,node,flow,loss FROM readings "
                "ORDER BY id DESC LIMIT ?", (limit,))][::-1]

    # ---- alerts / notifications -------------------------------------------
    def list_alerts(self, status=None, limit=200):
        q, args = "SELECT * FROM alerts", []
        if status and status != "all":
            if status == "open":
                q += " WHERE status IN ('active','isolated','verifying')"
            else:
                q += " WHERE status=?"
                args.append(status)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            return [dict(r) for r in self.conn.execute(q, args)]

    def get_alert(self, alert_id):
        with self.lock:
            r = self.conn.execute("SELECT * FROM alerts WHERE id=?",
                                  (alert_id,)).fetchone()
        return dict(r) if r else None

    def list_notifications(self, limit=50):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,))]

    def close_stale_alerts(self, note="session ended"):
        with self.lock:
            self.conn.execute(
                "UPDATE alerts SET status='resolved', resolved_ts=?, "
                "action=COALESCE(action,'') || ' (' || ? || ')' "
                "WHERE status IN ('active','isolated','verifying')",
                (_now(), note))
            self.conn.commit()

    def counts(self):
        with self.lock:
            r = self.conn.execute(
                "SELECT COUNT(*) total, "
                "SUM(status IN ('active','isolated','verifying')) open_alerts "
                "FROM alerts").fetchone()
        return {"total": r["total"] or 0, "open": r["open_alerts"] or 0}
