"""Agent de chat (deepvale-chat) : ses propositions de réponse, la décision d'Alix, le mode automatique.

- deepvale-chat écrit ses propositions dans /chat_out/drafts/<id>.json (monté ici en lecture seule).
- L'interface écrit les décisions dans /chat_ctl/decisions/<id>.json et l'interrupteur du mode automatique
  /chat_ctl/AUTO. deepvale-chat ne monte pas /chat_ctl : il ne peut ni valider ses propositions, ni s'activer seul.
- Envoyer = écrire le texte dans /opchat (canal de l'opérateur), comme un message tapé par Alix : guardd applique
  ensuite le filtre de sortie et ses limites (1 message / 20 s, 30 / h, 5 min au plus).
- Mode automatique : la tâche `auto_loop` transfère les propositions récentes (moins de AUTO_MAX_AGE_S),
  sans blocage ni signalement, créées après l'activation. Un message signalé attend toujours Alix.

Mémoire de l'agent (/chat_memory, écrit par deepvale-chat, monté ici en lecture seule) : players.json et notes.md,
montrés tels quels dans l'onglet Chat du jeu. L'interface ne les modifie jamais.

« Répondre » (onglet Chat du jeu) : l'interface vérifie que le message est dans le journal du bot (événement CHAT
de moins de 30 min), puis dépose une demande dans /chat_ctx/requests/ (deepvale-chat la monte en lecture seule ;
seul ce conteneur l'écrit, comme /opchat). La consigne facultative (100 caractères) n'est lue que par l'agent.
La réponse produite part sans clic (ask_tick), même hors mode automatique, sauf si elle est bloquée ou signalée.

Consigne opérateur (onglet Chat du jeu) : texte de 300 caractères au plus, portée « claude » (l'autre bot Claude) ou
« all », écrit dans /chat_ctx/directive.json (seul ce conteneur l'écrit ; deepvale-chat le lit). L'agent l'ajoute au
contexte de ses prochains messages ; elle ne lève aucune règle (filtre, lignes rouges, limites, anti-boucle). Jamais
montrée aux joueurs. Si l'autre bot Claude est en ligne, l'agent ouvre la discussion tout de suite.

Le texte des propositions, des messages auxquels elles répondent et de la mémoire vient du jeu ou du modèle :
donnée non fiable, affichée par textContent uniquement.
"""
import asyncio
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import actions

router = APIRouter()
OUT = Path(os.environ.get("CHAT_OUT_DIR", "/chat_out"))
CTL = Path(os.environ.get("CHAT_CTL_DIR", "/chat_ctl"))
MEM = Path(os.environ.get("CHAT_MEMORY_DIR", "/chat_memory"))
MEM_PLAYERS_MAX = 80
TONES = ("sympa", "troll", "hostile", "neutre")
KINDS = ("reply", "ambient", "greet", "announce", "event", "catchup", "asked", "bot_open")
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,59}$")
ASK_MSG_MAX_AGE_S = 30 * 60   # on ne demande une réponse qu'à un message de moins de 30 min
ASK_SEND_MAX_AGE_S = 120      # la réponse produite part si elle a moins de 2 min
HINT_MAX = 100
DIRECTIVE_MAX = 300
EVENTS_SCAN_BYTES = 4_000_000
NOTE_LINE = re.compile(r"^- (\d{4}-\d\d-\d\d \d\d:\d\d) \| ([^|]{1,40}) \| (.+)$")
DRAFT_ID = re.compile(r"^\d{8}T\d{6}-[0-9a-f]{6}$")
SEND_MAX_AGE_S = 300          # au-delà, une proposition est périmée (opchat l'ignorerait de toute façon)
AUTO_MAX_AGE_S = 60           # le mode automatique ne transfère que des propositions fraîches
LIST_MAX = 40


def _read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _age_s(ts):
    try:
        return time.time() - datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def auto_on():
    return (CTL / "AUTO").exists()


