"""Onglet « Missions » : quêtes du jeu, objectifs, récompenses, à rendre, à faire ensuite, compétences.

Source unique : /bridge/progress.json, écrit par la session jeu (monté ici en lecture seule). Format 2 décrit dans
COORDINATION.md (« progress.json (format v2) ») : quests, quests_done_detail, next_quests, npcs_waiting, doing,
skill_slots, shop_next. L'ancien format (quests_all) reste lu. Tout est revalidé ici (types, bornes, noms du jeu en
liste de caractères fermée, nom invalide écarté) : rien de ce fichier n'est affiché sans contrôle. Temps restant :
celui du bot (doing.minutes_left) pour la quête visée, sinon la vitesse observée ici sur 60 min. Fichier de plus de
2 min : bot arrêté, données signalées comme périmées.
"""
import json
import re
import time
from datetime import datetime
from pathlib import Path

NAME = re.compile(r"^[A-Z0-9][A-Z0-9 '-]*$")
ID = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,23}$")
FIELDS = {"quartz": "Quartz Ring", "amethyst": "Amethyst Isle", "emerald": "Emerald Terrace",
          "prism": "Prism Plateau", "onsen": "Hot Spring Rocks", "bamboo": "Bamboo Grove",
          "cavern": "Quartz Cavern", "obsidian": "Obsidian Shelf", "charred": "Charred Grove",
          "pyrite": "Pyrite Steps", "sacred": "The Sacred Circle", "challenge": "The Challenge Field"}
MATS = {"wood": "bois", "clay": "argile", "silk": "soie", "feather": "plumes", "leaf": "feuilles",
        "berry": "baies", "twine": "ficelle", "plank": "planches", "resin": "résine", "vial": "fioles",
        "glue": "colle", "pouch": "sacoches", "rope": "cordes", "cloth": "tissu", "sunstone": "sunstone",
        "obsidian": "obsidienne", "pyrite": "pyrite", "tonicCrystal": "tonique de cristal"}
STALE_S = 120
MATS_CI = {k.lower(): v for k, v in MATS.items()}
KINDS = {"mine": "Miner", "mat": "Ramasser", "craft": "Fabriquer", "use": "Utiliser", "hatch": "Faire éclore"}
ETA_WINDOW_S = 3600
MAX_QUESTS = 20
_samples = {}                 # quête -> [(heure, total fait)] : vitesse observée pour le temps restant


def _name(v, n=40):
    if not isinstance(v, str):
        return None
    s = " ".join(v.upper().split())
    return s if len(s) <= n and NAME.match(s) else None      # nom invalide : écarté, jamais retouché


def _int(v, lo=0, hi=10**9):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def _id(v):
    return v if isinstance(v, str) and ID.match(v) else None


def _mat_label(m):
    return MATS.get(m, m) if _id(m) else None


def _reward(v):
    if _int(v) is not None:
        return {"coins": _int(v), "mats": {}}
    if isinstance(v, dict):
        mats = v.get("mats") if isinstance(v.get("mats"), dict) else {}
        return {"coins": _int(v.get("coins")),
                "mats": {_mat_label(k): _int(n) for k, n in list(mats.items())[:10] if _mat_label(k) and _int(n)}}
    return None


