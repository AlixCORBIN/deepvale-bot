"""Résumé public de l'état du bot pour l'agent de chat : /chat_ctx/summary.json.

deepvale-chat ne monte que ce dossier (lecture seule), jamais bridge/. Le résumé est fait d'une liste fermée de
champs, chacun validé : nombres bornés, noms courts en majuscules et chiffres. Aucune info d'infra (pas de chemin,
d'hôte, de version, de CPU, de réseau), aucun pseudo d'autre joueur.

Sources (lecture seule) : bridge/status.json (argent, état, cycles), bridge/events.log (argent au début du jour,
et `events` : les derniers exploits de moins de 30 min, en libellés fabriqués ici à partir de champs validés :
quête rendue avec sa récompense, déblocage, nouvelle compétence, objet rare ; pas les séries de sacs ni les
matériaux courants),
et, s'il existe, bridge/progress.json, écrit côté jeu (quête du jeu en cours, compétences) ; voir COORDINATION.md.
"""
import asyncio
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

CTX = Path(os.environ.get("CHAT_CTX_DIR", "/chat_ctx"))
NAME = re.compile(r"^[A-Z0-9][A-Z0-9 '\-]{0,39}$")
STATES = {"MINE": "mine", "GO_FIELD": "va au champ", "GO_SELL": "va vendre", "SELL": "vend", "IDLE": "attend",
          "PAUSED": "en pause"}
PLACES = {"champ_amethyste": "champ d'améthyste", "quartz": "Quartz Ring", "emerald": "Emerald Terrace",
          "prism": "Prism Plateau", "homestead": "homestead", "vente": "plateforme de vente",
          "hotspring": "Hot Spring Rocks"}
EVENT_TYPES = ("NPC_TALK", "UNLOCK", "NEW_SKILL", "NEW_ITEM")
# Le jeu n'indique pas la rareté : un objet nouveau compte comme rare sauf s'il est un matériau ou un objet courant.
COMMON_ITEMS = re.compile(r"\b(WOOD|LOGS?|SAND|FEATHERS?|LEAF|LEAVES|BERR(Y|IES)|SILK|ORBS?|TWINE|PLANKS?|GLUE|"
                          r"VIAL|TONIC|QUARTZ|AMETHYSTS?|EMERALDS?|CRYSTALS?|CLAY|PYRITE|RESIN|COINS?|STRAW|THREAD|"
                          r"SPOOLS?)\b")
EVENTS_MAX_AGE_S = 1800
EVENTS_MAX = 5


def _num(v, lo=0, hi=10**9):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v) if lo <= v <= hi else None


def _name(v):
    if not isinstance(v, str):
        return None
    v = " ".join(v.upper().split())
    return v if NAME.match(v) else None


def _read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _tail_lines(bridge: Path):
    p = bridge / "events.log"
    try:
        with open(p, "rb") as f:
            f.seek(max(0, p.stat().st_size - 3_000_000))
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def _game_text(v):
    """Texte lu à l'écran du jeu -> libellé court en majuscules, ou None."""
    if not isinstance(v, str):
        return None
    v = " ".join(re.sub(r"[^A-Z0-9 '\-]", " ", v.upper()).split())[:40].strip()
    return v if v and NAME.match(v) else None


def event_label(t, d):
    if t == "NPC_TALK":
        delta, npc = _num(d.get("delta"), 1, 10**7), _name(d.get("npc"))
        if d.get("ok") is True and delta and npc:
            return f"quête rendue à {npc}, +" + f"{delta:,}".replace(",", ".") + " pièces"
        return None
    if t == "UNLOCK":
        w = _game_text(d.get("text"))
        return f"déblocage : {w}" if w else "nouvelle fonction débloquée"
    if t == "NEW_SKILL":
        w = _game_text(d.get("text"))
        return f"nouvelle compétence : {w}" if w else "nouvelle compétence débloquée"
    if t == "NEW_ITEM":
        w = _game_text(d.get("item"))
        return f"objet rare trouvé : {w}" if w and not COMMON_ITEMS.search(w) else None
    return None


