/* deepvale-web : page de suivi. Un flux SSE (/api/stream) pousse l'état, les événements, le journal,
   les drapeaux et les signaux de changement (capture, documents, runs du superviseur). */
import { h, clear, hhmmss, ago, dur, num, markdown } from "./dom.js";
import { lineChart } from "./chart.js";
import { ic } from "./icons.js";

export const state = {
  status: null, phase: null, events: [], log: [], flags: null, brain: null, thread: [],
  detections: null, frameV: null, frameAt: null, csrf: null, selectedRun: null,
};
const $ = id => document.getElementById(id);
const hooks = { status: [], flags: [], thread: [], brain: [], docs: [], events: [], chatagent: [], missions: [], online: [] };
export const on = (k, f) => hooks[k].push(f);
const fire = (k, ...a) => hooks[k].forEach(f => f(...a));

/* ------------------------------------------------------------------ onglets */
const tabs = [...document.querySelectorAll('[role="tab"]')];
function selectTab(name) {
  for (const t of tabs) t.setAttribute("aria-selected", String(t.dataset.tab === name));
  for (const p of document.querySelectorAll('[role="tabpanel"]')) p.hidden = p.dataset.panel !== name;
  try { localStorage.setItem("dv-tab", name); } catch (e) { /* stockage indisponible */ }
  if (name === "suivi") loadDoc("suivi");
  if (name === "claude") loadDoc("claude");
  if (name === "brain") renderBrain();
}
for (const t of tabs) t.addEventListener("click", () => selectTab(t.dataset.tab));
export function showTab(name) { document.querySelector(`[data-tab="${name}"]`).hidden = false; }
export function currentTab() { return tabs.find(t => t.getAttribute("aria-selected") === "true")?.dataset.tab; }

/* ------------------------------------------------------------------ écran et détections */
const img = $("frame"), canvas = $("overlay"), ctx = canvas.getContext("2d");
function loadFrame(v) {
  const next = new Image();
  next.onload = () => {
    img.src = next.src; $("noframe").hidden = true; state.frameAt = Date.now(); drawDetections();
  };
  next.src = "/api/frame?v=" + encodeURIComponent(v);
}

function cssVar(name) { return getComputedStyle(document.body).getPropertyValue(name).trim(); }

function drawDetections() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const d = state.detections;
  const info = $("detinfo");
  if (!d || !Array.isArray(d.boxes)) {
    info.textContent = "Détections : pas encore publiées par le bot";
    return;
  }
  const age = d.ts ? (Date.now() - new Date(d.ts)) / 1000 : null;
  info.textContent = `Détections : ${d.boxes.length}, ${ago(age)}`;
  if (!$("showdet").checked || (age != null && age > 10)) return;
  const sx = canvas.width / (d.w || 1280), sy = canvas.height / (d.h || 720);
  const accent = cssVar("--accent"), sun = cssVar("--sun"), ink = cssVar("--on-sun");
  ctx.lineWidth = 2;
  ctx.font = "13px 'Fragment Mono', monospace";
  for (const b of d.boxes.slice(0, 100)) {
    const x = +b.x * sx, y = +b.y * sy, w = +b.w * sx, hh = +b.h * sy;
    if (![x, y, w, hh].every(Number.isFinite)) continue;
    ctx.strokeStyle = accent;
    ctx.strokeRect(x, y, w, hh);
    const label = `${String(b.label ?? "").slice(0, 32)}${b.score != null ? " " + Number(b.score).toFixed(2) : ""}`;
    const tw = ctx.measureText(label).width + 8;
    ctx.fillStyle = sun;
    ctx.fillRect(x, Math.max(0, y - 18), tw, 18);
    ctx.fillStyle = ink;
    ctx.fillText(label, x + 4, Math.max(13, y - 5));   // canvas : aucun HTML interprété
  }
  for (const p of (d.points || []).slice(0, 50)) {
    const x = +p.x * sx, y = +p.y * sy;
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    ctx.fillStyle = sun;
    ctx.beginPath(); ctx.arc(x, y, 6, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = accent;
    ctx.fillText(String(p.label ?? "").slice(0, 32), x + 10, y + 4);
  }
}
$("showdet").addEventListener("change", drawDetections);