def _goal(g, done):
    if isinstance(g, dict) and "type" in g:          # format 2 : {type, done, goal, field, material}
        kind = str(g.get("type")).lower() if str(g.get("type")).lower() in KINDS else None
        field = _name(g.get("field"))
        field = field.title() if field else None
        mat = _name(g.get("material"))
        mat = MATS_CI.get(mat.lower(), mat.lower()) if mat else None
        n, done = _int(g.get("goal")), g.get("done")
    elif isinstance(g, dict):
        kind = g.get("t") if g.get("t") in KINDS else None
        field = FIELDS.get(g.get("field")) if isinstance(g.get("field"), str) else None
        mat = _mat_label(g.get("mat"))
        n = _int(g.get("n"))
    else:
        kind, field, mat, n = None, None, None, _int(g)
    if n is None or n == 0:
        return None
    label = KINDS.get(kind, "Objectif")
    if kind == "mine":
        label += f" · {field}" if field else " (champ non précisé)"
    elif mat:
        label += f" : {mat}"
    d = _int(done) or 0
    return {"label": label, "kind": kind, "field": field, "mat": mat, "done": min(d, n), "goal": n}


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _eta(key, done, goal, now, given=None):
    """Temps restant : celui du jeu s'il est donné, sinon la vitesse observée ici (60 min glissantes)."""
    if _int(given) is not None:
        return _int(given), "jeu"
    s = _samples.setdefault(key, [])
    if not s or s[-1][1] != done:
        s.append((now, done))
    while s and now - s[0][0] > ETA_WINDOW_S:
        s.pop(0)
    if len(_samples) > 50:
        for k in list(_samples)[:-50]:
            del _samples[k]
    if done >= goal:
        return 0, "fait"
    if len(s) >= 2 and s[-1][1] > s[0][1] and s[-1][0] > s[0][0]:
        rate = (s[-1][1] - s[0][1]) / (s[-1][0] - s[0][0])
        return int((goal - done) / rate), "estimé"
    return None, None


def _quest(x, now):
    if not isinstance(x, dict):
        return None
    title = _name(x.get("title") or x.get("name"))
    if not title:
        return None
    goals_in = x.get("goals") if isinstance(x.get("goals"), list) else []
    p = x.get("p") if isinstance(x.get("p"), list) else []
    goals = [g for g in (_goal(g, p[i] if i < len(p) else 0) for i, g in enumerate(goals_in[:8])) if g]
    npc = _name(x.get("npc") or x.get("giver"))
    if not goals:
        return None
    done, goal = sum(g["done"] for g in goals), sum(g["goal"] for g in goals)
    ready = x.get("state") in ("ready", "terminée à rendre") or all(g["done"] >= g["goal"] for g in goals)
    eta, src = _eta(title, done, goal, now, x.get("eta_s"))
    return {"title": title, "npc": npc, "state": "ready" if ready else "active",
            "reward": _reward(x.get("reward")), "goals": goals, "done": done, "goal": goal,
            "eta_s": eta, "eta_src": src}


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _buy(b):
    item = _name(b.get("item"))
    if not item:
        return None
    mi = b.get("missing_items") if isinstance(b.get("missing_items"), dict) else {}
    return {"item": item, "cost": {"coins": _int(b.get("price")), "mats": {}},
            "missing": {"coins": _int(b.get("missing_coins")) or None,
                        "mats": {_mat_label(k): _int(n) for k, n in list(mi.items())[:10] if _mat_label(k) and _int(n)}},
            "rule30": _int(b.get("coins_needed_30pct")) or None}


