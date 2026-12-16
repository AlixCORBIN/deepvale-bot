"""Entrées clavier/souris du bot (boîte noire : xdotool sur l'écran Xvfb, rien d'autre).

Un appui instantané est perdu par le jeu : on maintient chaque touche (~200 ms par défaut).
"""
import random
import subprocess
import time

DEFAULT_HOLD_MS = 200


def _xdo(*args):
    subprocess.run(["xdotool", *map(str, args)], check=True, timeout=30,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _jitter(ms, pct=0.08):
    """Petite variation pour un rythme humain plausible."""
    return ms * (1 + random.uniform(-pct, pct)) / 1000.0


def hold(key, ms=DEFAULT_HOLD_MS):
    """Maintient une touche pendant ms millisecondes."""
    _xdo("keydown", key)
    try:
        time.sleep(_jitter(ms))
    finally:
        _xdo("keyup", key)


def hold_many(keys, ms):
    """Maintient plusieurs touches ensemble (déplacement en diagonale)."""
    for k in keys:
        _xdo("keydown", k)
    try:
        time.sleep(_jitter(ms))
    finally:
        for k in reversed(keys):
            _xdo("keyup", k)


def press(key):
    hold(key, DEFAULT_HOLD_MS)


def release_all(keys=("w", "a", "s", "d", "z", "q", "Up", "Down", "Left", "Right", "shift", "space", "e")):
    """Sécurité : relâche tout (après une erreur ou une pause)."""
    for k in keys:
        try:
            _xdo("keyup", k)
        except subprocess.SubprocessError:
            pass


def click(x, y, button=1, hold_ms=120):
    _xdo("mousemove", int(x), int(y))
    time.sleep(0.12)
    _xdo("mousedown", button)
    time.sleep(_jitter(hold_ms))
    _xdo("mouseup", button)


def move_mouse(x, y):
    _xdo("mousemove", int(x), int(y))


def type_text(text, delay_ms=70):
    """Saisie lente caractère par caractère (texte passé par stdin, jamais en argument)."""
    subprocess.run(["xdotool", "type", "--delay", str(delay_ms), "--file", "-"], input=text.encode(),
                   check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