/* ------------------------------------------------------------------ état du bot */
const STATES = {
  IDLE: "Au repos", GO_FIELD: "Vers le champ", MINE: "Minage", GO_SELL: "Vers la vente", SELL: "Vente",
  PAUSED: "En pause", STUCK: "Bloqué", LOGIN_REQUIRED: "Connexion requise", UNKNOWN_SCREEN: "Écran inconnu",
};
const PLACES = { champ_amethyste: "Champ d'améthyste", plateforme: "Plateforme de vente", plateforme_vente: "Plateforme de vente" };

function statusAge() {
  const st = state.status;
  return st && st.ts ? (Date.now() - new Date(st.ts)) / 1000 : null;
}

function renderStatus() {
  const st = state.status || {};
  const age = statusAge();
  const tag = $("botstate");
  const stale = age == null || age > 30;
  let cls = "da-tag", text;
  if (stale) { text = age == null ? "Bot sans état" : `Bot muet ${ago(age)}`; cls += " da-tag--signal"; }
  else if (st.paused) { text = `${STATES[st.state] || st.state}${st.problem ? " : " + st.problem : ""}`; cls += " da-tag--signal"; }
  else { text = STATES[st.state] || st.state || "inconnu"; cls += " da-tag--success"; }
  tag.className = cls; tag.textContent = text.slice(0, 80); tag.title = text;

  const avg = st.cycle_avg_last10;
  const rows = [
    ["Phase", state.phase || "inconnue"],
    ["État", `${STATES[st.state] || st.state || "inconnu"}${st.paused ? " (pause)" : ""}`],
    ["Problème", st.problem || "aucun"],
    ["Argent", st.money != null ? num(st.money) : "non lu par le bot"],
    ["Position", PLACES[st.location_guess] || st.location_guess || "inconnue"],
    ["Cycles", st.cycle_count != null ? `${num(st.cycle_count)} depuis le démarrage` : "inconnu"],
    ["Cycle moyen", avg ? `${dur(avg.cycle_s)}, ${avg.units} unités` : "pas encore mesuré"],
    ["Rythme", avg && avg.units_per_h ? `${num(avg.units_per_h)} unités/h (10 derniers cycles)` : "pas encore mesuré"],
    ["Vendu", st.units_sold != null ? `${num(st.units_sold)} unités depuis le démarrage` : "inconnu"],
    ["Rendu", st.fps != null ? `${st.fps} images/s, charge ${st.cpu_pct ?? "?"} %` : "inconnu"],
    ["Version", st.bot_version || "inconnue"],
    ["Mis à jour", st.ts ? `${hhmmss(st.ts)} (${ago(age)})` : "jamais"],
  ];
  const dl = clear($("facts"));
  for (const [k, v] of rows) dl.append(h("dt", { text: k }), h("dd", { text: String(v), title: String(v) }));
  const pct = st.bag_pct;
  $("bagbar").style.width = (pct == null ? 0 : Math.max(0, Math.min(100, pct))) + "%";
  $("bagtxt").textContent = pct == null ? "inconnu" : `${pct} %`;
}

/* ------------------------------------------------------------------ revenus (à partir des événements) */
function renderMoney() {
  // Préférence : événements MONEY {money} (argent lu à l'écran). Sinon cumul des ventes (SOLD : coins, sinon units).
  const money = state.events.filter(e => e.type === "MONEY" && e.data && Number.isFinite(+e.data.money));
  let pts, unit, note;
  if (money.length) {
    pts = money.map(e => ({ t: new Date(e.ts).getTime(), y: +e.data.money }));
    unit = "pièces"; note = "Argent lu à l'écran par le bot (événements MONEY).";
  } else {
    let acc = 0;
    const sold = state.events.filter(e => e.type === "SOLD" && e.data);
    const coins = sold.some(e => e.data.coins != null);
    pts = sold.map(e => ({ t: new Date(e.ts).getTime(), y: (acc += +(coins ? e.data.coins : e.data.units) || 0) }));
    if (pts.length) pts.unshift({ t: pts[0].t - 1, y: 0 });
    unit = coins ? "pièces gagnées" : "unités vendues";
    note = "Cumul des ventes lues dans events.log. L'argent réel s'affichera quand le bot publiera MONEY.";
  }
  pts = pts.filter(p => Number.isFinite(p.t));
  const last = pts.length ? pts[pts.length - 1].y : 0;
  $("moneyhero").textContent = num(last);
  $("moneyunit").textContent = unit;
  const hourAgo = Date.now() - 3600e3;
  const sold1h = state.events.filter(e => e.type === "SOLD" && new Date(e.ts) > hourAgo)
    .reduce((a, e) => a + (+(e.data.coins ?? e.data.units) || 0), 0);
  $("moneynote").textContent = `${note} Dernière heure : ${num(sold1h)}.`;
  lineChart($("chart"), pts, unit.split(" ")[0]);
}

