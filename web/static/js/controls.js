/* Commandes : pause, reprise, rechargement, STOP global, coupure du brain.
   Chaque écriture porte le jeton CSRF (GET /api/session) dans l'en-tête X-CSRF-Token. */
import { h, btn, clear } from "./dom.js";
import { ic } from "./icons.js";

let csrf = null;
let ctx = null;

async function token() {
  if (!csrf) csrf = (await (await fetch("/api/session")).json()).csrf;
  return csrf;
}

export async function api(path, body, method = "POST") {
  const r = await fetch(path, {
    method, headers: { "Content-Type": "application/json", "X-CSRF-Token": await token() },
    body: JSON.stringify(body),
  });
  let j = {};
  try { j = await r.json(); } catch (e) { /* corps vide */ }
  if (!r.ok) {
    if (r.status === 403) csrf = null;
    const msg = typeof j.error === "string" ? j.error : typeof j.detail === "string" ? j.detail
      : Array.isArray(j.detail) ? "Requête invalide." : `Erreur ${r.status}.`;
    throw new Error(msg);
  }
  return j;
}

let toastTimer = null;
export function toast(text, opts = {}) {
  const t = document.getElementById("toast");
  clear(t);
  t.className = "da-toast" + (opts.error ? " err" : "");
  t.appendChild(h("span", { text }));
  if (opts.undo) t.appendChild(h("button", { type: "button", text: "Annuler", onclick: () => { t.hidden = true; opts.undo(); } }));
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, opts.undo ? 8000 : 4000);
}

async function run(b, fn) {
  b.disabled = true;
  try { await fn(); } catch (e) { toast(e.message, { error: true }); } finally { b.disabled = false; }
}

export const sendCmd = (op, arg) => api("/api/cmd", arg === undefined ? { op } : { op, arg });

function setStop(on) {
  return api("/api/stop", { on }).then(j => {
    if (on) toast("STOP posé, bot en pause.", { undo: () => setStop(false) });
    else toast(j.stop_host ? "STOP de l'interface retiré. Un STOP posé sur l'hôte reste actif." : "STOP retiré. Le bot reste en pause jusqu'à Reprendre.");
  });
}

function setBrainOff(off) {
  return api("/api/brain", { on: off }).then(() =>
    toast(off ? "Superviseur automatique coupé." : "Superviseur automatique réactivé.", { undo: () => setBrainOff(!off) }));
}

/* ------------------------------------------------------------------ rendu */
const bPause = btn("Mettre en pause", "pause", { title: "Commande pause" });
const bResume = btn("Reprendre", "play", { title: "Commande resume : le bot repart de l'état IDLE" });
const bReload = btn("Recharger le bot", "refresh",
  { title: "Commande reload : le processus du bot s'arrête pour être relancé avec le code à jour" });
const bStop = btn("STOP", "stop", { cls: "da-btn--danger", title: "Arrêt global : pose control/STOP et met le bot en pause" });
const bBrain = btn("Couper le superviseur", "lock");

bPause.addEventListener("click", () => run(bPause, () => sendCmd("pause").then(() => toast("Pause envoyée."))));
bResume.addEventListener("click", () => run(bResume, () => sendCmd("resume").then(() => toast("Reprise envoyée."))));
bReload.addEventListener("click", () => run(bReload, () => sendCmd("reload").then(() =>
  toast("Rechargement envoyé. Sans superviseur de processus, le bot s'arrête et doit être relancé."))));
bStop.addEventListener("click", () => run(bStop, () => setStop(!ctx.state.flags?.stop)));
bBrain.addEventListener("click", () => run(bBrain, () => setBrainOff(!ctx.state.flags?.brain_off)));

function relabel(b, label, icon) {
  clear(b);
  b.appendChild(ic(icon));
  b.appendChild(document.createTextNode(label));
}

function renderFlags() {
  const f = ctx.state.flags || {};
  const w = f.writable || {};
  const st = ctx.state.status || {};
  const stopped = !!f.stop;
  relabel(bStop, stopped ? "Lever le STOP" : "STOP", stopped ? "play" : "stop");
  bStop.className = "da-btn da-btn--sm btn-ico " + (stopped ? "" : "da-btn--danger");
  bStop.disabled = !w.control || (stopped && !f.stop_ctl);
  bStop.title = !w.control ? "control/ non accessible en écriture"
    : stopped && !f.stop_ctl ? "STOP posé sur l'hôte (bridge/STOP) : à retirer à la main"
    : stopped ? "Retirer control/STOP (le bot reste en pause jusqu'à Reprendre)" : "Arrêt global : pose control/STOP et met le bot en pause";
  bPause.hidden = !!st.paused;
  bResume.hidden = !st.paused;
  for (const b of [bPause, bResume, bReload]) {
    b.disabled = !w.cmd;
    if (!w.cmd) b.title = "cmd.txt non accessible en écriture";
  }
  relabel(bBrain, f.brain_off ? "Réactiver le superviseur" : "Couper le superviseur", f.brain_off ? "unlock" : "lock");
  bBrain.disabled = !w.control;
}

export function init(c) {
  ctx = c;
  const controls = document.getElementById("controls");
  controls.append(h("div", { class: "group" }, bPause, bResume, bReload));
  document.getElementById("danger").append(bStop);
  document.getElementById("braincontrols").append(bBrain,
    h("p", { class: "hint", text: "Coupé : le watcher ne lance plus de run (fichier control/BRAIN_OFF)." }));
  c.on("flags", renderFlags);
  c.on("status", renderFlags);
  renderFlags();
  import("./talk.js").then(m => m.init({ ...c, api, toast, sendCmd })).catch(() => { /* étape suivante */ });
  import("./chatagent.js").then(m => m.init({ ...c, api, toast })).catch(() => { /* agent de chat absent */ });
}
