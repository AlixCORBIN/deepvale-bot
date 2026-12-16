"""Images distinctes par seconde à l'écran (le jeu anime feu, eau, personnages) : python3 fps.py [secondes]."""
import sys
import time

import mss
import numpy as np

dur = float(sys.argv[1]) if len(sys.argv) > 1 else 5
with mss.MSS() as m:
    mon = {"left": 240, "top": 120, "width": 800, "height": 480}
    prev, n, t0 = None, 0, time.time()
    while time.time() - t0 < dur:
        a = np.array(m.grab(mon))[::4, ::4]
        if prev is None or not np.array_equal(a, prev):
            n += 1
        prev = a
        time.sleep(0.005)
print(f"{n / dur:.1f} images/s")