/* ------------------------------------------------------------------ événements et chat */
const WARN = new Set(["STUCK", "UNKNOWN_SCREEN", "LOGIN_REQUIRED", "CMD_INVALID", "GAME_UPDATED", "ERROR", "CRASH"]);
const GOOD = new Set(["SOLD", "CYCLE_DONE", "QUEST_DONE", "STARTED"]);

function evText(e) {
  const d = e.data || {};
  if (e.type === "CHAT") return `${d.from ?? d.name ?? "?"} : ${d.text ?? d.message ?? ""}`;
  const keys = Object.keys(d);
  return keys.length ? keys.map(k => `${k}=${typeof d[k] === "object" ? JSON.stringify(d[k]) : d[k]}`).join("  ") : "";
}

function evRow(e) {
  const cls = e.type === "CHAT" ? "chat" : WARN.has(e.type) ? "warn" : GOOD.has(e.type) ? "good" : "";
  return h("li", { class: cls }, h("span", { class: "t", text: hhmmss(e.ts) }),
    h("span", { class: "k", text: String(e.type ?? "?"), title: String(e.type ?? "") }),
    h("span", { class: "v", text: evText(e) }));
}

function renderEvents() {
  const f = $("evfilter").value.trim().toUpperCase();
  const list = clear($("evlist"));
  const items = state.events.filter(e => !f || String(e.type).toUpperCase().includes(f) || evText(e).toUpperCase().includes(f));
  for (const e of items.slice(-400).reverse()) list.appendChild(evRow(e));
  if (!items.length) list.appendChild(h("li", { class: "empty", text: "Aucun événement." }));
  const chat = clear($("chatlist"));
  const msgs = state.events.filter(e => e.type === "CHAT");
  for (const e of msgs.slice(-300).reverse()) {
    const d = e.data || {};
    const li = h("li", { class: "chat" }, h("span", { class: "t", text: hhmmss(e.ts) }),
      h("span", { class: "k", text: String(d.from ?? d.name ?? "?"), title: String(d.from ?? d.name ?? "") }),
      h("span", { class: "v", text: String(d.text ?? d.message ?? "") }));
    const extra = state.chatAsk ? state.chatAsk(e) : null;     // « Répondre » (module de l'agent de chat)
    if (extra) li.appendChild(extra);
    chat.appendChild(li);
  }
  if (!msgs.length) chat.appendChild(h("li", { class: "empty", text: "Aucun message lu dans le chat pour l'instant." }));
}
$("evfilter").addEventListener("input", renderEvents);
state.renderChat = renderEvents;

/* Joueurs en ligne (bridge/players_online.json) : pseudos du jeu, donnée non fiable, textContent uniquement. */
function renderOnline() {
  const box = clear($("online"));
  const o = state.online;
  if (!o || !o.available) { box.appendChild(h("p", { class: "online__meta da-mono-sm", text: "Joueurs en ligne : en attente des données du jeu." })); return; }
  const when = o.ts ? `, à ${hhmmss(o.ts)}` : "";
  box.appendChild(h("p", { class: "online__meta da-mono-sm" + (o.stale ? " online__meta--stale" : ""),
    text: `En ligne${o.server ? ` sur ${o.server}` : ""} : ${o.count}${when}${o.stale ? " (liste périmée, le bot est sans doute arrêté)" : ""}` }));
  const bots = new Set(((state.chatagent && state.chatagent.agent && state.chatagent.agent.other_bot_names) || []).map(x => x.toUpperCase()));
  box.appendChild(h("ul", { class: "online__list" }, ...o.players.map(p => h("li", { class: "da-tag" + (p.me ? " da-tag--accent" : "") },
    p.name + (p.me ? " (nous)" : bots.has(p.name.toUpperCase()) ? " (bot)" : "")))));
}
renderOnline();

