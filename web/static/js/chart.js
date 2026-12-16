/* Courbe à une série (revenu cumulé dans le temps) : SVG, trait de 2px en accent, grille discrète,
   réticule et infobulle au survol. Une seule série : pas de légende, le titre du panneau la nomme. */
import { h, clear, TZ } from "./dom.js";

const NS = "http://www.w3.org/2000/svg";
const s = (tag, attrs) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, String(v));
  return el;
};

export function lineChart(box, points, unit) {
  clear(box);
  if (points.length < 2) {
    box.appendChild(h("p", { class: "empty", text: "Pas encore assez de ventes pour tracer une courbe." }));
    return;
  }
  const W = Math.max(240, Math.round(box.clientWidth || 400)), H = 160, L = 36, R = 8, T = 8, B = 22;
  const t0 = points[0].t, t1 = points[points.length - 1].t || t0 + 1;
  const ymax = Math.max(1, ...points.map(p => p.y));
  const x = t => L + (W - L - R) * (t - t0) / Math.max(1, t1 - t0);
  const y = v => T + (H - T - B) * (1 - v / ymax);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Revenu cumulé : ${points[points.length - 1].y} ${unit}, du ${fmt(t0)} au ${fmt(t1)}` });
  const grid = s("g", { class: "grid" }), axis = s("g", { class: "axis" });
  for (const f of [0, 0.5, 1]) {
    const v = Math.round(ymax * f);
    grid.appendChild(s("line", { x1: L, x2: W - R, y1: y(v), y2: y(v) }));
    const t = s("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" });
    t.textContent = String(v);
    axis.appendChild(t);
  }
  for (const [tt, anchor] of [[t0, "start"], [t1, "end"]]) {
    const t = s("text", { x: x(tt), y: H - 4, "text-anchor": anchor });
    t.textContent = fmt(tt);
    axis.appendChild(t);
  }
  // Escalier : le revenu monte d'un coup à chaque vente.
  let d = `M${x(points[0].t)},${y(points[0].y)}`;
  for (let i = 1; i < points.length; i++) d += `H${x(points[i].t)}V${y(points[i].y)}`;
  svg.append(grid, axis, s("path", { class: "line", d, "vector-effect": "non-scaling-stroke" }));
  const cross = s("line", { class: "cross", y1: T, y2: H - B, "vector-effect": "non-scaling-stroke", visibility: "hidden" });
  const dot = s("circle", { class: "dot", r: 4, visibility: "hidden" });
  svg.append(cross, dot);
  const tip = h("div", { class: "tip", hidden: true });
  box.append(svg, tip);
  svg.addEventListener("pointermove", e => {
    const r = svg.getBoundingClientRect();
    const tx = t0 + (t1 - t0) * ((e.clientX - r.left) - L) / (W - L - R);
    let p = points[0];
    for (const q of points) if (q.t <= tx) p = q;
    cross.setAttribute("x1", x(p.t)); cross.setAttribute("x2", x(p.t)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(p.t)); dot.setAttribute("cy", y(p.y)); dot.setAttribute("visibility", "visible");
    tip.textContent = `${fmt(p.t)} · ${p.y} ${unit}`;
    tip.hidden = false;
    const px = x(p.t);
    tip.style.left = Math.min(Math.max(0, px - 60), r.width - 140) + "px";
  });
  svg.addEventListener("pointerleave", () => {
    tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
  });
}

function fmt(t) {
  return new Date(t).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: TZ });
}
