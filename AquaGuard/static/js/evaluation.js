/* evaluation.js - run and display the automated evaluation */
const COLORS = ["#0284c7", "#16a34a", "#d97706", "#7c3aed"];
const rateChart = new LineChart($("#chartRate"), { yMin: 0, yMax: 100, points: true, yFormat: v => v + "%", xFormat: v => v + " L/min" });
const delayChart = new LineChart($("#chartDelay"), { yMin: 0, points: true, yFormat: v => v.toFixed(2), xFormat: v => v + " L/min" });
let lastResult = null;

function heatColor(p) {
  if (p === null) return "#f1f5f9";
  const hue = Math.round(p * 1.2);          // 0 (red) .. 120 (green)
  return `hsl(${hue}, 70%, ${88 - 18 * (p / 100)}%)`;
}

function render(r) {
  lastResult = r;
  $("#evalOut").classList.remove("hidden");
  $("#eExp").textContent = r.summary.total_experiments;
  $("#eRate").textContent = r.summary.overall_detection_pct + "%";
  $("#eDelay").textContent = r.summary.mean_delay_s == null ? "--" : r.summary.mean_delay_s.toFixed(2);
  $("#eFalse").textContent = r.false_alarm.alerts;
  $("#eFalseSub").textContent = "in " + r.false_alarm.sim_days + " simulated days";

  const pipeRows = r.rows.filter(x => r.pipe_zones.some(z => z.id === x.zone));
  const rates = [...new Set(pipeRows.map(x => x.rate))];
  const rateData = {}, delayData = {};
  const sRate = [], sDelay = [];
  r.pipe_zones.forEach((z, i) => {
    rateData[z.id] = rates.map(rt => pipeRows.find(x => x.zone === z.id && x.rate === rt).rate_pct);
    delayData[z.id] = rates.map(rt => pipeRows.find(x => x.zone === z.id && x.rate === rt).mean_delay_s || 0);
    sRate.push({ key: z.id, label: z.label, color: COLORS[i] });
    sDelay.push({ key: z.id, label: z.label, color: COLORS[i] });
  });
  rateChart.opts.series = sRate; delayChart.opts.series = sDelay;
  rateChart.draw(rates, rateData); delayChart.draw(rates, delayData);

  // heat-map matrix (pipe sections, then flats with their own rate columns)
  const section = (zones, title) => {
    const rt = [...new Set(r.rows.filter(x => zones.some(z => z.id === x.zone)).map(x => x.rate))];
    let h = `<thead><tr><th>${title}</th>${rt.map(v => `<th>${v} L/min</th>`).join("")}</tr></thead><tbody>`;
    zones.forEach(z => {
      h += `<tr><td class="rowh">${z.label}</td>` + rt.map(v => {
        const c = r.rows.find(x => x.zone === z.id && x.rate === v);
        return `<td class="cell" style="background:${heatColor(c.rate_pct)}" title="${c.detected}/${c.trials} detected, mean delay ${c.mean_delay_s ?? "-"} s">${c.rate_pct}</td>`;
      }).join("") + "</tr>";
    });
    return h + "</tbody>";
  };
  $("#heat").innerHTML = section(r.pipe_zones, "Pipe section") +
    `<tbody><tr><td colspan="8" style="height:10px"></td></tr></tbody>` + section(r.flat_zones, "Flat (night test)");
}

async function run() {
  const btn = $("#btnRun"), st = $("#evalStatus");
  btn.disabled = true; st.textContent = "Running experiments... this takes a few seconds";
  try {
    const r = await api("/api/evaluation/run", { method: "POST", body: { trials: parseInt($("#trials").value, 10) || 10 } });
    render(r); st.textContent = "Done.";
  } catch (e) { st.textContent = ""; toast(e.message, "err"); }
  btn.disabled = !IS_ADMIN;
}

function downloadCsv() {
  if (!lastResult) return;
  const lines = ["zone,label,leak_rate_L_min,trials,detected,detection_pct,mean_delay_s,max_delay_s"];
  lastResult.rows.forEach(x => lines.push([x.zone, x.label, x.rate, x.trials, x.detected, x.rate_pct, x.mean_delay_s ?? "", x.max_delay_s ?? ""].join(",")));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
  a.download = "aquaguard_evaluation.csv"; a.click();
}

$("#btnRun").addEventListener("click", run);
$("#btnCsv").addEventListener("click", downloadCsv);
startPolling(() => {}, 1500);
api("/api/evaluation/last").then(r => { if (r) render(r); }).catch(() => {});