function renderLog() {
  const box = $("logbox");
  const atBottom = box.parentElement.scrollTop + box.parentElement.clientHeight >= box.parentElement.scrollHeight - 30;
  box.textContent = state.log.slice(-600).join("\n") || "Journal vide.";
  if (atBottom) box.parentElement.scrollTop = box.parentElement.scrollHeight;
}

/* ------------------------------------------------------------------ documents */
async function loadDoc(name) {
  const box = $(name === "suivi" ? "suivibox" : "claudebox");
  try {
    const r = await fetch("/api/doc/" + name);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    markdown(box, j.text);
    box.prepend(h("p", { class: "meta", text: `${j.name}, modifié à ${hhmmss(j.mtime / 1e6)}` }));
  } catch (e) {
    clear(box).appendChild(h("p", { class: "empty", text: `Lecture impossible : ${e.message}` }));
  }
}

/* ------------------------------------------------------------------ superviseur */
function renderBrainFacts() {
  const b = state.brain || {};
  const st = b.state || {};
  const f = state.flags || {};
  const rows = [
    ["Mode", f.brain_off ? "coupé (BRAIN_OFF)" : st.enabled === false ? "coupé" : b.state ? "automatique" : "pas encore construit"],
    ["Réveils", st.wakeups_today != null ? `${num(st.wakeups_today)} aujourd'hui` : `${num(b.runs_today ?? 0)} runs aujourd'hui`],
    ["Quota", st.quota ? `${num(st.quota.used)} / ${num(st.quota.limit)} ${st.quota.unit || ""} (${st.quota.window || "fenêtre inconnue"})`.trim() : "non publié par le watcher"],
    ["Dernier réveil", st.last_wake ? `${hhmmss(st.last_wake)}${st.last_reason ? ", " + st.last_reason : ""}` : "aucun"],
  ];
  const dl = clear($("brainfacts"));
  for (const [k, v] of rows) dl.append(h("dt", { text: k }), h("dd", { text: String(v) }));
}

async function renderBrain() {
  const box = clear($("brainbox"));
  const runs = (state.brain && state.brain.runs) || [];
  if (!runs.length) {
    box.append(h("p", { class: "hint", text: "Le superviseur automatique n'a encore aucun run (phase 6). En attendant : le suivi de la session jeu et le journal du bot." }));
    const md = h("div", { class: "md" });
    box.append(md, h("h2", { class: "da-title", text: "Journal du bot" }), h("pre", { class: "logbox da-mono-sm", text: state.log.slice(-80).join("\n") }));
    try {
      const j = await (await fetch("/api/doc/suivi")).json();
      markdown(md, j.text || "");
    } catch (e) { md.textContent = "SUIVI.md illisible."; }
    return;
  }
  if (!state.selectedRun || !runs.some(r => r.name === state.selectedRun)) state.selectedRun = runs[0].name;
  const list = h("ol");
  for (const r of runs) {
    list.appendChild(h("li", null, h("button", { type: "button", "aria-selected": String(r.name === state.selectedRun),
      title: r.name, onclick: () => { state.selectedRun = r.name; renderBrain(); } },
    `${hhmmss(r.mtime * 1000)}  ${(r.size / 1024).toFixed(0)} Ko`)));
  }
  const detail = h("div", { class: "run-items" }, h("p", { class: "empty", text: "Chargement" }));
  box.append(h("div", { class: "runs" }, list, detail));
  try {
    const r = await fetch("/api/brain/runs/" + encodeURIComponent(state.selectedRun));
    const j = await r.json();
    clear(detail);
    const WHO = { init: "Démarrage", text: "Pensée", tool: "Outil", command: "Commande au bot", result: "Résultat", final: "Bilan" };
    for (const it of j.items) {
      let body = "";
      if (it.kind === "init") body = it.model;
      else if (it.kind === "tool" || it.kind === "command") body = `${it.name} ${it.input}`;
      else if (it.kind === "final") body = `${it.subtype}, ${it.turns ?? "?"} tours, ${dur((it.duration_ms || 0) / 1000)}${it.cost_usd != null ? `, ${it.cost_usd.toFixed(3)} $` : ""}\n${it.text || ""}`;
      else body = it.text;
      detail.appendChild(h("div", { class: `run-item ${it.kind}${it.error ? " error" : ""}` },
        h("div", { class: "who", text: WHO[it.kind] || it.kind }), h("p", { class: "body", text: body })));
    }
    if (!j.items.length) detail.appendChild(h("p", { class: "empty", text: "Run vide." }));
  } catch (e) {
    clear(detail).appendChild(h("p", { class: "empty", text: "Lecture du run impossible." }));
  }
}

