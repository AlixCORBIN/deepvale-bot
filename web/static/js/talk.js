/* Parler au bot (fil opérateur : inbox/ et outbox/), l'envoyer vers une destination, écrire dans le chat du jeu,
   éditer operator_notes.md. Le fil opérateur est un canal de confiance ; le chat du jeu ne l'est pas. */
import { h, btn, clear, hhmmss } from "./dom.js";
import { ic } from "./icons.js";

let c = null;

/* ------------------------------------------------------------------ fil opérateur */
function msgEl(m) {
  const me = m.from === "operator";
  const who = me ? "Toi" : "Superviseur";
  const status = me ? (m.done ? "traité" : "en attente") : (m.reply_to ? "réponse" : "");
  return h("article", { class: "msg" + (me ? " me" : "") },
    h("div", { class: "who" }, who, h("span", { class: "da-mono-sm", text: `${hhmmss(m.ts)}${status ? " · " + status : ""}` })),
    h("p", { text: m.text }));
}

function renderThread() {
  const box = document.getElementById("threadlist");
  if (!box) return;
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
  clear(box);
  const items = c.state.thread || [];
  for (const m of items) box.appendChild(msgEl(m));
  if (!items.length) box.appendChild(h("p", { class: "empty", text: "Aucun message. Le superviseur lira le prochain à son réveil." }));
  if (atBottom) box.scrollTop = box.scrollHeight;
}

function buildThread(panel) {
  const ta = h("textarea", { id: "msgtext", class: "da-input", maxlength: 4000, rows: 4,
    placeholder: "Consigne ou question pour le superviseur" });
  const send = h("button", { type: "button", class: "da-btn da-btn--primary" }, "Envoyer au superviseur",
    h("span", { class: "da-arrow", "aria-hidden": "true" }, ic("arrow")));
  const go = async () => {
    const text = ta.value.trim();
    if (!text) { ta.focus(); return; }
    send.disabled = true;
    try {
      await c.api("/api/messages", { text });
      ta.value = "";
      c.toast("Message déposé dans inbox/. Il réveillera le superviseur.");
    } catch (e) { c.toast(e.message, { error: true }); } finally { send.disabled = false; }
  };
  send.addEventListener("click", go);
  ta.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) go(); });
  panel.append(
    h("p", { class: "hint", text: "Canal de confiance, réservé à toi : un fichier par message dans inbox/, réponses du superviseur dans outbox/. Ctrl+Entrée pour envoyer." }),
    h("div", { id: "threadlist", class: "thread" }),
    h("div", { class: "composer" }, h("label", { class: "da-label", for: "msgtext", text: "Message" }), ta,
      h("div", { class: "row-actions" }, send)));
}

/* ------------------------------------------------------------------ chat du jeu (au nom du bot) */
function buildChat() {
  const panel = document.querySelector('[data-panel="chat"]');
  const input = h("input", { id: "chattext", class: "da-input", maxlength: 80, autocomplete: "off",
    placeholder: "Message public, visible par tous les joueurs" });
  const count = h("span", { class: "da-mono-sm", text: "0 / 80" });
  const send = btn("Écrire dans le chat", "chat");
  const err = h("p", { class: "da-error", hidden: true });
  input.addEventListener("input", () => {
    count.textContent = `${input.value.length} / 80`;
    err.hidden = !input.value.includes("#");
    err.textContent = "Le caractère # n'est pas accepté.";
  });
  const go = async () => {
    const text = input.value.trim();
    if (!text) { input.focus(); return; }
    send.disabled = true;
    try {
      await c.sendCmd("chat", text);
      input.value = ""; count.textContent = "0 / 80";
      c.toast("Envoyé au bot. Le filtre de guard décide de la publication.");
    } catch (e) { c.toast(e.message, { error: true }); } finally { send.disabled = false; }
  };
  send.addEventListener("click", go);
  input.addEventListener("keydown", e => { if (e.key === "Enter") go(); });
  const box = h("div", { class: "composer" },
    h("label", { class: "da-label", for: "chattext", text: "Écrire au nom du bot" }), input,
    h("div", { class: "row-actions" }, send, count),
    err,
    h("p", { class: "hint", text: "Déposé dans opchat/, puis filtré et tapé par le jeu (1 message / 20 s, 30 / h). Résultat dans Événements : CHAT_SENT, CHAT_REFUSED ou CHAT_WAIT." }));
  panel.insertBefore(box, document.getElementById("chatlist"));
  panel.insertBefore(h("h3", { class: "chat-h", text: "Messages lus dans le chat" }), document.getElementById("chatlist"));
}

