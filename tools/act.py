"""Pilotage manuel (dans le conteneur de jeu, uid 1000) : actions puis capture.

  python3 act.py "hold w 500" "click 640 300" "wait 1000" "press e" ... [--snap nom]
Actions : hold <touche> <ms> | hold2 <t1+t2> <ms> | press <touche> | click <x> <y> | rclick <x> <y>
          | wait <ms> | move <x> <y> | type <texte sans espace>
La capture (bridge/<nom>.jpg, défaut frame) n'est jamais faite pendant une saisie d'identifiants.
"""
import os
import sys
import time

sys.path.insert(0, "/app/bot")
import input as inp  # noqa: E402


def run(cmd):
    p = cmd.split()
    op, a = p[0], p[1:]
    if op == "hold":
        inp.hold(a[0], int(a[1]))
    elif op == "hold2":
        inp.hold_many(a[0].split("+"), int(a[1]))
    elif op == "press":
        inp.press(a[0])
    elif op == "click":
        inp.click(int(a[0]), int(a[1]))
    elif op == "rclick":
        inp.click(int(a[0]), int(a[1]), button=3)
    elif op == "move":
        inp.move_mouse(int(a[0]), int(a[1]))
    elif op == "wait":
        time.sleep(int(a[0]) / 1000)
    elif op == "type":
        inp.type_text(" ".join(a))
    else:
        raise SystemExit(f"action inconnue : {op}")


def snap(name):
    import cv2
    import mss
    import numpy as np
    if os.path.exists("/tmp/guard/typing"):
        return
    with mss.MSS() as m:
        img = np.array(m.grab(m.monitors[1]))[:, :, :3]
    tmp = f"/bridge/.{name}.tmp.jpg"
    cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    os.replace(tmp, f"/bridge/{name}.jpg")


if __name__ == "__main__":
    args = sys.argv[1:]
    name = "frame"
    if "--snap" in args:
        i = args.index("--snap")
        name = args[i + 1]
        args = args[:i] + args[i + 2:]
    try:
        for c in args:
            run(c)
    finally:
        inp.release_all()
    snap(name)
