"""Aide à la calibration (pixels seulement), à lancer dans le conteneur de jeu en uid 1000.

  python3 calibrate.py grab <nom>                      -> /data/screenshots/<nom>.png (sans perte)
  python3 calibrate.py crop <src.png> x1 y1 x2 y2 <dst.png>   -> découpe un template
  python3 calibrate.py match <src.png> <template.png>  -> meilleur score et position
"""
import os
import sys

import cv2
import numpy as np


def grab(name):
    import mss
    if os.path.exists("/tmp/guard/typing"):
        sys.exit("saisie en cours, pas de capture")
    with mss.MSS() as m:
        img = np.array(m.grab(m.monitors[1]))[:, :, :3]
    path = f"/data/screenshots/{name}.png"
    cv2.imwrite(path, img)
    print(path)


def crop(src, x1, y1, x2, y2, dst):
    img = cv2.imread(src)
    cv2.imwrite(dst, img[int(y1):int(y2), int(x1):int(x2)])
    print(dst)


def match(src, tpl):
    img, t = cv2.imread(src), cv2.imread(tpl)
    res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    print(f"score={score:.3f} pos={loc} centre=({loc[0] + t.shape[1] // 2},{loc[1] + t.shape[0] // 2})")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"grab": grab, "crop": crop, "match": match}[cmd](*args)
