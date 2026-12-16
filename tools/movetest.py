"""Mesure l'effet de touches de déplacement : décalage du décor (caméra qui suit le personnage).

  python3 movetest.py <ms> touche1 touche2 ...
Affiche, pour chaque touche, le décalage (dx, dy) en pixels du décor entre avant et après l'appui.
Le personnage avance dans le sens opposé au décalage du décor.
"""
import sys
import time

import cv2
import mss
import numpy as np

sys.path.insert(0, "/app/bot")
import input as inp  # noqa: E402


def gray():
    with mss.MSS() as m:
        img = np.array(m.grab(m.monitors[1]))[:, :, :3]
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return g[80:620, 200:1080]  # hors HUD


def shift(a, b):
    win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(a, b, win)
    return dx, dy, resp


if __name__ == "__main__":
    ms = int(sys.argv[1])
    for key in sys.argv[2:]:
        a = gray()
        inp.hold(key, ms)
        time.sleep(0.6)
        b = gray()
        dx, dy, r = shift(a, b)
        print(f"{key:6s} dx={dx:+7.1f} dy={dy:+7.1f} confiance={r:.2f}")
        time.sleep(0.3)
    inp.release_all()