/* ------------------------------------------------------------------ destinations */
async function buildDest() {
  const panel = document.getElementById("gopanel");
  const box = clear(document.getElementById("dest"));
  try {
    const j = await (await fetch("/api/landmarks")).json();
    for (const [name, label] of Object.entries(j.destinations)) {
      const b = btn(label, "pin", { title: `move_to ${name}` });
      b.addEventListener("click", async () => {
        b.disabled = true;
        try { await c.sendCmd("move_to", name); c.toast(`Envoyé vers : ${label}.`); }
        catch (e) { c.toast(e.message, { error: true }); } finally { b.disabled = false; }
      });
      box.appendChild(b);
    }
    document.getElementById("lmnote").textContent =
      `Repères visuels connus : ${j.templates.join(", ") || "aucun"}. Seules les destinations acceptées par le bot ont un bouton.`;
    panel.hidden = false;
  } catch (e) { panel.hidden = true; }
}

/* ------------------------------------------------------------------ notes de l'opérateur */
let notesMtime = null, notesDirty = false;
function buildNotes(panel) {
  const ta = h("textarea", { id: "notestext", class: "da-input notes-text da-mono", rows: 18, spellcheck: "false" });
  const save = btn("Enregistrer les notes", "pen");
  const meta = h("span", { class: "da-mono-sm" });
  const reload = btn("Recharger", "refresh", { title: "Relire operator_notes.md et abandonner les modifications" });
  ta.addEventListener("input", () => { notesDirty = true; meta.textContent = "Modifications non enregistrées"; });
  const load = async () => {
    try {
      const j = await (await fetch("/api/notes")).json();
      if (j.error) throw new Error(j.error);
      ta.value = j.text; notesMtime = j.mtime; notesDirty = false;
      meta.textContent = j.writable ? `Lu à ${hhmmss(Date.now())}` : `Lecture seule : ${j.readonly_reason || "raison inconnue"}`;
      save.disabled = ta.disabled = !j.writable;
    } catch (e) { meta.textContent = `Lecture impossible : ${e.message}`; save.disabled = true; }
  };
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      const j = await c.api("/api/notes", { text: ta.value, base_mtime: notesMtime }, "PUT");
      notesMtime = j.mtime; notesDirty = false;
      meta.textContent = `Enregistré à ${hhmmss(Date.now())}`;
      c.toast("Notes enregistrées.");
    } catch (e) {
      meta.textContent = `Non enregistré : ${e.message}`;     // l'erreur reste affichée à côté du bouton
      c.toast(e.message, { error: true });
    } finally { save.disabled = false; }
  });
  reload.addEventListener("click", load);
  panel.append(
    h("p", { class: "hint", text: "operator_notes.md : seule source de consignes du superviseur en plus de son prompt. Autorisations (dons, échanges, serveur 2) à écrire ici." }),
    h("div", { class: "composer composer--wide" }, ta, h("div", { class: "row-actions" }, save, reload, meta)));
  load();
  c.on("docs", d => { if (String(d.notes) !== String(notesMtime) && !notesDirty) load(); });
}

export function init(ctx) {
  c = ctx;
  const thread = document.querySelector('[data-panel="thread"]');
  buildThread(thread);
  c.showTab("thread");
  buildNotes(document.querySelector('[data-panel="notes"]'));
  c.showTab("notes");
  buildChat();
  buildDest();
  c.on("thread", renderThread);
  renderThread();
}
