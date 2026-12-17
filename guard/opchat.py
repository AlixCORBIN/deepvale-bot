"""Chat de l'opérateur : seuls les messages écrits par l'interface web sont envoyés dans le chat du jeu.

Garde-fou (lecture seule pour le brain), exécuté par guardd (uid 1001).

Origine fiable : le dossier OPCHAT_DIR n'est monté en écriture QUE dans le conteneur de l'interface web
(derrière le SSO d'Alix). Il est monté en lecture seule dans le conteneur de jeu et jamais dans le brain.
Une ligne `chat ...` dans cmd.txt (que le brain peut écrire) reste refusée par le bot (`chat_disabled`).

Format : un fichier par message, `<horodatage>-<id>.json` = {"id": str, "ts": iso8601, "text": str},
écrit de façon atomique (fichier temporaire commençant par « . » puis renommage dans le dossier).

Règles : filtre de sortie (chat_filter), 1 message / 20 s, 30 / heure glissante, messages de plus de
MAX_AGE_S ignorés (le suivi des messages traités est en mémoire et dans /tmp : il ne survit pas à un
redémarrage du conteneur, l'âge maximal évite de renvoyer d'anciens messages).
"""
import json
import os
import time
from collections import deque
from datetime import datetime

import chat_filter

OPCHAT_DIR = "/opchat"
MIN_INTERVAL_S = 20
MAX_PER_HOUR = 30
MAX_AGE_S = 300
ID_MAX = 64
RETRY_S = 2          # chat fermé (menu, boutique, carte, DVM occupé) : nouvel essai toutes les 2 s
RETRY_MAX_S = 60     # puis abandon : CHAT_REFUSED reason=menu_open


class State:
    def __init__(self):
        self.done = set()           # noms de fichiers déjà traités (envoyés ou refusés)
        self.sent = deque()         # horodatages des envois (fenêtre d'une heure)
        self.first_try = {}         # nom -> premier essai refusé par la porte du chat (chatgate)
        self.next_try = 0
        # Au démarrage, les messages déjà trop vieux pour partir sont écartés sans événement (avant : un
        # CHAT_REFUSED « expired » par ancien fichier à chaque redémarrage du conteneur).
        try:
            now = time.time()
            for n in os.listdir(OPCHAT_DIR):
                if n.endswith(".json") and now - os.path.getmtime(os.path.join(OPCHAT_DIR, n)) > MAX_AGE_S:
                    self.done.add(n)
        except OSError:
            pass


def _age_s(msg, path):
    try:
        ts = datetime.fromisoformat(str(msg.get("ts", "")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        ts = os.path.getmtime(path)
    return time.time() - min(ts, os.path.getmtime(path))


def pending(state):
    """Messages en attente, du plus ancien au plus récent : [(nom, chemin)]."""
    try:
        names = sorted(n for n in os.listdir(OPCHAT_DIR)
                       if n.endswith(".json") and not n.startswith(".") and n not in state.done)
    except OSError:
        return []
    return [(n, os.path.join(OPCHAT_DIR, n)) for n in names]


def poll(state, secrets, extra, send):
    """Traite au plus un message. `send(text)` tape le message dans le jeu.
    Réponse : {"ok": True, "idle": True} | {"ok": True, "sent": {...}} | {"ok": False, "refused": {...}}
    | {"ok": True, "wait_s": n} (limite de rythme)."""
    items = pending(state)
    if not items:
        return {"ok": True, "idle": True}
    name, path = items[0]
    try:
        with open(path, encoding="utf-8") as f:
            msg = json.load(f)
        if not isinstance(msg, dict):
            raise ValueError
    except (OSError, ValueError):
        state.done.add(name)
        return {"ok": False, "refused": {"id": name[:ID_MAX], "reason": "unreadable"}}
    mid = str(msg.get("id") or name)[:ID_MAX]
    text = msg.get("text", "")
    if _age_s(msg, path) > MAX_AGE_S:
        state.done.add(name)
        return {"ok": False, "refused": {"id": mid, "reason": "expired"}}
    ok, reason = chat_filter.check(text, secrets, extra)
    if not ok:
        state.done.add(name)
        return {"ok": False, "refused": {"id": mid, "reason": reason}}
    now = time.time()
    while state.sent and now - state.sent[0] > 3600:
        state.sent.popleft()
    if len(state.sent) >= MAX_PER_HOUR:
        return {"ok": True, "wait_s": int(3600 - (now - state.sent[0])) + 1, "reason": "hour_limit"}
    if state.sent and now - state.sent[-1] < MIN_INTERVAL_S:
        return {"ok": True, "wait_s": int(MIN_INTERVAL_S - (now - state.sent[-1])) + 1, "reason": "interval"}
    if now < state.next_try:
        return {"ok": True, "wait_s": RETRY_S, "reason": "chat_closed"}
    r = send(text)
    if r in (None, True, "sent"):
        state.done.add(name)
        state.first_try.pop(name, None)
        state.sent.append(time.time())
        return {"ok": True, "sent": {"id": mid, "text": text}}
    # Chat pas ouvert : rien n'a été tapé. On garde le message et on réessaie, 60 s au plus.
    first = state.first_try.setdefault(name, now)
    if now - first >= RETRY_MAX_S:
        state.done.add(name)
        state.first_try.pop(name, None)
        return {"ok": False, "refused": {"id": mid, "reason": "menu_open", "detail": str(r)[:20]}}
    state.next_try = now + RETRY_S
    return {"ok": True, "wait_s": RETRY_S, "reason": str(r)[:20]}
