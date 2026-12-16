"""Usage : docker exec -u 1000 -i -e N=3 deepvale-game python3 - < tools/quest_emerald.py (bot principal en pause).
"""
# Routine de quête UP THE STAIRS : vente puis retour sur l'Emerald Terrace et minage, N fois. Mesure chaque étape.
import sys, time
sys.path.insert(0, '/app/bot'); sys.argv = ['x']
import os; os.environ['BRIDGE_DIR'] = '/tmp/diag'
import bot as B, nav, vision as v, input as inp
N = int(os.environ.get('N', '3'))
b = B.Bot(); nav.ABORT = None; b.mine_color = 'any'
q = lambda m: None
def route_terrace():
    b.go_home('terrasse')
    for dx, dy in ((67, -159), (-60, -150), (-300, 0), (-400, -100)):
        nav.goto(dx, dy, log=q)
    # Chez Flint : remonter le chemin vers le nord-ouest jusqu'à voir les escaliers en entier.
    for dx, dy in ((-40, -70),) * 8:
        if v.find(b.grab(), 'stairs', 0.85)[0] is not None:
            break
        nav.goto(dx, dy, log=q)
    pos = v.find(b.grab(), 'stairs', 0.8)[0]
    if pos is not None and v.CHAR[0] - pos[0] > 60 and v.CHAR[1] - pos[1] < 100:
        b.servo('stairs', (140, 140), 0.8, tol=20)       # à droite des escaliers : passer par le chemin
    if not b.servo('stairs', (38, 140), 0.8, tol=30):
        print('escaliers non atteints'); return False
    for _ in range(3): inp.hold('w', 500); inp.hold('a', 200)
    for _ in range(3): inp.hold('d', 400); inp.hold('w', 300)
    inp.hold('w', 800)
    for dx, dy in ((-150, -100), (-250, -120)): nav.goto(dx, dy, log=q)
    return len(v.crystal_targets(b.grab(), 'emerald')) >= 3
for i in range(N):
    t = time.time(); b.state = 'GO_SELL'
    ok = (os.environ.get('SKIP_SELL') == '1' and i == 0) or (b.go_sell() and b.sell()); t1 = time.time()
    ok2 = route_terrace(); t2 = time.time()
    ok3 = False
    if ok2:
        b.state = 'MINE'; ok3 = b.mine()
    t3 = time.time()
    print(f'tour {i+1}: vente {ok} {t1-t:.0f}s, trajet {ok2} {t2-t1:.0f}s, minage {ok3} {t3-t2:.0f}s', flush=True)
    if not (ok2 and ok3): break
