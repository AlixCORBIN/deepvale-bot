/* Agent de chat (deepvale-chat) : réponses proposées, à envoyer ou ignorer, et interrupteur du mode automatique.
   Le texte des propositions et des messages du jeu est une donnée non fiable : textContent uniquement. */
import { h, btn, clear, hhmmss, ago } from "./dom.js";

let c = null;
let box = null, facts = null, list = null, autoInput = null, autoNote = null, mem = null, draws = null;
let dirInput = null, dirScope = null, dirSave = null, dirClear = null, dirNow = null;
const openPlayers = new Set();      // fiches de joueurs ouvertes, gardées entre deux rendus
const KIND = { ambient: "Spontané", greet: "Salut", announce: "Annonce", event: "Exploit", catchup: "Rattrapage", asked: "Sur demande", bot_open: "Relance" };
const ASK_MAX_AGE_S = 30 * 60;
const asks = new Map();             // formulaires « Répondre » ouverts, gardés entre deux rendus du fil
const TONE = { sympa: "sympa", troll: "troll", hostile: "hostile", neutre: "neutre" };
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
  if (d.kind && d.kind !== "reply") tags.push(h("span", { class: "da-tag", text: KIND[d.kind] || d.kind }));
  if (d.draw && d.draw.roll != null) tags.push(h("span", { class: "da-mono-sm",
    text: `tirage ${Math.round(d.draw.roll * 100)} % (gagné sous ${Math.round((d.draw.p ?? 0) * 100)} %)` }));
  if (d.cut) tags.push(h("span", { class: "da-tag", text: "Coupée à 80" }));
  if (d.other_bot) tags.push(h("span", { class: "da-tag", text: d.bot_kind === "claude" ? "Autre bot Claude" : "Autre bot" }));
  if (d.blocked) tags.push(h("span", { class: "da-mono-sm", text: `motif : ${d.blocked}` }));
  if (d.model) tags.push(h("span", { class: "da-mono-sm", text: `modèle : ${d.model}` }));
  if (d.hint) tags.push(h("span", { class: "da-mono-sm", text: `consigne : ${d.hint}` }));
  if (d.error) tags.push(h("span", { class: "da-mono-sm", text: d.error }));
  const rt = d.reply_to || {};
  const el = h("article", { class: "draft" + (d.flag ? " draft--signal" : "") + (st === "pending" ? "" : " draft--done") },
    h("p", { class: "draft__to da-mono-sm" },
      h("span", { text: `${hhmmss(rt.ts)}  ` }), h("strong", { text: rt.from || "jeu" }), h("span", { text: ` : ${rt.text || ""}` })),
    h("p", { class: "draft__text", text: d.text || (d.refusal ? `Pas de réponse : ${d.refusal}` : "(aucune réponse proposée)") }),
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
      ...fact("Agent", a.disabled ? `arrêté : ${a.disabled}` : stale ? `muet (état ${ago(s.agent_age_s)})` :
        `en service, modèle ${a.model}${a.model_claude_bot ? ` (${a.model_claude_bot} avec l'autre bot Claude)` : ""}`),
      ...fact("Propositions (1 h)", `${a.proposals_1h ?? 0} / ${lim.per_hour ?? "?"}, une toutes les ${lim.min_interval_s ?? "?"} s au plus`),
      ...fact("Appels au modèle (1 h)", `${a.calls_1h ?? 0} / ${lim.calls_per_hour ?? "?"}`),
      ...fact("Dernier appel", a.last_call ? `${hhmmss(a.last_call.ts)}, ${a.last_call.result}, ${a.last_call.ms ?? "?"} ms` : "aucun"));
    const SKIP = { ambient_limit: "trop de commentaires spontanés cette heure", alone: "seul à parler depuis 10 min",
      no_player_since: "aucun joueur n'a parlé depuis son dernier message", unanswered: "joueur déjà vanné 2 fois sans réponse" };
    facts.append(...fact("Commentaires spontanés (1 h)", `${a.ambient_calls_1h ?? 0} / ${lim.ambient_calls_per_hour ?? "?"} appels`));
    if (a.last_skip) facts.append(...fact("Dernier silence imposé", `${hhmmss(a.last_skip.ts)}, ${SKIP[a.last_skip.why] || a.last_skip.why}`));
    if (a.memory) {
      const m = a.memory;
      facts.append(...fact("Mémoire", `${m.players ?? 0} joueur(s), ${m.notes ?? 0} note(s), ` +
        `${m.conversation_open ? "conversation en cours" : "aucune conversation en cours"}, ` +
        `résumés ${m.calls_1h ?? 0} / ${m.calls_per_hour ?? "?"} par heure`));
    }
    if (a.last_memory) {
      const lm = a.last_memory;
      facts.append(...fact("Dernier résumé", `${hhmmss(lm.ts)}, ${lm.result || "?"}, ${lm.notes ?? 0} note(s) gardée(s)` +
        (lm.dropped ? `, ${lm.dropped} écartée(s) par le filtre` : "")));
    }
    if (!a.pseudo_set) facts.append(...fact("Attention", "CHAT_PSEUDO absent : l'agent ne répond à personne"));
    if (a.last_error) facts.append(...fact("Dernière erreur", a.last_error));
  }
  renderDirective(s);
  renderDraws(s && s.greet);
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
    text: "Aucune proposition. L'agent répond quand on le cite, commente parfois le chat, salue des arrivants et fête les exploits du bot ; le plus souvent, il se tait." }));
  renderMemory(s && s.memory);
}