def normalize(pr, now=None):
    now = time.time() if now is None else now
    if not pr:
        return {"available": False}
    v2 = isinstance(pr.get("quests"), list)
    raw = pr.get("quests") if v2 else (pr.get("quests_all") if isinstance(pr.get("quests_all"), list) else [])
    doing = pr.get("doing") if isinstance(pr.get("doing"), dict) else {}
    target = _name(doing.get("quest"))
    left_min = doing.get("minutes_left")
    eta_given = int(left_min * 60) if isinstance(left_min, (int, float)) and 0 <= left_min < 10**6 else None
    qs = []
    for x in raw[:MAX_QUESTS]:
        if isinstance(x, dict) and target and _name(x.get("name") or x.get("title")) == target and eta_given is not None:
            x = dict(x, eta_s=eta_given)
        q = _quest(x, now)
        if q:
            if q.get("eta_src") == "jeu":
                q["eta_src"] = "mesuré" if doing.get("eta_source") == "mesuré" else "modèle du bot"
                q["eta_scope"] = _name(doing.get("quest_field"))
            qs.append(q)
    cur = pr.get("quest") if isinstance(pr.get("quest"), dict) else {}
    cur_name = _name(cur.get("name"))
    if not qs and cur_name and _int(cur.get("goal")):
        qs = [q for q in [_quest({"title": cur_name, "npc": cur.get("giver"), "goals": [cur["goal"]],
                                  "p": [cur.get("done")]}, now)] if q]
    ready = [q for q in qs if q["state"] == "ready"]
    active_all = [q for q in qs if q["state"] == "active"]
    pick = target or cur_name
    active = next((q for q in active_all if q["title"] == pick), active_all[0] if active_all else None)
    others = [q for q in active_all if q is not active]
    done_log = []
    src = pr.get("quests_done_detail") if isinstance(pr.get("quests_done_detail"), list) else \
        (pr.get("done_log") if isinstance(pr.get("done_log"), list) else [])
    for d in src[-50:]:
        if isinstance(d, dict) and _name(d.get("name") or d.get("title")):
            at = d.get("ts") or d.get("at")
            done_log.append({"title": _name(d.get("name") or d.get("title")), "npc": _name(d.get("giver") or d.get("npc")),
                             "at": str(at)[:25] if _ts(at) else None, "reward": _reward(d.get("reward")),
                             # heure telle qu'écrite par le jeu (heure locale, souvent sans fuseau) : affichée sans conversion
                             "at_hms": str(at)[11:19] if _ts(at) else None})
    if not done_log and isinstance(pr.get("quests_done"), list):
        done_log = [{"title": t, "npc": None, "at": None, "reward": None}
                    for t in (_name(x) for x in pr["quests_done"][-50:]) if t]
    done_log.sort(key=lambda d: d["at"] or "")              # remises datées en dernier (les plus récentes)
    nxt = {"quests": [], "npcs": [], "buys": [], "detailed": v2}
    for q in (pr.get("next_quests") if isinstance(pr.get("next_quests"), list) else [])[:10]:
        if isinstance(q, dict) and _name(q.get("name")):
            nxt["quests"].append({"title": _name(q.get("name")), "npc": _name(q.get("giver")), "reward": _reward(q.get("reward"))})
    for q in ready:                                   # une quête finie : son PNJ est à visiter
        if q["npc"]:
            nxt["npcs"].append({"npc": q["npc"], "why": f"RENDRE {q['title']}"[:60], "reward": q["reward"]})
    for n in (pr.get("npcs_waiting") if isinstance(pr.get("npcs_waiting"), list) else [])[:10]:
        if isinstance(n, dict) and _name(n.get("giver")):
            qn = _name(n.get("quest"))
            nxt["npcs"].append({"npc": _name(n.get("giver")), "why": f"PROPOSE {qn}"[:60] if qn else "QUETE PROPOSEE",
                                "reward": _reward(n.get("reward"))})
    for b in (pr.get("shop_next") if isinstance(pr.get("shop_next"), list) else [])[:10]:
        if isinstance(b, dict):
            bb = _buy(b)
            if bb:
                nxt["buys"].append(bb)
    skills = []
    slots = pr.get("skill_slots") if isinstance(pr.get("skill_slots"), list) else None
    for i, s in enumerate((slots if slots is not None else (pr.get("skills") if isinstance(pr.get("skills"), list) else []))[:4]):
        name = _name(s)
        if name:
            skills.append({"key": i + 1, "name": name})
    ts = pr.get("ts")
    t = _ts(ts)
    age = int(now - t) if t else None
    doing_out = None
    if doing:
        doing_out = {"mode": _name(doing.get("mode")), "field": _name(doing.get("field")), "phase": _name(doing.get("phase"))}
    return {"available": True, "ts": str(ts)[:25] if t else None, "age_s": age,
            "stale": age is not None and age > STALE_S, "format": 2 if v2 else 1, "doing": doing_out,
            "active": active, "ready": ready, "others": others, "done": done_log[::-1], "next": nxt,
            "skills": skills, "last_skill": _name(pr.get("last_skill"))}


def load(bridge: Path, now=None):
    return normalize(_read(bridge / "progress.json"), now)


def signature(bridge: Path):
    try:
        return (bridge / "progress.json").stat().st_mtime_ns
    except OSError:
        return None