def auto_since():
    try:
        return (CTL / "AUTO").stat().st_mtime
    except OSError:
        return None


def decision(did):
    return _read_json(CTL / "decisions" / f"{did}.json")


def load_draft(did):
    if not DRAFT_ID.match(did or ""):
        raise HTTPException(422, "Identifiant de proposition invalide.")
    d = _read_json(OUT / "drafts" / f"{did}.json")
    if d is None or d.get("id") != did:
        raise HTTPException(404, "Proposition introuvable.")
    return d


def status_of(d, dec):
    if dec:
        return dec.get("action", "decided")
    if d.get("blocked"):
        return "blocked"
    if not d.get("text"):
        return "empty"
    age = _age_s(d.get("ts"))
    if age is None or age > SEND_MAX_AGE_S:
        return "expired"
    return "pending"


def _s(v, n):
    return str(v if v is not None else "")[:n]


def _num01(v):
    return round(float(v), 3) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else None


def _draw(v):
    if not isinstance(v, dict):
        return None
    return {"roll": _num01(v.get("roll")), "p": _num01(v.get("p"))}


def greet_draws(st):
    out = []
    for d in (st.get("greet_draws") or [])[-10:]:
        if isinstance(d, dict):
            out.append({"ts": _s(d.get("ts"), 40), "player": _s(d.get("player"), 40), "roll": _num01(d.get("roll")),
                        "p": _num01(d.get("p")), "result": _s(d.get("result"), 40) or None,
                        "outcome": _s(d.get("outcome"), 80) or None})
    return out


def drafts():
    try:
        names = sorted(n for n in os.listdir(OUT / "drafts") if n.endswith(".json") and not n.startswith("."))
    except OSError:
        return []
    out = []
    for n in names[-LIST_MAX:]:
        d = _read_json(OUT / "drafts" / n)
        if not d or not DRAFT_ID.match(str(d.get("id", ""))) or n != f"{d['id']}.json":
            continue
        dec = decision(d["id"])
        rt = d.get("reply_to") if isinstance(d.get("reply_to"), dict) else {}
        out.append({
            "id": d["id"], "ts": _s(d.get("ts"), 40), "text": _s(d.get("text"), 300),
            "reply_to": {"ts": _s(rt.get("ts"), 40), "from": _s(rt.get("from"), 40), "text": _s(rt.get("text"), 300)},
            "flag": _s(d.get("flag"), 20) or None, "blocked": _s(d.get("blocked"), 40) or None,
            "other_bot": bool(d.get("other_bot")), "status": status_of(d, dec),
            "kind": d.get("kind") if d.get("kind") in KINDS else "reply", "cut": bool(d.get("cut")),
            "draw": _draw(d.get("draw")),
            "hint": _s(d.get("hint"), HINT_MAX) or None,
            "model": d.get("model") if isinstance(d.get("model"), str) and MODEL_RE.match(d["model"]) else None, "refusal": _s(d.get("refusal"), 200) or None,
            "bot_kind": d.get("bot_kind") if d.get("bot_kind") in ("claude", "rival") else None,
            "decided_at": _s((dec or {}).get("ts"), 40) or None, "opchat_id": _s((dec or {}).get("opchat_id"), 64) or None,
            "error": _s((dec or {}).get("error"), 200) or None,
        })
    return out