/* Consigne opérateur : écrite ici, lue par l'agent seul (jamais montrée aux joueurs). */
function renderDirective(s) {
  const d = s && s.directive;
  const a = (s && s.agent) || {};
  dirInput.disabled = dirSave.disabled = dirClear.disabled = !(s && s.directive_writable);
  dirClear.hidden = !d;
  if (!d) { dirNow.textContent = "Aucune consigne active."; return; }
  const scope = d.scope === "all" ? "tous les messages" : "messages à l'autre bot Claude";
  let st = "pas encore lue par l'agent";
  if (a.directive_id === d.id) {
    const ap = a.directive_applied || {};
    st = ap.opened ? `lue à ${hhmmss(ap.ts)}, discussion ouverte avec ${ap.opened}` : `lue${ap.ts ? " à " + hhmmss(ap.ts) : ""}`;
  }
  dirNow.textContent = `Active (${scope}, depuis ${d.set_at ? hhmmss(d.set_at) : "?"}, ${st}) : ${d.text}`;
}

async function saveDirective(text) {
  dirSave.disabled = dirClear.disabled = true;
  try {
    await c.api("/api/chat/directive", { text, scope: dirScope.value });
    c.toast(text ? "Consigne transmise à l'agent. Elle ne lève aucune limite." : "Consigne retirée.");
    if (!text) dirInput.value = "";
  } catch (e) {
    c.toast(e.message, { error: true });
  } finally { dirSave.disabled = dirClear.disabled = false; }
}

function directiveBox() {
  dirInput = h("textarea", { id: "chatdir", maxlength: "300", rows: "2", class: "da-input",
    placeholder: "entame la discussion avec CLAUDE, sois amical, apprends à le connaître" });
  dirScope = h("select", { id: "chatdirscope", class: "da-input da-input--sm", "aria-label": "Portée de la consigne" },
    h("option", { value: "claude", text: "Avec l'autre bot Claude" }), h("option", { value: "all", text: "Pour tous les messages" }));
  dirSave = btn("Appliquer", "send", { cls: "da-btn--primary" });
  dirClear = btn("Retirer", null);
  dirNow = h("p", { class: "da-mono-sm directive__now" });
  const form = h("form", { class: "directive" },
    h("label", { for: "chatdir", class: "chat-h", text: "Consigne opérateur" }),
    h("p", { class: "hint", text: "Ajoutée au contexte de l'agent pour ses prochains messages, jamais montrée aux joueurs. Elle ne lève aucune limite : filtre, lignes rouges, anti-boucle, rythme. Avec l'autre bot Claude en ligne, la discussion s'ouvre tout de suite." }),
    dirInput, h("div", { class: "row-actions" }, dirScope, dirSave, dirClear), dirNow);
  form.addEventListener("submit", (ev) => { ev.preventDefault(); saveDirective(dirInput.value.trim()); });
  dirSave.addEventListener("click", (ev) => { ev.preventDefault(); if (dirInput.value.trim()) saveDirective(dirInput.value.trim()); });
  dirClear.addEventListener("click", (ev) => { ev.preventDefault(); saveDirective(""); });
  return form;
}

