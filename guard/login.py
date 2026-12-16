"""Connexion automatique (exécutée par guardd, uid 1001). Garde-fou : lecture seule pour le brain.

Boîte noire : capture de l'écran (mss), template matching (OpenCV), souris et clavier (xdotool).
- 3 tentatives par heure au plus (une tentative = une saisie des identifiants).
- Les identifiants passent à xdotool par stdin (jamais en argument : /proc/<pid>/cmdline est lisible par tous).
- Pendant toute la saisie et jusqu'à la vérification, /tmp/guard/typing existe : aucune capture ne doit être
  écrite (bot, snap.sh, calibrate.py le respectent). Après un échec, les deux champs sont vidés.
- Rien de ce module ne journalise ni ne renvoie un identifiant.
Après un échec, c'est le bot qui se met en pause et émet LOGIN_REQUIRED.
"""
import os
import subprocess
import time

import cv2
import numpy as np

MAX_ATTEMPTS_PER_HOUR = 3
TYPING_FLAG = "/tmp/guard/typing"
TPL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
THRESHOLD = 0.85

# Positions en 1280x720 (calibrées le 2026-12-16 sur l'écran de connexion).
# Ne jamais cliquer « LOG OUT » (écran de choix du serveur, ~794,426).
NAME_FIELD = (640, 298)
PASS_FIELD = (640, 346)
LOGIN_BUTTON = (640, 424)

_templates = {}


class State:
    def __init__(self):
        self.attempts = []  # horodatages des tentatives (mémoire de guardd ; remis à zéro si le conteneur redémarre)

    def allowed(self):
        now = time.time()
        self.attempts = [t for t in self.attempts if now - t < 3600]
        return len(self.attempts) < MAX_ATTEMPTS_PER_HOUR


def _tpl(name):
    if name not in _templates:
        _templates[name] = cv2.imread(os.path.join(TPL_DIR, name + ".png"))
    return _templates[name]


def grab():
    import mss
    with mss.MSS() as m:
        return np.array(m.grab(m.monitors[1]))[:, :, :3].copy()


def score(img, name):
    res = cv2.matchTemplate(img, _tpl(name), cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def screen_kind(img=None):
    """'title', 'login', 'server_select' ou 'other' (jamais de certitude sous le seuil)."""
    img = grab() if img is None else img
    if score(img, "login_tabs") >= THRESHOLD and score(img, "login_button") >= THRESHOLD:
        return "login"
    if score(img, "server_select") >= THRESHOLD:
        return "server_select"
    if score(img, "title_play") >= THRESHOLD:
        return "title"
    return "other"


def _xdo(*args, stdin=None):
    subprocess.run(["xdotool", *args], input=stdin, check=True, timeout=60,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _click(x, y):
    _xdo("mousemove", str(x), str(y))
    time.sleep(0.15)
    _xdo("mousedown", "1")
    time.sleep(0.12)
    _xdo("mouseup", "1")
    time.sleep(0.3)


def _clear_field(x, y):
    _click(x, y)
    _xdo("key", "--delay", "120", "ctrl+a", "BackSpace")
    _xdo("key", "--repeat", "40", "--delay", "15", "BackSpace")


def _type_secret(value):
    # --file - : le texte vient de stdin, il n'apparaît dans aucune ligne de commande.
    _xdo("type", "--delay", "90", "--file", "-", stdin=value.encode())


def _typing(on):
    if on:
        open(TYPING_FLAG, "w").close()
    else:
        try:
            os.unlink(TYPING_FLAG)
        except FileNotFoundError:
            pass


def attempt(creds, state):
    user, pwd = creds.get("DEEPVALE_USER"), creds.get("DEEPVALE_PASS")
    if not (user and pwd):
        return {"ok": False, "reason": "no_credentials"}

    kind = screen_kind()
    if kind == "title":
        _click(640, 284)  # PLAY
        time.sleep(3)
        kind = screen_kind()
    if kind != "login":
        return {"ok": False, "reason": "no_login_screen"}
    if not state.allowed():
        return {"ok": False, "reason": "rate_limited"}
    state.attempts.append(time.time())

    _typing(True)
    try:
        _clear_field(*NAME_FIELD)
        _type_secret(user)
        _clear_field(*PASS_FIELD)
        _type_secret(pwd)
        time.sleep(0.3)
        _click(*LOGIN_BUTTON)
        # Succès = écran de choix du serveur, ou écran de connexion disparu (sans retour au titre)
        # pendant 3 relevés de suite.
        gone = 0
        for _ in range(30):
            time.sleep(1)
            k = screen_kind()
            if k == "server_select":
                return {"ok": True, "reason": None}
            if k == "other":
                gone += 1
                if gone >= 3:
                    return {"ok": True, "reason": None}
            else:
                gone = 0
        if screen_kind() == "login":
            _clear_field(*PASS_FIELD)
            _clear_field(*NAME_FIELD)
        return {"ok": False, "reason": "login_failed"}
    finally:
        _typing(False)