def memory_view():
    """Mémoire de l'agent, champs connus seulement, textes tronqués."""
    pdoc = _read_json(MEM / "players.json") or {}
    players = []
    for p in (pdoc.get("players") or {}).values() if isinstance(pdoc.get("players"), dict) else []:
        if not isinstance(p, dict):
            continue
        topics = p.get("topics") if isinstance(p.get("topics"), dict) else {}
        top = sorted(((str(k)[:20], v) for k, v in topics.items() if isinstance(v, int)), key=lambda kv: -kv[1])
        players.append({
            "name": _s(p.get("name"), 40), "last_seen": _s(p.get("last_seen"), 40) or None,
            "first_seen": _s(p.get("first_seen"), 40) or None,
            "messages": p.get("messages") if isinstance(p.get("messages"), int) else 0,
            "tone": p.get("tone") if p.get("tone") in TONES else None,
            "topics": [{"name": k, "n": v} for k, v in top[:6]],
            "recent": [{"ts": _s(r.get("ts"), 40), "who": "moi" if r.get("who") == "moi" else "lui",
                        "text": _s(r.get("text"), 220)} for r in (p.get("recent") or [])[-10:] if isinstance(r, dict)],
            "jokes": [{"ts": _s(j.get("ts"), 40), "text": _s(j.get("text"), 220), "sent": bool(j.get("sent"))}
                      for j in (p.get("jokes") or [])[-30:] if isinstance(j, dict)],
        })
    players.sort(key=lambda p: p["last_seen"] or "", reverse=True)
    old, notes, section = [], [], None
    try:
        with open(MEM / "notes.md", encoding="utf-8") as f:
            for raw in f.read(64_000).splitlines():
                if raw.startswith("## "):
                    section = "old" if "anciennes" in raw.lower() else "notes"
                elif section == "notes" and (m := NOTE_LINE.match(raw)):
                    notes.append({"ts": m.group(1), "who": m.group(2).strip()[:40], "text": m.group(3)[:200]})
                elif section == "old" and raw.startswith("- "):
                    old.append(raw[2:202])
    except OSError:
        pass
    return {"available": MEM.is_dir(), "players": players[:MEM_PLAYERS_MAX], "players_total": len(players),
            "old": old[:10], "notes": notes[-60:]}


def agent_state():
    st = _read_json(OUT / "state.json") or {}
    keep = ("ts", "running", "disabled", "model", "pseudo_set", "other_bots", "proposals_1h", "calls_1h",
            "limits", "last_call", "last_error", "memory", "last_memory", "ambient_calls_1h", "last_skip", "pseudo", "model_claude_bot", "other_bot_names", "claude_online",
            "asks_pending", "directive_id", "directive_applied")
    return {
        "agent": {k: st.get(k) for k in keep} if st else None,
        "greet": {"p": _num01(st.get("greet_p")), "draws": greet_draws(st)} if st else None,
        "agent_age_s": _age_s(st.get("ts")) if st else None,
        "auto": auto_on(), "auto_since": auto_since(),
        "writable": os.access(CTL, os.W_OK) and os.access(CTL / "decisions", os.W_OK),
        "drafts": drafts(),
        "memory": memory_view(),
        "directive": directive_view(),
        "directive_writable": os.access(_ctx_dir(), os.W_OK),
    }


def directive_view():
    d = _read_json(_ctx_dir() / "directive.json")
    if not isinstance(d, dict) or not isinstance(d.get("text"), str):
        return None
    return {"id": _s(d.get("id"), 40), "text": _s(d.get("text"), DIRECTIVE_MAX),
            "scope": d.get("scope") if d.get("scope") in ("claude", "all") else None,
            "set_at": _s(d.get("set_at"), 30)}


def signature():
    def m(p):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return None
    return (m(OUT / "drafts"), m(OUT / "state.json"), m(CTL / "decisions"), m(CTL / "AUTO"),
            m(MEM / "players.json"), m(MEM / "notes.md"), m(_ctx_dir() / "directive.json"))


