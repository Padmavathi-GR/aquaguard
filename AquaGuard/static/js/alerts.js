/* alerts.js - alert history and notification log */
let filter = "all";

function actions(a) {
  let h = "";
  if (!a.acknowledged && a.status !== "resolved")
    h += `<button class="btn sm" data-ack="${a.id}">Acknowledge</button> `;
  if (IS_ADMIN && a.status !== "resolved")
    h += `<button class="btn sm" data-res="${a.id}">Mark resolved</button>`;
  if (a.acknowledged && a.status !== "resolved") h = `<span class="muted">ack'd</span> ` + h;
  return h;
}

async function loadAlerts() {
  const rows = await api("/api/alerts?status=" + filter);
  const tb = $("#alertTable tbody");
  if (!rows.length) {
    tb.innerHTML = `<tr><td colspan="11" class="empty">No alerts in this view.</td></tr>`;
    return;
  }
  tb.innerHTML = rows.map(a => `<tr>
    <td>${a.id}</td><td>${timeOnly(a.ts)}</td><td>${a.sim_time || ""}</td>
    <td>${esc(a.zone)}<br><small class="muted">sensor ${a.node}</small></td><td>${esc(a.kind)}</td>
    <td><span class="tag ${a.severity}">${a.severity}</span></td>
    <td class="num">${fmt(a.peak_loss, 2)}</td><td class="num">${a.detection_delay_s == null ? "-" : fmt(a.detection_delay_s, 2)}</td>
    <td>${esc(a.action || "")}${a.est_saved_l ? `<br><small class="muted">~${Math.round(a.est_saved_l)} L saved</small>` : ""}</td>
    <td><span class="tag ${a.status}">${a.status}</span></td><td>${actions(a)}</td></tr>`).join("");
  $$("[data-ack]").forEach(b => b.addEventListener("click", () =>
    api("/api/alerts/" + b.dataset.ack + "/ack", { method: "POST" }).then(loadAlerts)));
  $$("[data-res]").forEach(b => b.addEventListener("click", () =>
    api("/api/alerts/" + b.dataset.res + "/resolve", { method: "POST" })
      .then(() => { toast("Alert marked resolved", "ok"); loadAlerts(); })
      .catch(e => toast(e.message, "err"))));
}

async function loadNotes() {
  const rows = await api("/api/notifications?limit=120");
  const tb = $("#noteTable tbody");
  tb.innerHTML = rows.length ? rows.map(n => `<tr>
    <td>${timeOnly(n.ts)}</td><td>${esc(n.channel)}</td><td>${esc(n.recipient)}</td>
    <td>${esc(n.message)}</td><td>#${n.alert_id}</td></tr>`).join("")
    : `<tr><td colspan="5" class="empty">No notifications yet.</td></tr>`;
}

$$("#alertFilter button").forEach(b => b.addEventListener("click", () => {
  filter = b.dataset.f;
  $$("#alertFilter button").forEach(x => x.classList.toggle("on", x === b));
  loadAlerts();
}));

startPolling(() => {}, 1000);
loadAlerts(); loadNotes();
setInterval(() => { loadAlerts(); loadNotes(); }, 2000);
