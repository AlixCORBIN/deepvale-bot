"""Routine de quête « remplir N sacs dans un champ » (bot principal en pause).
Usage : docker exec -u 1000 -i -e FIELD=quartz|emerald -e N=5 [-e SKIP_SELL=1] deepvale-game python3 - < tools/quest_field.py
Chaque tour : vente (téléportation), trajet vers le champ, minage d'un sac. Durées mesurées affichées.
"""
import os
import sys
import time

sys.path.insert(0, '/app/bot'); sys.argv = ['x']
os.environ['BRIDGE_DIR'] = '/tmp/diag'
import bot as B, nav, vision as v, input as inp  # noqa: E402

FIELD = os.environ.get('FIELD', 'quartz')
N = int(os.environ.get('N', '1'))
b = B.Bot(); nav.ABORT = None; b.mine_color = 'any'
q = lambda m: None
DBG = os.environ.get('DBG') == '1'


def snap(n):
    if DBG:
        import cv2; cv2.imwrite(f'/bridge/dbg_{n}.jpg', b.grab()); print('snap', n, round(time.time() - T0), flush=True)


T0 = time.time()
TO_FLINT = ((67, -159), (-60, -150), (-300, 0), (-400, -100))


_raw_targets = v.crystal_targets


def _field_targets(img, color, *a, **k):
    return v.dense_only(img, _raw_targets(img, color, *a, **k), 'any' if FIELD == 'prism' else FIELD)


v.crystal_targets = _field_targets       # le minage ignore les cristaux décoratifs hors du champ


def go_deep(color):
    """Avance vers le centre de masse du champ, d'au plus 160 px (les bords sont bordés de décor)."""
    p = v.field_centroid(b.grab(), color)
    if p is None:
        return
    dx, dy = p[0] - v.CHAR[0], p[1] - v.CHAR[1]
    n = max(1.0, (dx * dx + dy * dy) ** 0.5)
    k = min(1.0, 160 / n)
    nav.goto(dx * k, dy * k, tol=15, max_steps=20, log=q)


def enter_field(color, tries=4):
    """Rejoint la zone dense du champ la plus proche (les gros cristaux décoratifs isolés ne comptent pas)."""
    for _ in range(tries):
        time.sleep(0.35)
        img = b.grab()
        if v.field_ratio(img, color) >= 0.12:       # déjà dans le champ (la densité locale baisse autour du perso)
            return True
        p = v.field_direction(img, color, min_density=0.18)
        if p is None:
            return False
        dx, dy = p[0] - v.CHAR[0], p[1] - v.CHAR[1]
        if abs(dx) < 40 and abs(dy) < 40:
            return True
        k = 1 + 40 / max(1, (dx * dx + dy * dy) ** 0.5)          # 40 px plus loin, dans le champ
        nav.goto(dx * k, dy * k, tol=12, max_steps=20, log=q)
    img = b.grab()
    if v.field_ratio(img, color) >= 0.12:
        return True
    p = v.field_direction(img, color, min_density=0.18)
    return p is not None and abs(p[0] - v.CHAR[0]) < 60 and abs(p[1] - v.CHAR[1]) < 60


def route_quartz():
    b.go_home('anneau')
    for dx, dy in TO_FLINT + ((-500, -60),):
        nav.goto(dx, dy, log=q)
    ok = enter_field('quartz')
    go_deep('quartz')
    return ok


def route_emerald():
    b.go_home('terrasse')
    for dx, dy in TO_FLINT:
        nav.goto(dx, dy, log=q)
    snap('flint')
    for dx, dy in ((-40, -70),) * 8:      # remonter le chemin jusqu'à voir les escaliers en entier
        if v.find(b.grab(), 'stairs', 0.85)[0] is not None:
            break
        nav.goto(dx, dy, log=q)
    pos = v.find(b.grab(), 'stairs', 0.8)[0]
    if pos is not None and v.CHAR[0] - pos[0] > 60 and v.CHAR[1] - pos[1] < 100:
        b.servo('stairs', (140, 140), 0.8, tol=20)     # à droite des escaliers : passer par le chemin
    snap('avant_servo')
    if not b.servo('stairs', (38, 140), 0.8, tol=30):
        print('escaliers non atteints', flush=True)
        return False
    for _ in range(3):
        inp.hold('w', 500); inp.hold('a', 200)
    for _ in range(3):
        inp.hold('d', 400); inp.hold('w', 300)
    inp.hold('w', 800)
    snap('haut')
    for dx, dy in ((-150, -100), (-250, -120)):
        nav.goto(dx, dy, log=q)
    snap('terrasse')
    ok = enter_field('emerald')
    snap('entre')
    go_deep('emerald')
    return ok


def route_prism():
    """Point d'apparition -> pont à l'est -> chemin entre l'île et la falaise -> escaliers nord -> plateau du Prism."""
    b.go_home('prisme')
    for _ in range(3):           # depuis l'apparition, le pont est au bord de l'écran, sous les icônes
        if v.find(b.grab(), 'bridge_e', 0.85)[0] is not None:
            break
        nav.goto(200, -50, log=q)
    snap('approche')
    b.servo('bridge_e', (-200, -10), 0.75, tol=30)              # sur le chemin de terre, à l'ouest du pont
    ok = (b.servo('bridge_e', (-50, 10), 0.75, tol=20)          # entrée ouest du pont
          and b.servo('bridge_e', (110, 10), 0.75, tol=20)       # sur le pont, côté est
          and b.servo('bridge_e', (390, -10), 0.75, tol=25))     # chemin au nord-est du pont
    snap('pont')
    if not ok:
        print('pont non atteint', flush=True)
    for dx, dy in ((80, -110), (60, -150)):
        nav.goto(dx, dy, log=q)
    for _ in range(4):
        if v.find(b.grab(), 'stairs_n', 0.85)[0] is not None:
            break
        nav.goto(-40, -100, log=q)
    snap('avant_servo')
    b.servo('stairs_n', (-30, 135), 0.8, tol=25)          # sur le chemin, sous les escaliers
    if not b.servo('stairs_n', (-110, 75), 0.8, tol=15):  # marche du bas
        import cv2
        img = b.grab(); cv2.imwrite('/bridge/fail_stairs_n.jpg', img)
        print('escaliers nord non atteints', v.match(img, 'stairs_n'), flush=True)
        return False
    for _ in range(4):
        nav.step('up+right', 500)
    nav.step('up', 600)
    snap('haut')
    for dx, dy in ((-60, -130), (-150, -120)):
        nav.goto(dx, dy, log=q)
    snap('terrasse')
    return enter_field('any')


ROUTE = {'quartz': route_quartz, 'emerald': route_emerald, 'prism': route_prism}[FIELD]
done = fails = 0
while done < N and fails < 3:
    t = time.time(); b.state = 'GO_SELL'
    ok = (os.environ.get('SKIP_SELL') == '1' and done == 0 and fails == 0) or (b.go_sell() and b.sell())
    t1 = time.time()
    ok2 = ROUTE(); t2 = time.time()
    ok3 = False
    if ok2:
        b.state = 'MINE'; ok3 = b.mine()
    t3 = time.time()
    print(f'{FIELD} tour {done + 1}: vente {ok} {t1 - t:.0f}s, trajet {ok2} {t2 - t1:.0f}s, minage {ok3} {t3 - t2:.0f}s', flush=True)
    if ok2 and ok3:
        done += 1
    else:
        fails += 1
print(f'{FIELD}: {done} sacs, {fails} échecs', flush=True)