def recent_events(lines, now=None):
    """Derniers exploits (moins de 30 min), libellés construits ici : aucun texte libre du journal."""
    now = now or time.time()
    out = []
    for line in lines[-5000:]:
        if not any(f'"{t}"' in line for t in EVENT_TYPES):
            continue
        try:
            ev = json.loads(line)
            ts = str(ev.get("ts", ""))[:25]
            age = now - datetime.fromisoformat(ts).timestamp()
        except (ValueError, AttributeError):
            continue
        t = ev.get("type")
        if t not in EVENT_TYPES or not isinstance(ev.get("data"), dict) or not (0 <= age <= EVENTS_MAX_AGE_S):
            continue
        label = event_label(t, ev["data"])
        if label:
            out.append({"id": f"{ts}|{t}", "ts": ts, "type": t, "label": label})
    return out[-EVENTS_MAX:]


def money_start_today(lines, today: str):
    """Argent avant le premier gain du jour (premier MONEY du jour : money - delta)."""
    for line in lines:
        if f'"{today}' not in line or '"MONEY"' not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "MONEY" and str(ev.get("ts", "")).startswith(today):
            d = ev.get("data") or {}
            m, delta = _num(d.get("money")), _num(d.get("delta"), -10**9, 10**9)
            if m is not None:
                return m - (delta or 0)
    return None


def build(bridge: Path):
    st = _read_json(bridge / "status.json") or {}
    today = time.strftime("%Y-%m-%d")
    money = _num(st.get("money"))
    lines = _tail_lines(bridge)
    start = money_start_today(lines, today)
    avg = st.get("cycle_avg_last10") if isinstance(st.get("cycle_avg_last10"), dict) else {}
    out = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "status_ts": str(st.get("ts", ""))[:25] or None,
        "money": money,
        "money_today": (money - start) if money is not None and start is not None and money >= start else None,
        "activity": "en pause" if st.get("paused") else STATES.get(str(st.get("state")), None),
        "place": PLACES.get(str(st.get("location_guess")), None),
        "crystals_per_hour": _num(avg.get("units_per_h"), 0, 100_000),
        "cycles_since_start": _num(st.get("cycle_count"), 0, 10**6),
    }
    q = st.get("quest") if isinstance(st.get("quest"), dict) else None
    if q:
        out["routine"] = {"field": _name(q.get("field")), "bags_done": _num(q.get("done"), 0, 1000),
                          "bags_total": _num(q.get("n"), 0, 1000)}
    pr = _read_json(bridge / "progress.json") or {}
    gq = pr.get("quest") if isinstance(pr.get("quest"), dict) else None
    if gq and _name(gq.get("name")):
        out["quest"] = {"name": _name(gq.get("name")), "giver": _name(gq.get("giver")),
                        "done": _num(gq.get("done"), 0, 10**6), "goal": _num(gq.get("goal"), 0, 10**6)}
    skills = pr.get("skills") if isinstance(pr.get("skills"), list) else []
    skills = [s for s in (_name(x) for x in skills[:20]) if s]
    if skills:
        out["skills"] = skills
    if _name(pr.get("last_skill")):
        out["last_skill"] = _name(pr.get("last_skill"))
    done = pr.get("quests_done") if isinstance(pr.get("quests_done"), list) else []
    done = [s for s in (_name(x) for x in done[-30:]) if s]
    if done:
        out["quests_done"] = len(done)
        out["last_quest_done"] = done[-1]
    events = recent_events(lines)
    if events:
        out["events"] = events
    return {k: v for k, v in out.items() if v is not None}


def write(bridge: Path):
    data = build(bridge)
    tmp, dst = CTX / ".summary.json.tmp", CTX / "summary.json"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, dst)
    return data


async def loop(bridge: Path, every_s=30):
    while True:
        try:
            if os.access(CTX, os.W_OK):
                await asyncio.to_thread(write, bridge)
        except Exception as e:  # noqa: BLE001  la boucle ne doit jamais s'arrêter
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} web résumé chat : erreur {type(e).__name__}", flush=True)
        await asyncio.sleep(every_s)
