"""Écritures de l'interface : commandes au bot (cmd.txt), STOP et coupure du brain (control/).

Seules les commandes de la liste blanche passent, avec des arguments validés. Les chemins écrits sont fixes.
"""
import fcntl
import time
import unicodedata
from collections import deque

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()
CTX = {}            # bridge, destinations : posés par main.py

CHAT_MAX = 120
_recent = deque(maxlen=30)


def audit(what):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} web {what}", flush=True)


def rate_limit(n=20, window=10.0):
    now = time.monotonic()
    while _recent and now - _recent[0] > window:
        _recent.popleft()
    if len(_recent) >= n:
        raise HTTPException(429, "Trop de commandes d'affilée. Attendre quelques secondes.")
    _recent.append(now)


def clean_chat(text):
    """Texte du chat : une ligne, imprimable, sans « # » (le bot coupe les commentaires), 120 caractères au plus."""
    if not isinstance(text, str):
        raise HTTPException(422, "Texte attendu.")
    text = " ".join(text.split())
    if not text:
        raise HTTPException(422, "Message vide.")
    if len(text) > CHAT_MAX:
        raise HTTPException(422, f"Message trop long. Maximum : {CHAT_MAX} caractères.")
    if "#" in text:
        raise HTTPException(422, "Le caractère # n'est pas accepté (le bot le prend pour un commentaire).")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise HTTPException(422, "Caractères de contrôle refusés.")
    return text


def build_line(op, arg):
    if op in ("pause", "resume", "reload"):
        if arg not in (None, ""):
            raise HTTPException(422, f"« {op} » ne prend pas d'argument.")
        return op
    if op == "move_to":
        dests = CTX["destinations"]()
        if not isinstance(arg, str) or arg not in dests:
            raise HTTPException(422, "Destination inconnue du bot.")
        return f"move_to {arg}"
    if op == "chat":
        return f"chat {clean_chat(arg)}"
    raise HTTPException(422, "Commande hors de la liste blanche.")


def append_cmd(line):
    if "\n" in line or "\r" in line or len(line) > 200:
        raise HTTPException(422, "Commande invalide.")
    p = CTX["bridge"] / "cmd.txt"
    try:
        with open(p, "a", encoding="utf-8") as f:     # jamais de renommage : cmd.txt est monté seul
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                f.write(line + "\n")
                f.flush()
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        raise HTTPException(503, "cmd.txt n'est pas accessible en écriture.")
    audit(f"cmd {line}")


def set_flag(name, on):
    ctl = CTX["bridge"] / "control"
    p = ctl / name
    try:
        if on:
            with open(p, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + " interface web\n")
        else:
            p.unlink(missing_ok=True)
    except OSError:
        raise HTTPException(503, "Le dossier control/ n'est pas accessible en écriture.")
    audit(f"{name} {'posé' if on else 'retiré'}")


class Cmd(BaseModel):
    op: str = Field(max_length=20)
    arg: str | None = Field(default=None, max_length=400)


class Toggle(BaseModel):
    on: bool


@router.post("/api/cmd")
def cmd(c: Cmd):
    rate_limit()
    line = build_line(c.op, c.arg)
    append_cmd(line)
    return {"ok": True, "line": line}


@router.post("/api/stop")
def stop(t: Toggle):
    rate_limit()
    set_flag("STOP", t.on)
    if t.on:
        append_cmd("pause")     # effet immédiat même si le bot ne lit pas encore control/STOP
    host = (CTX["bridge"] / "STOP").exists()
    return {"ok": True, "stop": t.on or host, "stop_host": host}


@router.post("/api/brain")
def brain(t: Toggle):
    rate_limit()
    set_flag("BRAIN_OFF", t.on)
    return {"ok": True, "brain_off": t.on or (CTX["bridge"] / "BRAIN_OFF").exists()}

