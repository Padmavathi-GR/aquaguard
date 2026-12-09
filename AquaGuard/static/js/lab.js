/* lab.js - simulation lab: fault injection, settings, valves */
const map = new NetworkMap($("#map"), {
  showTruth: true,
  onSelect: id => { if (IS_ADMIN) { $("#leakNode").value = id; map.select(id); } },
});
const lossChart = new LineChart($("#chartLoss"), {
  series: [
    { key: "loss", label: "Inlet - outlet (L/min)", color: "#dc2626", fill: true },
    { key: "limit", label: "Threshold", color: "#d97706", dashed: true },
  ],
  xFormat: v => v.toFixed(0) + "s",
});

const SETTING_DEFS = [
  { key: "abs_threshold", label: "Absolute threshold (L/min)", min: 0.2, max: 10, step: 0.1 },
  { key: "pct_threshold", label: "Relative threshold (% of inflow)", min: 1, max: 30, step: 0.5 },
  { key: "confirm_samples", label: "Confirmation samples (x 0.25 s)", min: 1, max: 20, step: 1 },
  { key: "noise_level", label: "Sensor noise (x normal)", min: 0, max: 4, step: 0.1 },
  { key: "clock_speed", label: "Day-cycle speed (sim min / sample)", min: 0.1, max: 10, step: 0.1 },
];
const SWITCH_DEFS = [
  { key: "auto_shutoff", label: "Auto shut-off of leaking pipe sections" },
  { key: "shutoff_flats", label: "Also auto-close individual flat valves" },
];

let built = false, lastNodes = null;

function post(url, body, okMsg) {
  return api(url, { method: "POST", body }).then(r => { if (okMsg) toast(okMsg, "ok"); return r; })
    .catch(e => toast(e.message, "err"));
}

function buildStatic(s) {
  // leak location selector
  $("#leakNode").innerHTML = s.nodes.map(n =>
    `<option value="${n.id}">${n.id} - ${esc(n.section)}</option>`).join("");
  // settings
  const box = $("#settingsForm");
  box.innerHTML = SETTING_DEFS.map(d => `
    <div class="row-set"><span>${d.label}</span><b id="sv-${d.key}"></b>
      <input type="range" class="admin-only" id="sr-${d.key}" min="${d.min}" max="${d.max}" step="${d.step}"></div>`).join("") +
    SWITCH_DEFS.map(d => `<label class="switch"><span>${d.label}</span>
      <input type="checkbox" class="admin-only" id="sw-${d.key}"></label>`).join("");
  SETTING_DEFS.forEach(d => {
    const el = $("#sr-" + d.key);
    el.addEventListener("input", () => { $("#sv-" + d.key).textContent = el.value; el.dataset.dirty = "1"; });
    el.addEventListener("change", async () => {
      await post("/api/settings", { [d.key]: parseFloat(el.value) });
      el.dataset.dirty = "";
    });
  });
  SWITCH_DEFS.forEach(d => {
    $("#sw-" + d.key).addEventListener("change", e =>
      post("/api/settings", { [d.key]: e.target.checked }));
  });
  // valves
  $("#valveList").innerHTML = s.nodes.map(n =>
    `<div class="valve" id="valve-${n.id}"><div class="vn"><b>V${n.id.slice(1)}</b><small>${esc(n.name)}</small></div>
      <button class="btn sm admin-only" data-valve="${n.id}">...</button></div>`).join("");
  $$("[data-valve]").forEach(b => b.addEventListener("click", () => {
    const n = lastNodes.find(x => x.id === b.dataset.valve);
    post("/api/valve", { node: n.id, open: n.valve_closed });
  }));
  if (!IS_ADMIN) $$(".admin-only").forEach(el => (el.disabled = true));
  built = true;
}

function onState(s) {
  lastNodes = s.nodes;
  if (!built) buildStatic(s);
  map.update(s);

  SETTING_DEFS.forEach(d => {
    const el = $("#sr-" + d.key);
    if (!el.dataset.dirty && document.activeElement !== el) el.value = s.settings[d.key];
    $("#sv-" + d.key).textContent = s.settings[d.key];
  });
  SWITCH_DEFS.forEach(d => ($("#sw-" + d.key).checked = !!s.settings[d.key]));

  s.nodes.forEach(n => {
    const row = $("#valve-" + n.id);
    row.classList.toggle("closed", n.valve_closed);
    const b = $("button", row);
    b.textContent = n.valve_closed ? "Open" : "Close";
    if (!IS_ADMIN) b.disabled = true;
  });

  const ids = Object.keys(s.leaks);
  $("#leakList").innerHTML = ids.length ? ids.map(id =>
    `<span class="chip">${id}: ${s.leaks[id].toFixed(1)} L/min` +
    (IS_ADMIN ? `<button title="Repair" data-fix="${id}">&times;</button>` : "") + `</span>`).join("")
    : `<span class="muted">No leaks injected.</span>`;
  $$("[data-fix]").forEach(b => b.addEventListener("click", () =>
    api("/api/leak/" + b.dataset.fix, { method: "DELETE" }).then(() => toast("Leak repaired", "ok"))));

  $("#btnPause").textContent = s.paused ? "Resume" : "Pause";
  window._paused = s.paused;
}

$("#leakRate").addEventListener("input", e => ($("#leakRateV").textContent = parseFloat(e.target.value).toFixed(1)));
$("#btnInject").addEventListener("click", () =>
  post("/api/leak", { node: $("#leakNode").value, rate: parseFloat($("#leakRate").value) },
       "Leak injected - watch the detector respond"));
$("#btnFixAll").addEventListener("click", () =>
  api("/api/leak/all", { method: "DELETE" }).then(() => toast("All leaks repaired", "ok")));
$$("[data-scn]").forEach(b => b.addEventListener("click", () =>
  post("/api/scenario", { name: b.dataset.scn }, "Scenario loaded")));
$$("[data-clock]").forEach(b => b.addEventListener("click", () =>
  post("/api/sim", { action: "clock", hour: parseInt(b.dataset.clock, 10), minute: 0 }, "Clock set")));
$("#btnPause").addEventListener("click", () =>
  post("/api/sim", { action: window._paused ? "resume" : "pause" }));
$("#btnReset").addEventListener("click", () => {
  if (confirm("Reset the simulation? Leaks, valves and open alerts are cleared.")) {
    post("/api/sim", { action: "reset" }, "Simulation reset");
  }
});
if (!IS_ADMIN) { $("#btnPause").disabled = true; $("#btnReset").disabled = true; }

startPolling(onState, 500);
setInterval(async () => {
  try { const h = await api("/api/history?n=240"); lossChart.draw(h.t, h); } catch (e) { /* ignore */ }
}, 1000);
