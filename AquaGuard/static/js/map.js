/* map.js - SVG drawing of the pipe network with live sensor status */
class NetworkMap {
  /* opts: { showTruth: bool, onSelect: fn(nodeId) } */
  constructor(el, opts) {
    this.el = el;
    this.opts = Object.assign({ showTruth: false, onSelect: null }, opts || {});
    this.selected = null;
    this.built = false;
  }

  layout(nodes) {
    const kids = {};
    nodes.forEach(n => { if (n.parent) (kids[n.parent] = kids[n.parent] || []).push(n.id); });
    const pos = {};
    const flats = nodes.filter(n => n.type === "flat");
    flats.forEach((n, i) => { pos[n.id] = { x: 640, y: 40 + i * 54, w: 136, h: 42 }; });
    nodes.filter(n => n.type === "block").forEach(n => {
      const ys = kids[n.id].map(c => pos[c].y);
      pos[n.id] = { x: 340, y: (Math.min(...ys) + Math.max(...ys)) / 2, w: 124, h: 50 };
    });
    const bys = nodes.filter(n => n.type === "block").map(n => pos[n.id].y);
    const root = nodes.find(n => n.type === "inlet");
    pos[root.id] = { x: 60, y: (Math.min(...bys) + Math.max(...bys)) / 2, w: 124, h: 50 };
    this.height = 40 + (flats.length - 1) * 54 + 42 + 20;
    return pos;
  }

  build(nodes) {
    const NS = "http://www.w3.org/2000/svg";
    this.pos = this.layout(nodes);
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 800 ${this.height}`);
    const mk = (tag, attrs, parent) => {
      const e = document.createElementNS(NS, tag);
      Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
      (parent || svg).appendChild(e);
      return e;
    };
    this.refs = {};
    // edges first (below boxes)
    nodes.filter(n => n.parent).forEach(n => {
      const p = this.pos[n.parent], c = this.pos[n.id];
      const x1 = p.x + p.w, y1 = p.y, x2 = c.x, y2 = c.y, mx = (x1 + x2) / 2;
      const path = mk("path", { d: `M${x1},${y1} H${mx} V${y2} H${x2}`, class: "edge" });
      this.refs[n.id] = { edge: path };
    });
    // sensor boxes
    nodes.forEach(n => {
      const p = this.pos[n.id];
      const g = mk("g", { class: "nclick", transform: `translate(${p.x},${p.y - p.h / 2})` });
      const r = mk("rect", { width: p.w, height: p.h, rx: 9, class: "nbox normal" }, g);
      const t = mk("text", { x: 10, y: 18, class: "ntitle" }, g);
      const f = mk("text", { x: 10, y: p.h - 9, class: "nflow" }, g);
      const ti = mk("title", {}, g);
      g.addEventListener("click", () => { if (this.opts.onSelect) this.opts.onSelect(n.id); });
      this.refs[n.id] = Object.assign(this.refs[n.id] || {}, { g, r, t, f, ti });
      // valve symbol on incoming edge (or just left of the inlet box)
      if (n.parent || n.type === "inlet") {
        const vx = n.type === "inlet" ? p.x - 22 : p.x - 16;
        const v = mk("rect", { x: vx - 6, y: p.y - 6, width: 12, height: 12, rx: 3, class: "valve-ico open" });
        mk("title", {}, v).textContent = "Valve V" + n.id.slice(1);
        this.refs[n.id].valve = v;
      }
      // leak marker (ground truth)
      if (this.opts.showTruth) {
        const d = mk("text", { x: p.x + p.w - 8, y: p.y - p.h / 2 - 3, class: "truth", "text-anchor": "end" });
        d.textContent = "\u{1F4A7}"; d.style.display = "none";
        this.refs[n.id].drop = d;
      }
    });
    this.el.innerHTML = "";
    this.el.appendChild(svg);
    this.built = true;
  }

  select(id) {
    this.selected = id;
    Object.entries(this.refs).forEach(([nid, r]) => r.g.classList.toggle("nsel", nid === id));
  }

  update(state) {
    const nodes = state.nodes;
    if (!this.built) this.build(nodes);
    const byId = {}; nodes.forEach(n => (byId[n.id] = n));
    nodes.forEach(n => {
      const r = this.refs[n.id];
      const cls = n.blocked && !n.valve_closed ? "blocked" : n.state.toLowerCase();
      r.r.setAttribute("class", "nbox " + cls);
      r.t.textContent = n.type === "inlet" ? "S0 Main Inlet" : `${n.id} ${n.name}`;
      r.f.textContent = n.blocked ? "no flow" : `${n.flow.toFixed(1)} L/min`;
      r.ti.textContent = `${n.section}\nFlow: ${n.flow.toFixed(2)} L/min\nMismatch: ${n.loss.toFixed(2)} L/min` +
        (n.type !== "flat" ? ` (limit ${n.limit.toFixed(2)})` : "") + `\nState: ${n.state}`;
      if (r.valve) r.valve.setAttribute("class", "valve-ico " + (n.valve_closed ? "closed" : "open"));
      if (r.drop) r.drop.style.display = state.leaks[n.id] ? "" : "none";
      if (r.edge) {
        const par = byId[n.parent];
        let ec = "edge";
        if (n.blocked) ec += " cut";
        else {
          if (n.flow > 0.05) ec += " flowing";
          if (par.state === "LEAK") ec += " leaky";
          else if (par.state === "VERIFY") ec += " verifying";
        }
        r.edge.setAttribute("class", ec);
        r.edge.setAttribute("stroke-width", n.blocked ? 2 : Math.min(9, 2 + n.flow / 3.5));
      }
    });
  }
}
