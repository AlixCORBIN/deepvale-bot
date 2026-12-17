"""Écritures de l'interface : commandes au bot (cmd.txt), STOP et coupure du brain (control/).

Seules les commandes de la liste blanche passent, avec des arguments validés. Les chemins écrits sont fixes.
"""
import fcntl
import json
import os
import secrets
import time
import unicodedata
from collections import deque

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()
CTX = {}            # bridge, destinations : posés par main.py

CHAT_MAX = 80          # le chat du jeu coupe à 80 caractères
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
    """Texte du chat : une ligne, imprimable, sans « # » (le bot coupe les commentaires), 80 caractères au plus (au-delà, le jeu coupe)."""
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


OPCHAT_DIR = os.environ.get("OPCHAT_DIR", "/opchat")


DUP_WINDOW_S = 600


def _same(a, b):
    return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())


def recent_duplicate(text, window=DUP_WINDOW_S):
    """Même texte déjà déposé dans /opchat il y a moins de 10 min (envoyé ou encore en file) -> son id, sinon None."""
    try:
        names = [n for n in os.listdir(OPCHAT_DIR) if n.endswith(".json") and not n.startswith(".")]
    except OSError:
        return None
    limit = time.time() - window
    for n in names:
        p = os.path.join(OPCHAT_DIR, n)
        try:
            if os.path.getmtime(p) < limit:
                continue
            with open(p, encoding="utf-8") as f:
                if _same(json.load(f).get("text", ""), text):
                    return n[:-5]
        except (OSError, ValueError, AttributeError):
            continue
    return None


def write_opchat(text):
    """Chat de l'opérateur : un fichier JSON par message dans /opchat (monté en écriture ici seulement).
    Le bot l'envoie via guardd (filtre de sortie, 1 message / 20 s, 30 / h). cmd.txt refuse « chat ».
    Un texte identique déjà déposé depuis moins de 10 min est refusé : le jeu peut mettre plus d'une minute à
    taper un message en file, et un second envoi le doublerait."""
    dup = recent_duplicate(text)
    if dup:
        raise HTTPException(409, f"Message identique déjà déposé ({dup[9:11]}:{dup[11:13]}:{dup[13:15]}), "
                                 "peut-être encore en file : il partira une seule fois.")
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    mid = time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)
    d = OPCHAT_DIR
    tmp, dst = os.path.join(d, f".{mid}.tmp"), os.path.join(d, f"{mid}.json")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"id": mid, "ts": ts, "text": text}, f, ensure_ascii=False)
        os.replace(tmp, dst)
    except OSError:
        raise HTTPException(503, "Le dossier opchat/ n'est pas accessible en écriture.")
    audit(f"opchat {mid} {text}")
    return mid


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
    if c.op == "chat":
        mid = write_opchat(line[len("chat "):])
        return {"ok": True, "line": line, "opchat_id": mid}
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



# ---------------------------------------------------------------- messages de l'opérateur (canal de confiance)
MSG_MAX = 4000
NOTES_MAX = 64_000


class Message(BaseModel):
    text: str = Field(max_length=MSG_MAX + 1000)


class Notes(BaseModel):
    text: str = Field(max_length=NOTES_MAX + 1000)
    # Date de modification en nanosecondes, transmise en TEXTE : un entier de 19 chiffres perd ses derniers
    # chiffres dans un nombre JavaScript (précision de 2^53), d'où un conflit (409) à chaque enregistrement.
    base_mtime: str | int | None = Field(None, union_mode="left_to_right")


@router.post("/api/messages")
def message(m: Message):
    rate_limit()
    text = m.text.replace("\r\n", "\n").strip()
    if not text:
        raise HTTPException(422, "Message vide.")
    if len(text) > MSG_MAX:
        raise HTTPException(422, f"Message trop long. Maximum : {MSG_MAX} caractères.")
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
        raise HTTPException(422, "Caractères de contrôle refusés.")
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    mid = time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)
    d = CTX["bridge"] / "inbox"
    tmp, dst = d / f".{mid}.tmp", d / f"{mid}.json"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"id": mid, "ts": ts, "from": "operator", "type": "OPERATOR_MESSAGE", "text": text},
                      f, ensure_ascii=False)
        tmp.replace(dst)      # le watcher ne voit jamais un fichier à moitié écrit
    except OSError:
        raise HTTPException(503, "inbox/ n'est pas accessible en écriture.")
    audit(f"message {mid} ({len(text)} caractères)")
    return {"ok": True, "id": mid, "ts": ts}


def _notes_path():
    return CTX["bridge"] / "operator_notes.md"


def _notes_readonly_reason(p):
    """Pourquoi operator_notes.md n'est pas modifiable ici. Cas vu le 2026-12-17 : le fichier remplacé sur l'hôte
    (écriture dans un fichier temporaire puis renommage) fait disparaître son montage en écriture dans ce conteneur ;
    on voit alors la copie de /bridge, en lecture seule."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            mounted = any(line.split()[4] == str(p) for line in f if len(line.split()) > 4)
    except OSError:
        mounted = True
    if not mounted:
        return ("le fichier a été remplacé sur l'hôte et son montage en écriture a disparu : recréer deepvale-web "
                "(et l'éditer sur place à l'avenir)")
    return "fichier en lecture seule pour l'interface (montage ou droits)"


@router.get("/api/notes")
def notes_get():
    p = _notes_path()
    try:
        w = os.access(p, os.W_OK)
        return {"text": p.read_text(encoding="utf-8", errors="replace")[:NOTES_MAX * 2],
                "mtime": str(p.stat().st_mtime_ns), "writable": w,
                "readonly_reason": None if w else _notes_readonly_reason(p)}
    except OSError:
        raise HTTPException(404, "operator_notes.md absent.")


@router.put("/api/notes")
def notes_put(n: Notes):
    rate_limit()
    text = n.text.replace("\r\n", "\n")
    if len(text) > NOTES_MAX:
        raise HTTPException(422, f"Notes trop longues. Maximum : {NOTES_MAX} caractères.")
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
        raise HTTPException(422, "Caractères de contrôle refusés.")
    p = _notes_path()
    try:
        with open(p, "r+", encoding="utf-8") as f:   # sur place : le fichier est monté seul
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                if n.base_mtime is not None and str(os.fstat(f.fileno()).st_mtime_ns) != str(n.base_mtime):
                    raise HTTPException(409, "Les notes ont changé depuis l'ouverture. Recharger puis refaire la modification.")
                f.seek(0)
                f.write(text if text.endswith("\n") or not text else text + "\n")
                f.truncate()
                f.flush()
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
        mt = str(p.stat().st_mtime_ns)
    except OSError:
        raise HTTPException(503, f"operator_notes.md n'est pas accessible en écriture : {_notes_readonly_reason(p)}.")
    audit(f"operator_notes.md enregistré ({len(text)} caractères)")
    return {"ok": True, "mtime": mt}
