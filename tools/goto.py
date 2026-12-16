"""python3 goto.py <dx> <dy> : rejoint un point à (dx, dy) pixels écran du personnage (voir bot/nav.py)."""
import sys

sys.path.insert(0, "/app/bot")
import input as inp  # noqa: E402
import nav  # noqa: E402

try:
    ok, rx, ry = nav.goto(float(sys.argv[1]), float(sys.argv[2]))
    print(f"{'arrivé' if ok else 'pas arrivé'} (reste {rx:+.0f},{ry:+.0f})")
finally:
    inp.release_all()
