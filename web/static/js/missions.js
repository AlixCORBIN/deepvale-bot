/* Onglet « Missions » : quêtes du jeu depuis bridge/progress.json (validé côté serveur, web/app/missions.py).
   Lecture seule. Noms du jeu uniquement ; tout passe par textContent. */
import { h, clear, hhmmss, ago, dur, num } from "./dom.js";
import { ic } from "./icons.js";

let c = null, box = null;
let doneOpen = false;                       // liste des quêtes terminées : repliée par défaut, état gardé

function reward(r) {
  if (!r) return null;
  const parts = [];
  if (r.coins != null) parts.push(`${num(r.coins)} pièces`);
  for (const [k, v] of Object.entries(r.mats || {})) parts.push(`${num(v)} ${k}`);
  return parts.length ? parts.join(", ") : null;
}

function goalEl(g) {
  const pct = g.goal ? Math.min(100, Math.round((g.done / g.goal) * 100)) : 0;
  const bar = h("div", { class: "da-progress__bar", role: "progressbar", "aria-valuemin": "0",
    "aria-valuemax": String(g.goal), "aria-valuenow": String(g.done), "aria-label": g.label });
  const fill = h("span");
  fill.style.width = `${pct}%`;          // propriété CSSOM : permise par la CSP (pas d'attribut style)
  bar.appendChild(fill);
  return h("div", { class: "da-progress mission__goal" + (g.done >= g.goal ? " is-done" : "") },
    h("div", { class: "da-progress__meta" },
      h("span", { class: "mission__goal-label", text: g.label }),
      h("span", { text: `${num(g.done)} / ${num(g.goal)}` })),
    bar);
}

function questHead(q, big) {
  const tags = [];
  if (q.state === "ready") tags.push(h("span", { class: "da-tag da-tag--success" }, ic("check"), "À rendre"));
  const meta = [];
  if (q.npc) meta.push(`PNJ ${q.npc}`);
  const rw = reward(q.reward);
  meta.push(rw ? `récompense ${rw}` : "récompense inconnue");
  if (q.state !== "ready") {
    const src = { "estimé": "estimé ici", "mesuré": "rythme mesuré", "modèle du bot": "modèle du bot" }[q.eta_src];
    meta.push(q.eta_s != null ? `reste ${q.eta_s > 0 ? dur(q.eta_s) : "0 s"}${q.eta_scope ? ` (${q.eta_scope.toLowerCase()})` : ""}${src ? `, ${src}` : ""}`
      : "temps restant inconnu");
  }
  return [h(big ? "h3" : "h4", { class: "mission__title" }, h("span", { text: q.title }), ...tags),
    h("p", { class: "mission__meta da-mono-sm", text: meta.join("  ·  ") })];
}

function questEl(q, big) {
  return h("article", { class: "mission" + (big ? " mission--main" : "") + (q.state === "ready" ? " mission--ready" : "") },
    ...questHead(q, big), ...q.goals.map(goalEl));
}

function section(title, ...children) {
  return h("section", { class: "missions__sec" }, h("h3", { class: "missions__h", text: title }), ...children);
}

function nextBlock(n, m) {
  const items = [];
  for (const q of n.quests) items.push(h("li", {}, h("span", { class: "memlist__k da-mono-sm", text: "Quête" }),
    h("span", { text: `${q.title}${q.npc ? ` (${q.npc})` : ""}${reward(q.reward) ? `, ${reward(q.reward)}` : ""}` })));
  for (const p of n.npcs) items.push(h("li", {}, h("span", { class: "memlist__k da-mono-sm", text: "PNJ" }),
    h("span", { text: `${p.npc}${p.why ? ` : ${p.why.toLowerCase()}` : ""}${reward(p.reward) ? `, ${reward(p.reward)}` : ""}` })));
  for (const b of n.buys) {
    const miss = reward(b.missing);
    const rule = b.rule30 ? `, ${num(b.rule30)} pièces de plus pour rester sous 30 %` : "";
    items.push(h("li", {}, h("span", { class: "memlist__k da-mono-sm", text: "Achat" }),
      h("span", { text: `${b.item}${reward(b.cost) ? `, coût ${reward(b.cost)}` : ""}${miss ? `, manque ${miss}` : rule ? "" : ", tout est réuni"}${rule}` })));
  }
  const out = [];
  if (items.length) out.push(h("ul", { class: "memlist" }, ...items));
  else out.push(h("p", { class: "empty", text: "Rien de prévu pour l'instant." }));
  if (!n.detailed) out.push(h("p", { class: "hint", text: "Prochaines quêtes et achats : en attente des données du jeu (progress.json, format 2)." }));
  return section("À faire ensuite", ...out);
}

