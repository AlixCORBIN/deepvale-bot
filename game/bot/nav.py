"""Navigation à l'écran (boîte noire). La caméra suit le personnage : on mesure le déplacement réel
par le décalage du décor entre deux captures (corrélation de phase), jamais par le seul chronomètre.

goto(dx, dy) : rejoindre un point situé à (dx, dy) pixels écran du personnage, par petits pas,
avec contournement simple quand un pas est bloqué (eau, meule, clôture...).
"""
import time

import cv2
import mss
import numpy as np

import input as inp

ROI = (200, 80, 1080, 620)   # x1, y1, x2, y2 : zone hors HUD
STEP_MS = 260
BLOCKED_PX = 6               # en dessous : pas bloqué
KEYS = {"up": "w", "down": "s", "left": "a", "right": "d"}

_win = None


def _gray(sct):
    x1, y1, x2, y2 = ROI
    img = np.array(sct.grab({"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}))[:, :, :3]
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)


def _shift(a, b):
    global _win
    if _win is None or _win.shape != a.shape:
        _win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    (sx, sy), resp = cv2.phaseCorrelate(a, b, _win)
    return sx, sy, resp


def step(direction, ms=STEP_MS, sct=None):
    """Un pas ; renvoie le déplacement du personnage (dx, dy) en pixels écran (= - décalage du décor)."""
    own = sct is None
    sct = sct or mss.MSS()
    try:
        a = _gray(sct)
        inp.hold(KEYS[direction], ms)
        time.sleep(0.12)
        b = _gray(sct)
        sx, sy, _ = _shift(a, b)
        return -sx, -sy
    finally:
        if own:
            sct.close()


def goto(dx, dy, tol=14, max_steps=60, log=print):
    """Rejoint (dx, dy) relatif au personnage. Renvoie (ok, reste_dx, reste_dy)."""
    rx, ry = float(dx), float(dy)
    blocked = {}
    detour = None        # (direction, pas restants)
    n_detours = 0
    prefer = None        # direction bloquée avant un contournement : à retenter en premier
    with mss.MSS() as sct:
        for _ in range(max_steps):
            if abs(rx) <= tol and abs(ry) <= tol:
                return True, rx, ry
            h = "right" if rx > 0 else "left"
            v = "down" if ry > 0 else "up"
            wanted = [o for o, r in ((h, rx), (v, ry)) if abs(r) > tol]
            # Axe dominant d'abord ; le vertical compte double (l'écran isométrique y est plus lent).
            wanted.sort(key=lambda o: -(abs(rx) if o in ("left", "right") else 2 * abs(ry)))
            if prefer in wanted:
                wanted.remove(prefer)
                wanted.insert(0, prefer)
            if detour:
                d, n = detour
                detour = (d, n - 1) if n > 1 else None
            else:
                d = next((o for o in wanted if blocked.get(o, 0) < 2), None)
                if d is None:
                    # Toutes les directions utiles sont bloquées : contournement perpendiculaire,
                    # côté alterné et de plus en plus long (3, 5, 7... pas).
                    last = wanted[0]
                    prefer = last
                    perp = ("up", "down") if last in ("left", "right") else ("left", "right")
                    d = perp[n_detours % 2]
                    detour = (d, 2 + 2 * (n_detours // 2))
                    n_detours += 1
                    blocked.clear()
                    log(f"contournement {d} (reste {rx:+.0f},{ry:+.0f})")
            mx, my = step(d, sct=sct)
            rx -= mx
            ry -= my
            if abs(mx) + abs(my) < BLOCKED_PX:
                blocked[d] = blocked.get(d, 0) + 1
                if detour and detour[0] == d:
                    detour = None
            else:
                blocked.pop(d, None)
                if d == prefer:
                    prefer = None if abs(ry if d in ("up", "down") else rx) <= tol else prefer
        return False, rx, ry
