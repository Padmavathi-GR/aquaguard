/* dashboard.js - live monitoring page */
const map = new NetworkMap($("#map"), { showTruth: false });
const flowChart = new LineChart($("#chartFlow"), {
  series: [
    { key: "inlet", label: "Inlet", color: "#0284c7", fill: true },
    { key: "outlet", label: "Outlet (sum of blocks)", color: "#16a34a" },
  ],
  xFormat: v => v.toFixed(0) + "s",
});
const lossChart = new LineChart($("#chartLoss"), {
  series: [
    { key: "loss", label: "Inlet - outlet", color: "#dc2626", fill: true },
    { key: "limit", label: "Threshold", color: "#d97706", dashed: true },
  ],
  yMin: 0, yMax: null, xFormat: v => v.toFixed(0) + "s",
});

function renderSensors(nodes) {
  const tb = $("#sensorTable tbody");
  if (!tb.children.length) {
    tb.innerHTML = nodes.map(n =>
      `<tr id="row-${n.id}"><td><b>${n.id}</b></td><td>${esc(n.name)}</td>` +
      `<td class="num f"></td><td class="num l"></td><td class="v"></td></tr>`).join("");
  }
  nodes.forEach(n => {
    const r = $("#row-" + n.id);
    $(".f", r).textContent = n.flow.toFixed(1);
    $(".l", r).textContent = n.type === "flat" && n.loss === 0 ? "-" : n.loss.toFixed(2);
    $(".v", r).innerHTML = `<span class="vstate ${n.valve_closed ? "closed" : "open"}">${n.valve_closed ? "CLOSED" : "open"}</span>`;
  });
}

function renderEvents(events) {
  $("#eventLog").innerHTML = events.map(e =>
    `<li><time>${e.t}</time><span class="${e.level}">${esc(e.msg)}</span></li>`).join("");
}

function onState(s) {
  $("#kInlet").textContent = fmt(s.inlet);
  $("#kOutlet").textContent = fmt(s.outlet);
  $("#kLoss").textContent = fmt(Math.max(0, s.loss));
  $("#kLossPct").textContent = "L/min (" + fmt(Math.max(0, s.loss_pct)) + "% of inlet)";
  $("#kLossCard").className = "kpi" + (s.status === "LEAK DETECTED" ? " alert" : "");
  $("#kStatus").textContent = s.status;
  $("#kOpen").textContent = s.alert_counts.open + " open alert" + (s.alert_counts.open === 1 ? "" : "s");
  $("#kLost").textContent = fmt(s.stats.leaked_l, 1);
  $("#kSaved").textContent = Math.round(s.stats.saved_l).toLocaleString();
  $("#lcd1").textContent = s.lcd[0];
  $("#lcd2").textContent = s.lcd[1];
  map.update(s);
  renderSensors(s.nodes);
  renderEvents(s.events);
}

async function refreshHistory() {
  try {
    const h = await api("/api/history?n=240");
    flowChart.draw(h.t, h);
    lossChart.draw(h.t, h);
  } catch (e) { /* ignore */ }
}

async function refreshAlerts() {
  try {
    const rows = await api("/api/alerts?limit=6");
    const tb = $("#recentAlerts tbody");
    if (!rows.length) { tb.innerHTML = `<tr><td colspan="6" class="empty">No alerts yet. Open the Simulation Lab to inject a leak.</td></tr>`; return; }
    tb.innerHTML = rows.map(a =>
      `<tr><td>${a.id}</td><td>${timeOnly(a.ts)}</td><td>${esc(a.zone)}</td>` +
      `<td><span class="tag ${a.severity}">${a.severity}</span></td><td class="num">${fmt(a.peak_loss)}</td>` +
      `<td><span class="tag ${a.status}">${a.status}</span></td></tr>`).join("");
  } catch (e) { /* ignore */ }
}

startPolling(onState, 500);
refreshHistory(); refreshAlerts();
setInterval(refreshHistory, 1000);
setInterval(refreshAlerts, 2000);
