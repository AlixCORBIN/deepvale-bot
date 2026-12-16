/* Construction du DOM sans innerHTML : tout texte passe par textContent.
   Le texte venant du jeu (chat, pseudos, journaux) n'est jamais interprété comme HTML. */
import { ic } from "./icons.js";

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
  }
  return el;
}

export function btn(label, icon, opts = {}) {
  const b = h("button", { type: "button", class: "da-btn da-btn--sm btn-ico " + (opts.cls || ""), title: opts.title,
    onclick: opts.onclick });
  if (icon) b.appendChild(ic(icon));
  b.appendChild(document.createTextNode(label));
  return b;
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

const NBSP = " ";
export const TZ = "Europe/Paris";
export function hhmmss(ts) {
  if (!ts) return "--:--:--";
  const d = new Date(ts);
  if (isNaN(d)) return String(ts).slice(11, 19);
  return d.toLocaleTimeString("fr-FR", { hour12: false, timeZone: TZ });
}

export function ago(seconds) {
  if (seconds == null || isNaN(seconds)) return "inconnu";
  if (seconds < 60) return `il y a ${Math.round(seconds)}${NBSP}s`;
  if (seconds < 3600) return `il y a ${Math.round(seconds / 60)}${NBSP}min`;
  return `il y a ${Math.round(seconds / 3600)}${NBSP}h`;
}

export function dur(s) {
  if (s == null) return "inconnu";
  s = Math.round(s);
  if (s < 60) return `${s}${NBSP}s`;
  return `${Math.floor(s / 60)}${NBSP}min ${String(s % 60).padStart(2, "0")}${NBSP}s`;
}

export function num(n) {
  return n == null ? "inconnu" : Number(n).toLocaleString("fr-FR");
}

/* Markdown minimal (titres, listes, paragraphes, code, gras) rendu en nœuds DOM. */
function inline(text) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    out.push(tok.startsWith("**") ? h("strong", { text: tok.slice(2, -2) }) : h("code", { text: tok.slice(1, -1) }));
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function markdown(target, text) {
  clear(target);
  const lines = String(text || "").split("\n");
  let ul = null, pre = null;
  for (const line of lines) {
    if (line.startsWith("```")) {
      if (pre) { target.appendChild(pre); pre = null; } else { pre = h("pre"); ul = null; }
      continue;
    }
    if (pre) { pre.appendChild(document.createTextNode(line + "\n")); continue; }
    const hm = /^(#{1,3})\s+(.*)$/.exec(line);
    const li = /^\s*[-*]\s+(.*)$/.exec(line);
    if (hm) { ul = null; target.appendChild(h("h" + hm[1].length, null, ...inline(hm[2]))); }
    else if (li) {
      if (!ul) { ul = h("ul"); target.appendChild(ul); }
      ul.appendChild(h("li", null, ...inline(li[1])));
    } else if (line.trim()) { ul = null; target.appendChild(h("p", null, ...inline(line))); }
    else ul = null;
  }
  if (pre) target.appendChild(pre);
}