def _claim(did, action):
    """Écrit la décision en création exclusive : une proposition ne part jamais deux fois."""
    p = CTL / "decisions" / f"{did}.json"
    rec = {"id": did, "action": action, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise HTTPException(409, "Cette proposition a déjà été traitée.")
    except OSError:
        raise HTTPException(503, "chat_ctl/ n'est pas accessible en écriture.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    return p, rec


def _update(p, rec):
    tmp = p.with_name(f".{p.name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    os.replace(tmp, p)


def send_draft(d, action):
    text = actions.clean_chat(d.get("text"))
    p, rec = _claim(d["id"], action)
    try:
        rec["opchat_id"] = actions.write_opchat(text)
    except HTTPException as e:
        rec.update(action="failed", error=str(e.detail))
        _update(p, rec)
        raise
    _update(p, rec)
    return rec


class DraftAction(BaseModel):
    id: str = Field(max_length=40)
    action: str = Field(max_length=10)


class Toggle(BaseModel):
    on: bool


@router.get("/api/chat/agent")
def get_agent():
    return agent_state()


@router.post("/api/chat/draft")
def draft_action(a: DraftAction):
    actions.rate_limit()
    d = load_draft(a.id)
    if decision(a.id):
        raise HTTPException(409, "Cette proposition a déjà été traitée.")
    if a.action == "ignore":
        _claim(a.id, "ignored")
        actions.audit(f"chat agent {a.id} ignorée")
        return {"ok": True, "status": "ignored"}
    if a.action != "send":
        raise HTTPException(422, "Action inconnue.")
    if d.get("blocked"):
        raise HTTPException(422, f"Proposition bloquée par l'agent ({d['blocked']}).")
    age = _age_s(d.get("ts"))
    if age is None or age > SEND_MAX_AGE_S:
        raise HTTPException(422, "Proposition périmée (plus de 5 minutes) : le jeu l'ignorerait.")
    rec = send_draft(d, "sent")
    actions.audit(f"chat agent {a.id} envoyée -> opchat {rec['opchat_id']}")
    return {"ok": True, "status": "sent", "opchat_id": rec["opchat_id"]}


@router.post("/api/chat/auto")
def set_auto(t: Toggle):
    actions.rate_limit()
    p = CTL / "AUTO"
    try:
        if t.on:
            with open(p, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + " interface web\n")
        else:
            p.unlink(missing_ok=True)
    except OSError:
        raise HTTPException(503, "chat_ctl/ n'est pas accessible en écriture.")
    actions.audit(f"chat agent mode automatique {'activé' if t.on else 'coupé'}")
    return {"ok": True, "auto": auto_on()}


def auto_tick():
    """Un passage du mode automatique. Renvoie les identifiants transférés."""
    since = auto_since()
    if since is None:
        return []
    done = []
    for d in drafts():
        if d["status"] != "pending" or d["flag"] or d["blocked"]:
            continue
        age = _age_s(d["ts"])
        created = time.time() - age if age is not None else None
        if age is None or age > AUTO_MAX_AGE_S or created < since - 1:
            continue
        try:
            rec = send_draft(load_draft(d["id"]), "auto_sent")
            actions.audit(f"chat agent {d['id']} envoyée (mode automatique) -> opchat {rec['opchat_id']}")
            done.append(d["id"])
        except HTTPException as e:
            actions.audit(f"chat agent {d['id']} non envoyée (mode automatique) : {e.detail}")
    return done


def _ctx_dir():
    from . import chatctx
    return chatctx.CTX


def find_chat(ts, frm, text):
    """L'événement CHAT exact (heure, auteur, texte) dans le journal du bot, ou None."""
    p = Path(actions.CTX.get("bridge") or "/bridge") / "events.log"
    try:
        with open(p, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - EVENTS_SCAN_BYTES))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if '"CHAT"' not in line:
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        d = e.get("data") if isinstance(e, dict) else None
        if e.get("type") == "CHAT" and isinstance(d, dict) and e.get("ts") == ts and d.get("from") == frm \
                and d.get("text") == text:
            return e
    return None


class Ask(BaseModel):
    ts: str = Field(max_length=40)
    sender: str = Field(alias="from", max_length=40)
    text: str = Field(max_length=300)
    hint: str = Field("", max_length=HINT_MAX)


@router.post("/api/chat/ask")
def ask_reply(a: Ask):
    """« Répondre » : demande à l'agent une réponse à ce message (jamais RIEN, sauf ligne rouge motivée)."""
    actions.rate_limit()
    hint = " ".join(a.hint.split())
    if any(not ch.isprintable() for ch in hint):
        raise HTTPException(422, "Caractères de contrôle refusés dans la consigne.")
    if not a.sender.strip():
        raise HTTPException(422, "Annonce du jeu : pas de réponse sur demande.")
    if find_chat(a.ts, a.sender, a.text) is None:
        raise HTTPException(404, "Message introuvable dans le journal du bot.")
    age = _age_s(a.ts)
    if age is None or age > ASK_MSG_MAX_AGE_S:
        raise HTTPException(422, "Message de plus de 30 minutes : trop tard pour y répondre.")
    st = _read_json(OUT / "state.json") or {}
    me = str(st.get("pseudo") or "")
    if me and a.sender.strip().upper() == me.upper():
        raise HTTPException(422, "C'est un message du bot lui-même.")
    d = _ctx_dir() / "requests"
    aid = time.strftime("ask-%Y%m%dT%H%M%S-") + os.urandom(3).hex()
    rec = {"id": aid, "ts": a.ts, "from": a.sender, "text": a.text, "hint": hint,
           "asked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        d.mkdir(exist_ok=True)
        tmp = d / f".{aid}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, d / f"{aid}.json")
    except OSError:
        raise HTTPException(503, "chat_ctx/ n'est pas accessible en écriture.")
    actions.audit(f"chat agent réponse demandée {aid} à {a.sender!r}{' avec consigne' if hint else ''}")
    return {"ok": True, "id": aid}


class Directive(BaseModel):
    text: str = Field("", max_length=DIRECTIVE_MAX)
    scope: str = Field("claude", pattern="^(claude|all)$")


@router.post("/api/chat/directive")
def set_directive(d: Directive):
    """Consigne opérateur pour les prochains messages de l'agent ; texte vide = consigne retirée."""
    actions.rate_limit()
    text = " ".join(d.text.split())
    if any(not ch.isprintable() for ch in text):
        raise HTTPException(422, "Caractères de contrôle refusés dans la consigne.")
    p = _ctx_dir() / "directive.json"
    try:
        if not text:
            p.unlink(missing_ok=True)
            actions.audit("chat agent consigne retirée")
            return {"ok": True, "directive": None}
        rec = {"id": time.strftime("dir-%Y%m%dT%H%M%S-") + os.urandom(3).hex(), "text": text, "scope": d.scope,
               "set_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        tmp = p.with_name(".directive.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, p)
    except OSError:
        raise HTTPException(503, "chat_ctx/ n'est pas accessible en écriture.")
    actions.audit(f"chat agent consigne {rec['id']} ({d.scope}, {len(text)} caractères)")
    return {"ok": True, "directive": rec}


def ask_tick():
    """Les réponses demandées partent sans clic (filtre et limites de guardd ensuite), hors mode automatique aussi.
    Une réponse signalée ou bloquée attend toujours Alix."""
    done = []
    for d in drafts():
        if d["kind"] != "asked" or d["status"] != "pending" or d["flag"] or d["blocked"] or not d["text"]:
            continue
        age = _age_s(d["ts"])
        if age is None or age > ASK_SEND_MAX_AGE_S:
            continue
        try:
            rec = send_draft(load_draft(d["id"]), "auto_sent")
            actions.audit(f"chat agent {d['id']} envoyée (réponse demandée) -> opchat {rec['opchat_id']}")
            done.append(d["id"])
        except HTTPException as e:
            actions.audit(f"chat agent {d['id']} non envoyée (réponse demandée) : {e.detail}")
    return done


async def auto_loop():
    while True:
        try:
            await asyncio.to_thread(ask_tick)
            if auto_on():
                await asyncio.to_thread(auto_tick)
        except Exception as e:  # noqa: BLE001  la boucle ne doit jamais s'arrêter
            actions.audit(f"chat agent mode automatique : erreur {type(e).__name__}")
        await asyncio.sleep(2)