function renderDraws(g) {
  clear(draws);
  const items = (g && g.draws) || [];
  const p = g && g.p != null ? Math.round(g.p * 100) : "?";
  draws.appendChild(h("p", { class: "memp__h", text: `Tirages de bienvenue (${p} % de chances, un joueur accueilli ne l'est plus pendant 6 h)` }));
  if (!items.length) { draws.appendChild(h("p", { class: "empty", text: "Aucune arrivée de joueur depuis le démarrage." })); return; }
  draws.appendChild(h("ul", { class: "memlist" }, ...items.slice().reverse().map((d) => {
    const roll = d.roll != null ? `tirage ${Math.round(d.roll * 100)} %, ` : "";
    return h("li", {}, h("span", { class: "da-mono-sm memlist__k", text: `${hhmmss(d.ts)} ${d.player}` }),
      h("span", { text: `${roll}${d.result || "?"}${d.outcome ? " : " + d.outcome : ""}` }));
  })));
}

function when(ts) {
  if (!ts) return "?";
  const local = /^(\d{4})-(\d\d)-(\d\d) (\d\d:\d\d)$/.exec(String(ts));   // notes.md : heure de Paris, sans fuseau
  if (local) return `${local[3]}/${local[2]} ${local[4]}`;
  const d = new Date(String(ts).replace(" ", "T"));
  if (isNaN(d)) return String(ts).slice(0, 16);
  return d.toLocaleString("fr-FR", { timeZone: "Europe/Paris", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function playerEl(p) {
  const d = h("details", { class: "memp", open: openPlayers.has(p.name) || null });
  d.addEventListener("toggle", () => { d.open ? openPlayers.add(p.name) : openPlayers.delete(p.name); });
  d.appendChild(h("summary", {},
    h("strong", { text: p.name || "?" }),
    h("span", { class: "da-tag" + (p.tone === "hostile" ? " da-tag--signal" : ""), text: TONE[p.tone] || "ton inconnu" }),
    h("span", { class: "da-mono-sm memp__meta", text: `${p.messages} message(s), vu ${when(p.last_seen)}` })));
  const body = h("div", { class: "memp__body" });
  body.appendChild(h("p", { class: "da-mono-sm", text: "Sujets : " +
    (p.topics.length ? p.topics.map((t) => `${t.name} (${t.n})`).join(", ") : "aucun repéré") }));
  if (p.jokes.length) {
    body.appendChild(h("p", { class: "memp__h", text: "Vannes déjà faites (jamais refaites à ce joueur)" }));
    body.appendChild(h("ul", { class: "memlist" }, ...p.jokes.slice().reverse().map((j) =>
      h("li", {}, h("span", { class: "da-mono-sm memlist__k", text: j.sent ? "envoyée" : "proposée" }), h("span", { text: j.text })))));
  }
  if (p.recent.length) {
    body.appendChild(h("p", { class: "memp__h", text: "Derniers échanges" }));
    body.appendChild(h("ul", { class: "memlist" }, ...p.recent.map((r) =>
      h("li", {}, h("span", { class: "da-mono-sm memlist__k", text: `${hhmmss(r.ts)} ${r.who}` }), h("span", { text: r.text })))));
  }
  d.appendChild(body);
  return d;
}

function renderMemory(m) {
  clear(mem);
  mem.appendChild(h("h3", { id: "t-chatmem", class: "chat-h", text: "Mémoire de l'agent (lecture seule)" }));
  mem.appendChild(h("p", { class: "hint", text: "Tenue par le code de l'agent à partir du chat, après filtrage : aucune consigne, " +
    "rien sur toi ni sur l'infra. Une conversation est résumée 5 min après son dernier message." }));
  if (!m || !m.available) {
    mem.appendChild(h("p", { class: "empty", text: "Dossier chat_memory/ non monté dans l'interface." }));
    return;
  }
  mem.appendChild(h("p", { class: "memp__h", text: `Notes (${m.notes.length})` }));
  if (m.old.length) {
    mem.appendChild(h("ul", { class: "memlist" }, ...m.old.map((x) =>
      h("li", {}, h("span", { class: "da-mono-sm memlist__k", text: "ancien" }), h("span", { text: x })))));
  }
  if (m.notes.length) {
    mem.appendChild(h("ul", { class: "memlist" }, ...m.notes.slice().reverse().map((n) =>
      h("li", {}, h("span", { class: "da-mono-sm memlist__k", text: `${when(n.ts)} ${n.who}` }), h("span", { text: n.text })))));
  } else if (!m.old.length) {
    mem.appendChild(h("p", { class: "empty", text: "Aucune note pour l'instant." }));
  }
  mem.appendChild(h("p", { class: "memp__h", text: `Joueurs (${m.players_total})` }));
  if (!m.players.length) mem.appendChild(h("p", { class: "empty", text: "Aucun joueur en mémoire." }));
  for (const p of m.players) mem.appendChild(playerEl(p));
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

function askKey(e) {
  const d = e.data || {};
  return `${e.ts}|${d.from}|${d.text}`;
}

async function sendAsk(e, form) {
  const d = e.data || {};
  const [input, go, cancel] = [form.querySelector("input"), ...form.querySelectorAll("button")];
  go.disabled = cancel.disabled = input.disabled = true;
  try {
    await c.api("/api/chat/ask", { ts: e.ts, from: d.from, text: d.text, hint: input.value.trim() });
    c.toast("Demande transmise à l'agent. Sa réponse part seule (filtre et limites du jeu), voir « Sur demande » plus haut.");
    asks.delete(askKey(e));
    c.state.renderChat && c.state.renderChat();
  } catch (err) {
    c.toast(err.message, { error: true });
    go.disabled = cancel.disabled = input.disabled = false;
  }
}

function askForm(e) {
  const id = "ask-" + Math.random().toString(36).slice(2, 9);
  const input = h("input", { type: "text", id, maxlength: "100", class: "da-input da-input--sm ask__hint", autocomplete: "off",
    placeholder: "vanne-le sur sa défaite" });
  const go = btn("Générer et envoyer", "send", { cls: "da-btn--primary" });
  const cancel = btn("Annuler", null);
  const form = h("form", { class: "ask" },
    h("label", { for: id, class: "da-mono-sm", text: "Consigne pour l'agent (facultative, jamais montrée aux joueurs)" }),
    input, h("div", { class: "row-actions" }, go, cancel));
  form.addEventListener("submit", (ev) => { ev.preventDefault(); sendAsk(e, form); });
  go.addEventListener("click", () => sendAsk(e, form));
  cancel.addEventListener("click", () => { asks.delete(askKey(e)); c.state.renderChat && c.state.renderChat(); });
  setTimeout(() => input.focus(), 0);
  return form;
}

/* Bouton « Répondre » à côté d'un message du chat de moins de 30 min (ni annonce du jeu, ni message du bot). */
function chatAsk(e) {
  const d = e.data || {};
  const me = (c.state.chatagent && c.state.chatagent.agent && c.state.chatagent.agent.pseudo) || "";
  const age = ageS(e.ts);
  if (!d.from || d.system || age === null || age > ASK_MAX_AGE_S || (me && String(d.from).toUpperCase() === me.toUpperCase())) return null;
  const key = askKey(e);
  if (asks.has(key)) return asks.get(key);
  const b = btn("Répondre", "chat", { cls: "ask__btn", title: "Demander une réponse à l'agent de chat" });
  b.addEventListener("click", () => { asks.set(key, askForm(e)); c.state.renderChat && c.state.renderChat(); });
  return b;
}

export function init(ctx) {
  c = ctx;
  c.state.chatAsk = chatAsk;
  c.state.renderChat && c.state.renderChat();
  const panel = document.querySelector('[data-panel="chat"]');
  autoInput = h("input", { type: "checkbox", id: "chatauto" });
  autoInput.addEventListener("change", () => setAuto(autoInput.checked));
  autoNote = h("p", { class: "hint" });
  facts = h("dl", { class: "facts" });
  list = h("div", { class: "drafts" });
  mem = h("section", { class: "chatmem", "aria-labelledby": "t-chatmem" });
  draws = h("div", { class: "chatmem" });
  box = h("section", { class: "chatagent", "aria-labelledby": "t-chatagent" },
    h("h3", { id: "t-chatagent", class: "chat-h", text: "Réponses proposées par l'agent de chat" }),
    facts,
    h("div", { class: "row-actions" }, h("label", { class: "toggle", for: "chatauto" }, autoInput, "Mode automatique")),
    directiveBox(),
    autoNote, draws, list, mem);
  panel.querySelector(".hint").after(box);
  c.on("chatagent", render);
  setInterval(render, 15000);       // propositions qui deviennent périmées
  render();
}
