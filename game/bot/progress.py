"""bridge/progress.json : avancement du jeu tiré des données exactes du client (window.__mine), format stable v2.

Écrit par un fil indépendant (toutes les 30 s, et tout de suite quand le contenu change), que le bot soit en pause,
en boucle vision ou sous DVM. Lecture seule : une expression JavaScript fixe, aucun texte venant du chat.
Format documenté dans COORDINATION.md (section « progress.json »). Les clés v1 (quest, skills, last_skill,
quests_done) restent pour web/app/chatctx.py.
"""
import json
import math
import os
import re
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME_RE = re.compile(r"[^A-Z0-9 '\-]")

EXPR = r"""(() => { const M = window.__mine; if (!M || !M.state || !M.QUEST_CHAINS) return null;
  const FN = id => { const f = (M.FIELDS || []).find(x => x.id === id); return f ? f.name : null; };
  const QAT = (C, i) => C.quests[i] || (C.gen && i >= C.quests.length ? C.gen(i - C.quests.length) : undefined);
  const chains = M.QUEST_CHAINS.map(C => { const s = M.state.quests[C.id] || {}; const Q = QAT(C, s.i), N1 = QAT(C, s.i + 1);
    return { id: C.id, npc: C.npc, st: s.st, i: s.i, p: s.p || [],
      q: Q ? { title: Q.title, reward: Q.reward || 0, items: Q.items || null,
               goals: Q.goals.map(g => ({ t: g.t, n: g.n, field: g.field ? FN(g.field) : null, ore: g.ore || null,
                                          mat: g.mat || null })) } : null,
      done: C.quests.slice(0, s.i).map(x => [x.title, x.reward || 0]),
      next: N1 ? [N1.title, N1.reward || 0] : null }; });
  const D = window.DVM;
  return JSON.stringify({ chains, skills: M.state.skillsOn || [], coins: M.state.coins, mats: M.state.mats,
    bagCap: M.bagCap ? M.bagCap() : null,
    dvm: D ? { on: !!D.on, phase: D.phase || null, field: D.field || null, plan: D.questPlan ? D.questPlan() : null,
               cps: D.m && D.m.mineT ? D.m.mineN / D.m.mineT : null,
               trip: D.m && D.m.overN ? D.m.over / D.m.overN : null } : null }); })()"""


def name(x):
    """Nom du jeu nettoyé : majuscules, lettres, chiffres, espace, apostrophe, tiret ; 40 caractères."""
    if not isinstance(x, str):
        return None
    s = NAME_RE.sub("", x.upper()).strip()[:40]
    return s or None


def num(x, lo=0, hi=10**9):
    return x if isinstance(x, (int, float)) and lo <= x <= hi else None


