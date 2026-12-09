/* common.js - helpers shared by all pages */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const IS_ADMIN = window.APP_ROLE === "admin";

async function api(url, opts = {}) {
  const init = { method: opts.method || "GET", headers: { "Content-Type": "application/json" } };
  if (opts.body !== undefined) init.body = JSON.stringify(opts.body);
  const res = await fetch(url, init);
  if (res.status === 401) { location.href = "/login"; throw new Error("Not logged in"); }
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) throw new Error((data && data.error) || res.statusText);
  return data;
}

function toast(msg, type = "info") {
  const t = document.createElement("div");
  t.className = "toast " + type;
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), 4500);
}

function fmt(n, d = 1) {
  return (n === null || n === undefined || isNaN(n)) ? "--" : Number(n).toFixed(d);
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function timeOnly(iso) { return iso ? String(iso).replace("T", " ").slice(11) : ""; }

/* Different alarm sound for each severity level */
const ALARMS = {
  Low:      { freq: [660],           count: 1, len: 0.30, gap: 0.40, vol: 0.12, wave: "sine"     },
  Medium:   { freq: [740],           count: 2, len: 0.25, gap: 0.40, vol: 0.20, wave: "triangle" },
  High:     { freq: [880],           count: 4, len: 0.18, gap: 0.28, vol: 0.28, wave: "square"   },
  Critical: { freq: [1000, 700],     count: 8, len: 0.22, gap: 0.24, vol: 0.35, wave: "sawtooth" },  // siren
};
function beep(severity) {
  try {
    const a = ALARMS[severity] || ALARMS.Medium;
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    let t = ctx.currentTime;
    for (let i = 0; i < a.count; i++) {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = a.wave; o.frequency.value = a.freq[i % a.freq.length]; g.gain.value = a.vol;
      o.connect(g); g.connect(ctx.destination);
      o.start(t); o.stop(t + a.len); t += a.gap;
    }
    setTimeout(() => ctx.close(), (t - ctx.currentTime) * 1000 + 300);
  } catch (e) { /* audio blocked */ }
}

/* Disable admin-only controls for view-only users */
document.addEventListener("DOMContentLoaded", () => {
  if (!IS_ADMIN) $$(".admin-only").forEach(el => { el.disabled = true; el.title = "Administrator only"; });
});

/* Look up the newest alert and play the sound that matches its severity */
async function announceNewAlert() {
  let sev = "Medium", where = "";
  try {
    const rows = await api("/api/alerts?limit=1");
    if (rows.length) { sev = rows[0].severity; where = " in " + rows[0].zone; }
  } catch (e) { /* use defaults */ }
  toast(sev + " leak alert" + where, "alert");
  beep(sev);
}

/* Top-bar status shared by every page.  Returns the state for page scripts. */
const STATUS_CLASS = {
  "NORMAL": "ok", "LEAK DETECTED": "bad", "SECTION ISOLATED": "iso",
  "VERIFYING": "verify", "CHECKING": "warn",
};
let lastAlertSeq = null;

function updateTopbar(s) {
  $("#simClock").textContent = "Sim time " + s.clock + (s.paused ? " (paused)" : "");
  const p = $("#statusPill");
  p.textContent = s.status;
  p.className = "pill " + (STATUS_CLASS[s.status] || "");
  const open = s.alert_counts ? s.alert_counts.open : 0;
  const b = $("#navBadge");
  b.textContent = open;
  b.classList.toggle("hidden", !open);
  const seq = s.stats.alerts_raised;
  if (lastAlertSeq !== null && seq > lastAlertSeq) {
    announceNewAlert();
  }
  lastAlertSeq = seq;
}

/* Poll /api/state and hand it to a page-specific callback */
function startPolling(onState, ms = 500) {
  let busy = false;
  async function tick() {
    if (busy) return;
    busy = true;
    try {
      const s = await api("/api/state");
      updateTopbar(s);
      onState(s);
    } catch (e) {
      const p = $("#statusPill");
      if (p) { p.textContent = "offline"; p.className = "pill bad"; }
    }
    busy = false;
  }
  tick();
  setInterval(tick, ms);
}
