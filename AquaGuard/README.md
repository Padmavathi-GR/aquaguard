# AquaGuard - IoT-Based Water Leakage Detection and Localisation for Apartment Communities

**Software simulation (no hardware needed)**
VTU - BCS309P1 Community / Societal Project (Project-Based Learning)
SAHYADRI College of Engineering & Management, Mangaluru - 2026-27

Team: Dona Henry Pinto (4SF25CS070), Padmavathi G R (4SF25CS142),
Raksha L Pai (4SF25CS162), Shraddha Acharya (4SF25CS189)
Guide: Dr. Joyline Germine D'sa, Professor, Dept. of CSE

---

## 1. Run it in VS Code (3 steps)

Requirements: **Python 3.9 or newer** (check with `python --version`).

1. Unzip the folder and open it in VS Code: **File > Open Folder > AquaGuard**.
2. Open the terminal in VS Code (**Ctrl + `**) and run:

   **Windows**
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python app.py
   ```
   **macOS / Linux**
   ```
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   python app.py
   ```
   (Shortcut: double-click `run.bat` on Windows, or run `./run.sh` on macOS/Linux.)
3. Open **http://127.0.0.1:5000** in the browser.

You can also press **F5** in VS Code and pick *AquaGuard: run web app*.

Visitors who open the link are signed in automatically as a **view-only guest** (no password).
Use the accounts below only for full control (local defaults).
When hosting online, set the environment variable `AQUAGUARD_ADMIN_PASSWORD` to your own password.

| Account  | Password   | Rights       |
|----------|------------|--------------|
| `admin`  | `admin123` | Full control |
| `warden` | `warden123`| View only    |

Only one library is needed (Flask). The charts are drawn with plain JavaScript, so
the demo works **without internet**.

## 2. What the software does

The abstract describes flow sensors on a main pipe and its branches, a threshold
comparison on a microcontroller, an LCD, a cloud dashboard and alerts. This project
reproduces every part in software:

| Hardware design (abstract)             | This software                                   |
|----------------------------------------|-------------------------------------------------|
| Flow sensors on inlet / branches       | 13 virtual sensors with realistic noise         |
| ATmega328 threshold comparison         | `Simulation._detect()` in `engine.py`           |
| LCD display                            | 16x2 LCD emulator on the dashboard              |
| Wi-Fi -> cloud                         | Flask REST API -> SQLite database               |
| Dashboard / mobile app                 | Responsive web app (works on a phone browser)   |
| Notifications to users / maintenance   | Simulated push + SMS to estate manager and affected residents |
| Relay + motor shut-off (future work)   | Valve model with automatic shut-off             |

**Network simulated:** Main inlet -> 3 blocks (A, B, C) -> 3 flats each. Household
demand follows a realistic day cycle (morning and evening peaks, quiet night).

**Detection algorithm**

1. For every node with downstream sensors: `loss = inflow - sum(outflows)`.
2. Suspicious if `loss > max(absolute threshold, % of inflow)`.
3. Must persist for N consecutive samples (default 3 x 0.25 s = 0.75 s) - this removes noise.
4. The mismatch sits between a sensor and the sensors below it, which **localises** the leak to that pipe section.
5. Flats have no sensor below them, so continuous flow during 01:00-04:30 is flagged as an internal leak (dripping tap / running toilet).
6. Confirmed pipe leak -> alert + notifications + valve closes (auto shut-off). After repair, re-opening the valve triggers a *verification* phase.

**Alarm sounds** (browser, played when a new alert arrives while a page is open):
Low = one soft beep, Medium = two beeps, High = four fast beeps, Critical = siren.
**Repair behaviour:** *Repair all leaks* automatically re-opens valves the system closed, then the
detector verifies the repair. Valves you closed by hand stay closed until you open them.

## 3. Demo script for your presentation (5 minutes)

1. **Dashboard** - show the live network, inlet = outlet, LCD says `STATUS: NORMAL`.
2. **Simulation Lab -> "Pipe burst in Block A"** - the Block A sensor turns red, an alert
   appears, the valve closes in under a second, flats below lose flow, other blocks continue.
3. **Lab -> "Slow leak in Block B"** with auto shut-off switched off - show the loss chart
   crossing the threshold and the alert (no shut-off).
4. **Lab -> "Night-time dripping tap"** - flat-level detection.
5. **Alerts page** - alert history, delay in seconds, notifications log, CSV export.
6. Lab: *Repair all leaks*, then re-open the valve -> detector verifies -> alert resolves.
7. **Evaluation page** - run the experiment: detection rate, delay, false alarms.
8. **Log in as `warden`** to show role-based (view-only) access.

## 4. Project structure

```
AquaGuard/
  app.py            Flask web server + REST API + login
  engine.py         Pipe network, sensor model, leak detector, auto shut-off
  simulator.py      Background thread that "runs the hardware" and scenarios
  database.py       SQLite storage (users, readings, alerts, notifications)
  evaluation.py     Automated experiments (detection rate / delay / false alarms)
  templates/        HTML pages (Jinja2)
  static/css, js/   Styling, charts, pipeline map, page scripts
  tests/            15 unit tests for the engine
  data/             SQLite database is created here on first run
```

Run the tests: `python -m unittest discover tests -v`

## 5. API (for the report)

| Method | Route                       | Purpose                              |
|--------|-----------------------------|--------------------------------------|
| GET    | `/api/state`                | Live sensor values, states, stats    |
| GET    | `/api/history?n=240`        | Recent samples for charts            |
| GET    | `/api/alerts?status=open`   | Alert history                        |
| GET    | `/api/notifications`        | Notification log                     |
| POST   | `/api/leak`                 | Inject a leak (admin)                |
| POST   | `/api/valve`                | Open / close a valve (admin)         |
| POST   | `/api/settings`             | Change thresholds (admin)            |
| POST   | `/api/evaluation/run`       | Run the evaluation (admin)           |
| GET    | `/api/export/alerts.csv`    | Export alerts / readings             |

## 6. Honest limitations (mention these in the viva)

- All flows, demand patterns and sensor noise are **simulated**; no real water was measured.
- Leaks below the threshold (1 L/min default) are ignored by design, and small leaks are
  harder to catch at peak-demand hours because the relative threshold (6 %) is larger
  (see the Evaluation matrix). Lower thresholds find smaller leaks but risk false alarms.
- Pipe transit time, pressure and sensor calibration drift are not modelled.
- "Water saved" assumes a 30-minute manual response - an estimate, not a measurement.
- Notifications are simulated (logged), not sent over real SMS / push services.

## 7. Troubleshooting

- *Port 5000 busy* (common on macOS): change `port=5000` at the bottom of `app.py`.
- *`python` not found on Windows*: try `py -m venv .venv` and `py app.py`.
- *Reset the demo data*: stop the app and delete `data/aquaguard.db`.