def shop_next(coins, mats, path=None):
    """Objectifs d'achat suivants (shop_targets.json, statut ≠ acheté) : prix et ce qui manque."""
    try:
        targets = json.load(open(path or os.path.join(HERE, "shop_targets.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for t in targets:
        if t.get("status") == "acheté":
            continue
        miss = {k: n - (mats or {}).get(k, 0) for k, n in (t.get("items") or {}).items() if (mats or {}).get(k, 0) < n}
        need = max(0, t.get("coins", 0) - (coins or 0))
        share = max(0, math.ceil(t.get("coins", 0) / 0.6) - (coins or 0))     # règle des 60 % (22/12)
        out.append({"item": name(t.get("name")), "price": t.get("coins"), "missing_items": miss,
                    "missing_coins": need, "coins_needed_30pct": share})
    return out[:8]


def build(raw, done_log=None, prev_skills=None, last_skill=None):
    """raw : résultat de EXPR (dict). Renvoie le contenu de progress.json (sans ts)."""
    active, ready, next_known, unvisited, done = [], [], [], [], []
    for c in raw.get("chains") or []:
        npc = name(c.get("npc"))
        q = c.get("q")
        for title, reward in c.get("done") or []:
            done.append({"name": name(title), "giver": npc, "reward": num(reward)})
        if q and c.get("st") in (1, 2):
            goals = []
            for k, g in enumerate(q.get("goals") or []):
                n = num(g.get("n")) or 0
                p = num((c.get("p") or [0] * 9)[k] if k < len(c.get("p") or []) else 0) or 0
                goals.append({"type": name(g.get("t")), "done": min(p, n), "goal": n,
                              "text": f"{min(p, n)}/{n}", "field": name(g.get("field")),
                              "color": name(g.get("ore")), "material": name(g.get("mat"))})
            e = {"name": name(q.get("title")), "giver": npc, "goals": goals, "reward": num(q.get("reward")),
                 "state": "terminée à rendre" if c.get("st") == 2 else "en cours"}
            (ready if c.get("st") == 2 else active).append(e)
            nx = c.get("next")
            if isinstance(nx, list) and nx:
                next_known.append({"name": name(nx[0]), "giver": npc, "reward": num(nx[1]) if len(nx) > 1 else None})
        elif q and c.get("st") == 0:
            unvisited.append({"giver": npc, "quest": name(q.get("title")), "reward": num(q.get("reward"))})
    for d in done:                                       # heure et récompense reçue, si la remise a été vue
        hit = (done_log or {}).get(d["name"] or "")
        if hit:
            d["ts"], d["reward"] = hit.get("ts"), hit.get("reward", d["reward"])
    quests = ready + active
    main = quests[0] if quests else None
    skills = [name(s) for s in (raw.get("skills") or [])]
    learned = [s for s in skills if s]
    if prev_skills is not None:
        new = [s for s in learned if s not in prev_skills]
        if new:
            last_skill = new[-1]
    last_skill = last_skill or (learned[-1] if learned else None)
    dvm = raw.get("dvm") or {}
    plan = None
    try:
        plan = json.loads(dvm.get("plan")) if dvm.get("plan") else None
    except ValueError:
        plan = None
    doing = {"mode": "DVM" if dvm.get("on") else "boucle vision ou pause", "field": name(dvm.get("field")) if dvm.get("on") else None,
             "phase": name(dvm.get("phase")) if dvm.get("on") else None}
    if plan and plan.get("field") and plan.get("goal"):
        left = max(0, (num((plan.get("goal") or {}).get("n")) or 0) - (num(plan.get("p")) or 0))
        cap = num(raw.get("bagCap"), 1) or 300
        cps, trip = num(dvm.get("cps"), 0, 1000), num(dvm.get("trip"), 0, 3600) or 0
        doing.update({"quest": name(plan.get("quest")), "quest_field": name(plan.get("field")), "left": left,
                      "bags_left": math.ceil(left / cap)})
        doing["quest_field_farmed"] = bool(dvm.get("on")) and doing["field"] == doing["quest_field"]
        if cps and doing["quest_field_farmed"]:
            # temps de minage + un trajet/vente par sac (mesures de DVM)
            doing["minutes_left"] = round((left / cps + math.ceil(left / cap) * trip) / 60, 1)
    return {
        "version": 2,
        "quest": ({"name": main["name"], "giver": main["giver"],
                   "done": sum(g["done"] for g in main["goals"]), "goal": sum(g["goal"] for g in main["goals"])}
                  if main else None),
        "quests": quests,
        "quests_done": [d["name"] for d in done if d["name"]],
        "quests_done_detail": done[-30:],
        "next_quests": next_known,
        "npcs_waiting": unvisited,
        "doing": doing,
        "skills": learned,
        "skill_slots": skills[:4],
        "last_skill": last_skill,
        "shop_next": shop_next(raw.get("coins"), raw.get("mats")),
    }


class ProgressWriter(threading.Thread):
    def __init__(self, cdp, bridge, log, period=30.0):
        super().__init__(daemon=True, name="progress")
        self.cdp, self.bridge, self.log, self.period = cdp, bridge, log, period
        self.path = os.path.join(bridge, "progress.json")
        self.state_path = os.path.join(bridge, "progress_state.json")
        self.last, self.t_write, self._stop = None, 0.0, False

    def _state(self):
        try:
            return json.load(open(self.state_path, encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def record_turn_in(self, title, reward):
        st = self._state()
        st.setdefault("done", {})[name(title) or "?"] = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "reward": reward}
        self._save_state(st)

    def _save_state(self, st):
        with open(self.state_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(self.state_path + ".tmp", self.state_path)

    def measured_eta(self, doing, now):
        """Temps restant d'après le rythme réel du compteur de quête (10 dernières minutes)."""
        if doing.get("left") is None or not doing.get("quest_field_farmed"):
            return
        key = (doing.get("quest"), doing.get("quest_field"))
        if key != getattr(self, "_eta_key", None):
            self._eta_key, self._eta = key, []
        self._eta = [(t, l) for t, l in self._eta if now - t <= 600] + [(now, doing["left"])]
        t0, l0 = self._eta[0]
        if now - t0 >= 120 and l0 > doing["left"]:
            rate = (l0 - doing["left"]) / (now - t0)
            doing["minutes_left"] = round(doing["left"] / rate / 60, 1)
            doing["rate_per_h"] = round(rate * 3600)
            doing["eta_source"] = "mesuré"
        elif "minutes_left" in doing:
            doing["eta_source"] = "modèle DVM"

    def add_bot_status(self, data):
        """Statut décidé par le superviseur (bridge/quest_status.json, moins de 30 min) : « en cours (débloque …) »,
        « écartée : pas rentable », « bloquée : champ inaccessible (…) ». Hors quête suivie, pas d'estimation de temps."""
        try:
            qs = json.load(open(os.path.join(self.bridge, "quest_status.json"), encoding="utf-8"))
            fresh = time.time() - time.mktime(time.strptime(qs["ts"], "%Y-%m-%dT%H:%M:%S")) < 1800
        except (OSError, ValueError, KeyError, TypeError):
            return
        if not fresh:
            return
        st = {name(k): str(v)[:120] for k, v in (qs.get("quests") or {}).items()}
        for q in data.get("quests") or []:
            if q.get("name") in st:
                q["bot_status"] = st[q["name"]]

    def step(self):
        raw = self.cdp.eval(EXPR)
        if not raw:
            return False
        st = self._state()
        data = build(json.loads(raw), st.get("done"), st.get("skills"), st.get("last_skill"))
        self.measured_eta(data["doing"], time.time())
        self.add_bot_status(data)
        if data["skills"] != st.get("skills") or data["last_skill"] != st.get("last_skill"):
            st["skills"], st["last_skill"] = data["skills"], data["last_skill"]
            self._save_state(st)
        now = time.time()
        if data != self.last or now - self.t_write >= self.period:
            self.last, self.t_write = data, now
            out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **data}
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
            os.replace(self.path + ".tmp", self.path)
        return True

    def run(self):
        while not self._stop:
            try:
                self.step()
            except Exception as e:
                self.log(f"progress.json : {type(e).__name__}")
            time.sleep(5)      # contenu relu toutes les 5 s : écrit dès qu'il change, et au moins toutes les 30 s