/* ------------------------------------------------------------------ flux SSE */
function setLive(ok) {
  const t = $("live");
  t.className = "da-tag " + (ok ? "da-tag--accent" : "da-tag--signal");
  t.textContent = ok ? "En direct" : "Hors ligne";
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onopen = () => setLive(true);
  es.onerror = () => setLive(false);
  const J = f => ev => f(JSON.parse(ev.data));
  es.addEventListener("status", J(d => { state.status = d.status; state.phase = d.phase; renderStatus(); fire("status"); }));
  es.addEventListener("frame", J(d => { state.frameV = d.v; loadFrame(d.v); }));
  es.addEventListener("detections", J(d => { state.detections = d; drawDetections(); }));
  es.addEventListener("flags", J(d => { state.flags = d; renderBrainFacts(); fire("flags"); }));
  es.addEventListener("thread", J(d => { state.thread = d; fire("thread"); }));
  es.addEventListener("chatagent", J(d => { state.chatagent = d; fire("chatagent"); renderOnline(); }));
  es.addEventListener("missions", J(d => { state.missions = d; fire("missions"); }));
  es.addEventListener("online", J(d => { state.online = d; renderOnline(); fire("online"); }));
  es.addEventListener("brain", J(d => {
    state.brain = d; renderBrainFacts(); fire("brain");
    if (currentTab() === "brain") renderBrain();
  }));
  es.addEventListener("docs", J(d => {
    fire("docs", d);
    const t = currentTab();
    if (t === "suivi" || t === "claude") loadDoc(t);
  }));
  es.addEventListener("events", J(d => {
    state.events = d.reset ? d.items : state.events.concat(d.items).slice(-5000);
    renderEvents(); renderMoney(); fire("events", d.items);
  }));
  es.addEventListener("log", J(d => {
    state.log = d.reset ? d.lines : state.log.concat(d.lines).slice(-2000);
    if (currentTab() === "log") renderLog();
  }));
}

/* Âge de la capture et du statut, recalculé chaque seconde. */
setInterval(() => {
  $("frameage").textContent = state.frameAt ? `Capture : ${ago((Date.now() - state.frameAt) / 1000)}` : "Capture : en attente";
  if (state.status) renderStatus();
}, 1000);
setTimeout(() => { if (!state.frameV) $("noframe").hidden = false; }, 3000);

/* Bouton de l'onglet Journal : rendu à l'ouverture. */
document.querySelector('[data-tab="log"]').addEventListener("click", renderLog);

let first = "events";
try { first = localStorage.getItem("dv-tab") || first; } catch (e) { /* rien */ }
selectTab(document.querySelector(`[data-tab="${first}"]:not([hidden])`) ? first : "events");
renderStatus();
renderBrainFacts();
connect();
window.addEventListener("resize", () => renderMoney());

/* noVNC : seulement derrière le proxy (même nom, chemin /vnc/), pas sur le port direct. */
if (location.protocol === "https:") {
  const a = $("vnclink");
  a.prepend(ic("external"));
  a.hidden = false;
}

import("./missions.js").then(m => m.init({ state, on, $ })).catch(() => { /* onglet Missions absent */ });

/* Étapes suivantes (commandes, messages) : modules facultatifs. */
import("./controls.js").then(m => m.init({ state, on, showTab, $ })).catch(() => { /* lecture seule */ });
