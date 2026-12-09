/* charts.js - tiny dependency-free line chart (works offline) */
class LineChart {
  constructor(canvas, opts) {
    this.canvas = canvas;
    this.opts = Object.assign({
      series: [], yMin: 0, yMax: null, yFormat: v => String(Math.round(v * 10) / 10),
      xFormat: v => String(v), maxXTicks: 6, points: false,
    }, opts || {});
    this.height = parseInt(canvas.getAttribute("height") || "220", 10);
    this.xs = []; this.data = {};
    window.addEventListener("resize", () => this.redraw());
  }

  draw(xs, data) { this.xs = xs; this.data = data; this.redraw(); }

  redraw() {
    const cv = this.canvas, o = this.opts;
    const dpr = window.devicePixelRatio || 1;
    const cs = getComputedStyle(cv.parentElement);
    const w = Math.floor(cv.parentElement.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)), h = this.height;
    if (w <= 0) return;
    cv.style.width = w + "px"; cv.style.height = h + "px";
    cv.width = w * dpr; cv.height = h * dpr;
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.font = "11px 'Segoe UI', Arial, sans-serif";

    const pad = { l: 44, r: 34, t: 26, b: 24 };
    const pw = w - pad.l - pad.r, ph = h - pad.t - pad.b;
    const n = this.xs.length;

    let ymax = o.yMax, ymin = o.yMin;
    if (ymax == null) {
      ymax = 0;
      o.series.forEach(s => (this.data[s.key] || []).forEach(v => { if (v > ymax) ymax = v; }));
      ymax = Math.max(1, ymax * 1.15);
    }
    // grid + y labels
    const ticks = 5;
    g.strokeStyle = "#e2e8f0"; g.fillStyle = "#64748b"; g.lineWidth = 1;
    g.textAlign = "right"; g.textBaseline = "middle";
    for (let i = 0; i <= ticks; i++) {
      const v = ymin + (ymax - ymin) * i / ticks;
      const y = pad.t + ph - ph * i / ticks;
      g.beginPath(); g.moveTo(pad.l, y); g.lineTo(pad.l + pw, y); g.stroke();
      g.fillText(o.yFormat(v), pad.l - 6, y);
    }
    if (n < 2) {
      g.fillStyle = "#94a3b8"; g.textAlign = "center";
      g.fillText("waiting for data...", pad.l + pw / 2, pad.t + ph / 2);
      return;
    }
    const X = i => pad.l + (n === 1 ? 0 : pw * i / (n - 1));
    const Y = v => pad.t + ph - ph * (Math.max(ymin, Math.min(ymax, v)) - ymin) / (ymax - ymin);

    // x labels
    g.fillStyle = "#64748b"; g.textAlign = "center"; g.textBaseline = "top";
    const step = Math.max(1, Math.ceil(n / o.maxXTicks));
    for (let i = 0; i < n; i += step) g.fillText(o.xFormat(this.xs[i]), X(i), h - pad.b + 6);

    // series
    o.series.forEach(s => {
      const d = this.data[s.key]; if (!d || !d.length) return;
      g.beginPath();
      d.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v)));
      if (s.fill) {
        g.lineTo(X(d.length - 1), pad.t + ph); g.lineTo(X(0), pad.t + ph); g.closePath();
        g.fillStyle = s.color + "22"; g.fill();
        g.beginPath(); d.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v)));
      }
      g.strokeStyle = s.color; g.lineWidth = s.width || 2;
      g.setLineDash(s.dashed ? [6, 4] : []);
      g.lineJoin = "round"; g.stroke(); g.setLineDash([]);
      if (o.points) d.forEach((v, i) => { g.beginPath(); g.arc(X(i), Y(v), 3, 0, 7); g.fillStyle = s.color; g.fill(); });
    });

    // legend
    let lx = pad.l; g.textAlign = "left"; g.textBaseline = "middle";
    o.series.forEach(s => {
      g.fillStyle = s.color; g.fillRect(lx, 8, 14, 3);
      g.fillStyle = "#334155"; g.fillText(s.label, lx + 19, 10);
      lx += 19 + g.measureText(s.label).width + 18;
    });
  }
}
