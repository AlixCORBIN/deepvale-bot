/* Agent de chat (deepvale-chat) : réponses proposées, à envoyer ou ignorer, et interrupteur du mode automatique.
   Le texte des propositions et des messages du jeu est une donnée non fiable : textContent uniquement. */
import { h, btn, clear, hhmmss, ago } from "./dom.js";

let c = null;
let box = null, facts = null, list = null, autoInput = null, autoNote = null;
const SEND_MAX_AGE_S = 300;

const STATUS = {
  pending: "À valider", sent: "Envoyée", auto_sent: "Envoyée (automatique)", ignored: "Ignorée",
  expired: "Périmée", blocked: "Bloquée par l'agent", failed: "Échec de l'envoi", empty: "Signalement sans réponse",
};

function ageS(ts) {
  const t = Date.parse(ts);
  return isNaN(t) ? null : (Date.now() - t) / 1000;
}

function statusOf(d) {
  if (d.status === "pending") {
    const a = ageS(d.ts);
    if (a === null || a > SEND_MAX_AGE_S) return "expired";
  }
  return d.status;
}

async function act(d, action, buttons) {
  for (const b of buttons) b.disabled = true;
  try {
    await c.api("/api/chat/draft", { id: d.id, action });
    c.toast(action === "send" ? "Déposée dans opchat/. Le jeu la filtre puis la tape (voir CHAT_SENT)." : "Proposition ignorée.");
  } catch (e) {
    c.toast(e.message, { error: true });
    for (const b of buttons) b.disabled = false;
  }
}

function draftEl(d, writable) {
  const st = statusOf(d);
  const tags = [h("span", { class: "da-tag" + (st === "pending" ? " da-tag--accent" : ""), text: STATUS[st] || st })];
  if (d.flag) tags.push(h("span", { class: "da-tag da-tag--signal", text: "À signaler" }));
  if (d.other_bot) tags.push(h("span", { class: "da-tag", text: "Autre bot" }));
  if (d.blocked) tags.push(h("span", { class: "da-mono-sm", text: `motif : ${d.blocked}` }));
  if (d.error) tags.push(h("span", { class: "da-mono-sm", text: d.error }));
  const rt = d.reply_to || {};
  const el = h("article", { class: "draft" + (d.flag ? " draft--signal" : "") + (st === "pending" ? "" : " draft--done") },
    h("p", { class: "draft__to da-mono-sm" },
      h("span", { text: `${hhmmss(rt.ts)}  ` }), h("strong", { text: rt.from || "?" }), h("span", { text: ` : ${rt.text || ""}` })),
    h("p", { class: "draft__text", text: d.text || "(aucune réponse proposée)" }),
    h("div", { class: "row-actions" }, ...tags, h("span", { class: "da-mono-sm draft__when", text: `proposée à ${hhmmss(d.ts)}` })));
  if (st === "pending" && !d.blocked && d.text) {
    const send = btn("Envoyer", "send", { cls: "da-btn--primary" });
    const skip = btn("Ignorer", null);
    send.disabled = skip.disabled = !writable;
    if (!writable) send.title = skip.title = "chat_ctl/ non accessible en écriture";
    send.addEventListener("click", () => act(d, "send", [send, skip]));
    skip.addEventListener("click", () => act(d, "ignore", [send, skip]));
    el.appendChild(h("div", { class: "row-actions" }, send, skip));
  } else if (st === "pending" && writable) {
    const skip = btn("Marquer comme vu", null);
    skip.addEventListener("click", () => act(d, "ignore", [skip]));
    el.appendChild(h("div", { class: "row-actions" }, skip));
  }
  return el;
}

function fact(k, v) {
  return [h("dt", { text: k }), h("dd", { text: v })];
}

function render() {
  const s = c.state.chatagent;
  if (!box) return;
  clear(facts);
  if (!s || !s.agent) {
    facts.append(...fact("Agent", "absent ou jamais démarré (pas d'état dans chat_out/)"));
  } else {
    const a = s.agent;
    const lim = a.limits || {};
    const stale = s.agent_age_s != null && s.agent_age_s > 120;
    facts.append(
      ...fact("Agent", a.disabled ? `arrêté : ${a.disabled}` : stale ? `muet (état ${ago(s.agent_age_s)})` : `en service, modèle ${a.model}`),
      ...fact("Propositions (1 h)", `${a.proposals_1h ?? 0} / ${lim.per_hour ?? "?"}, une toutes les ${lim.min_interval_s ?? "?"} s au plus`),
      ...fact("Appels au modèle (1 h)", `${a.calls_1h ?? 0} / ${lim.calls_per_hour ?? "?"}`),
      ...fact("Dernier appel", a.last_call ? `${hhmmss(a.last_call.ts)}, ${a.last_call.result}, ${a.last_call.ms ?? "?"} ms` : "aucun"));
    if (!a.pseudo_set) facts.append(...fact("Attention", "CHAT_PSEUDO absent : l'agent ne répond à personne"));
    if (a.last_error) facts.append(...fact("Dernière erreur", a.last_error));
  }
  const auto = !!(s && s.auto);
  autoInput.checked = auto;
  autoInput.disabled = !(s && s.writable);
  autoNote.textContent = auto
    ? `Activé${s.auto_since ? " depuis " + hhmmss(s.auto_since * 1000) : ""} : les propositions de moins de 60 s partent sans clic, sauf celles à signaler. Le filtre et les limites du jeu s'appliquent toujours.`
    : "Coupé : rien ne part sans ton clic sur Envoyer.";
  clear(list);
  const items = (s && s.drafts) || [];
  for (const d of items.slice().reverse()) list.appendChild(draftEl(d, s.writable));
  if (!items.length) list.appendChild(h("p", { class: "empty",
    text: "Aucune proposition. L'agent ne répond que si on cite son pseudo, si on lui répond, ou parfois à l'autre bot." }));
}

async function setAuto(on) {
  if (on && !window.confirm("Activer le mode automatique ? Les réponses de l'agent partiront dans le chat du jeu sans validation.")) {
    autoInput.checked = false;
    return;
  }
  autoInput.disabled = true;
  try {
    await c.api("/api/chat/auto", { on });
    c.toast(on ? "Mode automatique activé." : "Mode automatique coupé.");
  } catch (e) {
    c.toast(e.message, { error: true });
    autoInput.checked = !on;
  } finally { autoInput.disabled = false; }
}

export function init(ctx) {
  c = ctx;
  const panel = document.querySelector('[data-panel="chat"]');
  autoInput = h("input", { type: "checkbox", id: "chatauto" });
  autoInput.addEventListener("change", () => setAuto(autoInput.checked));
  autoNote = h("p", { class: "hint" });
  facts = h("dl", { class: "facts" });
  list = h("div", { class: "drafts" });
  box = h("section", { class: "chatagent", "aria-labelledby": "t-chatagent" },
    h("h3", { id: "t-chatagent", class: "chat-h", text: "Réponses proposées par l'agent de chat" }),
    facts,
    h("div", { class: "row-actions" }, h("label", { class: "toggle", for: "chatauto" }, autoInput, "Mode automatique")),
    autoNote, list);
  panel.querySelector(".hint").after(box);
  c.on("chatagent", render);
  setInterval(render, 15000);       // propositions qui deviennent périmées
  render();
}
