"""Joueurs en ligne : /bridge/players_online.json, écrit par la session jeu (lecture seule ici).

Format écrit par la session jeu (vu le 2026-12-18) : {"ts", "room": 2, "you": notre id ou pseudo | null,
"players": [{"id", "name", ...}], "live": true|false}. Aussi acceptés : "server" en texte, "me" par joueur, ou une
simple liste de pseudos. "live": false = liste non tenue à jour (bot déconnecté) : traitée comme périmée. Les pseudos sont revalidés (lettres, chiffres, _ - .,
24 caractères au plus ; le reste est écarté, jamais retouché). Fichier de plus de 2 min : bot arrêté, liste périmée.

Deux usages :
- l'onglet Chat du jeu affiche la liste (SSE « online ») ;
- une copie validée est relayée dans /chat_ctx/online.json pour deepvale-chat, qui ne monte pas /bridge. L'agent ne
  s'en sert que pour savoir si l'autre bot Claude est là ; la liste n'est jamais donnée au modèle.
"""
import asyncio
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

PSEUDO = re.compile(r"^[A-Za-z0-9_.\-]{1,24}$")
SERVER = re.compile(r"^[A-Z0-9 ]{1,20}$")
STALE_S = 120
MAX_PLAYERS = 64


def _ts(v):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def normalize(pr, now=None):
    now = time.time() if now is None else now
    if not isinstance(pr, dict) or not isinstance(pr.get("players"), list):
        return {"available": False}
    players = []
    you = pr.get("you")
    for p in pr["players"][:MAX_PLAYERS]:
        if isinstance(p, dict):
            name = p.get("name")
            me = bool(p.get("me")) or (you is not None and (p.get("id") == you or name == you))
        else:
            name, me = p, False
        if isinstance(name, str) and PSEUDO.match(name.strip()) and not any(x["name"] == name.strip() for x in players):
            players.append({"name": name.strip(), "me": me})
    t = _ts(pr.get("ts"))
    age = int(now - t) if t else None
    srv = str(pr.get("server") or "").upper().strip()
    room = pr.get("room")
    if not srv and isinstance(room, int) and not isinstance(room, bool) and 0 < room < 100:
        srv = f"SERVER {room}"
    return {"available": True, "ts": str(pr.get("ts"))[:25] if t else None, "age_s": age,
            "stale": age is None or age > STALE_S or pr.get("live") is False,
            "server": srv if SERVER.match(srv) else None,
            "players": players, "count": len(players)}


def load(bridge: Path, now=None):
    try:
        with open(bridge / "players_online.json", encoding="utf-8") as f:
            return normalize(json.load(f), now)
    except (OSError, ValueError):
        return {"available": False}


def signature(bridge: Path):
    try:
        return (bridge / "players_online.json").stat().st_mtime_ns
    except OSError:
        return None


def relay(bridge: Path, ctx: Path):
    """Copie validée pour l'agent de chat (même contenu que l'interface)."""
    data = load(bridge)
    tmp, dst = ctx / ".online.json.tmp", ctx / "online.json"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, dst)
    return data


async def loop(bridge: Path, ctx: Path, every_s=5):
    last = "∅"
    while True:
        try:
            sig = signature(bridge)
            if os.access(ctx, os.W_OK) and (sig != last or not (ctx / "online.json").exists()):
                await asyncio.to_thread(relay, bridge, ctx)
                last = sig
        except Exception as e:  # noqa: BLE001  la boucle ne doit jamais s'arrêter
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} web joueurs en ligne : erreur {type(e).__name__}", flush=True)
        await asyncio.sleep(every_s)