function skillsBlock(skills) {
  const slots = [1, 2, 3, 4].map(k => {
    const s = skills.find(x => x.key === k);
    return h("li", { class: "skill" + (s ? "" : " skill--empty") },
      h("span", { class: "skill__key da-mono-sm", text: String(k) }), h("span", { text: s ? s.name : "libre" }));
  });
  return section("Compétences", h("ol", { class: "skills" }, ...slots));
}

function render() {
  if (!box) return;
  const m = c.state.missions;
  clear(box);
  if (!m || !m.available) {
    box.appendChild(h("p", { class: "empty", text: "En attente des données (bridge/progress.json, préparé par la session jeu)." }));
    return;
  }
  const age = m.ts ? (Date.now() - Date.parse(m.ts)) / 1000 : null;
  box.appendChild(h("p", { class: "missions__ts da-mono-sm" }, ic("clock"),
    h("span", { text: m.ts ? `Données du jeu du ${hhmmss(m.ts)} (${ago(age)})` : "Date des données inconnue" })));
  if (m.stale) box.appendChild(h("p", { class: "missions__stale" }, ic("warning"),
    h("span", { text: "Données de plus de 2 minutes : le bot est sans doute arrêté, les chiffres ne bougent plus." })));
  if (m.doing && m.doing.mode) {
    const d = m.doing;
    box.appendChild(h("p", { class: "missions__doing da-mono-sm",
      text: `En ce moment : ${d.mode}${d.field ? `, ${d.field.toLowerCase()}` : ""}${d.phase ? `, ${d.phase.toLowerCase()}` : ""}` }));
  }
  if (m.format === 1) box.appendChild(h("p", { class: "hint", text: "Champs, récompenses et quêtes à rendre détaillés : en attente du format 2 de progress.json (demandé à la session jeu)." }));
  if (m.ready.length) box.appendChild(section(`À rendre (${m.ready.length})`, ...m.ready.map(q => questEl(q, false))));
  box.appendChild(section("Quête active", m.active ? questEl(m.active, true) : h("p", { class: "empty", text: "Aucune quête en cours." })));
  box.appendChild(nextBlock(m.next, m));
  box.appendChild(skillsBlock(m.skills));
  if (m.others.length) box.appendChild(section("Autres quêtes en cours", ...m.others.map(q => questEl(q, false))));
  const det = h("details", { class: "missions__done" });
  det.open = doneOpen;
  det.addEventListener("toggle", () => { doneOpen = det.open; });
  det.appendChild(h("summary", { class: "missions__h", text: `Quêtes terminées (${m.done.length})` }));
  if (m.done.length) {
    det.appendChild(h("ul", { class: "memlist" }, ...m.done.map(d => h("li", {},
      h("span", { class: "memlist__k da-mono-sm", text: d.at_hms || "heure inconnue" }),
      h("span", { text: `${d.title}${d.npc ? ` (${d.npc})` : ""}${reward(d.reward) ? `, ${reward(d.reward)}` : ""}` })))));
  } else det.appendChild(h("p", { class: "empty", text: "Aucune quête terminée connue." }));
  box.appendChild(det);
}

export function init(ctx) {
  c = ctx;
  box = document.getElementById("missionsbox");
  c.on("missions", render);
  setInterval(render, 30000);            // l'âge des données et le temps restant avancent
  fetch("/api/missions").then(r => r.json()).then(d => { if (!c.state.missions) { c.state.missions = d; render(); } }).catch(() => {});
  render();
}
