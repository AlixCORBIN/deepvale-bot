"""Quêtes « remplir N sacs dans un champ » : trajets vers les champs de quête (repris de tools/quest_field.py).

Commande (cmd.txt) : `quest_field <quartz|emerald|prism> <n_sacs>`, `quest_stop`.
Chaque tour : vente (si le sac n'est pas vide), trajet vers le champ, minage d'un sac. Le bot écrit l'état de la
quête dans status.json (`quest`) et des événements QUEST_START, QUEST_BAG, QUEST_FAIL, QUEST_DONE, QUEST_ABORT.
Mesures de jour (2026-12-16) : quartz ~2 min 20 par sac, émeraude ~3 min, Prism ~105 s (pont puis escaliers).
De nuit, les repères du pont et des escaliers ne sont pas reconnus : les trajets Prism et émeraude échouent.
"""
import time

import input as inp
import nav
import vision as v

FIELDS = ("quartz", "emerald", "prism", "hotspring", "amethyst")
TO_FLINT = ((67, -159), (-60, -150), (-300, 0), (-400, -100))


LOG = None          # bot.log, branché par bot.py : journal des trajets de quête (étapes et contournements)


def _q(m):
    if LOG:
        LOG("trajet : " + m)


def dense_color(field):
    """Couleur qui définit la zone dense du champ (le Prism mélange les trois)."""
    return "any" if field == "prism" else field


def go_deep(b, color):
    """Avance vers le centre de masse du champ, d'au plus 160 px (les bords sont bordés de décor)."""
    p = v.field_centroid(b.grab(), color)
    if p is None:
        return
    dx, dy = p[0] - v.CHAR[0], p[1] - v.CHAR[1]
    n = max(1.0, (dx * dx + dy * dy) ** 0.5)
    k = min(1.0, 160 / n)
    nav.goto(dx * k, dy * k, tol=15, max_steps=20, log=_q)


def enter_field(b, color, tries=4):
    """Rejoint la zone dense du champ la plus proche (les gros cristaux décoratifs isolés ne comptent pas)."""
    for _ in range(tries):
        time.sleep(0.35)
        img = b.grab()
        if v.field_ratio(img, color) >= 0.12:
            return True
        p = v.field_direction(img, color, min_density=0.18)
        if p is None:
            return False
        dx, dy = p[0] - v.CHAR[0], p[1] - v.CHAR[1]
        if abs(dx) < 40 and abs(dy) < 40:
            return True
        k = 1 + 40 / max(1, (dx * dx + dy * dy) ** 0.5)          # 40 px plus loin, dans le champ
        nav.goto(dx * k, dy * k, tol=12, max_steps=20, log=_q)
    img = b.grab()
    if v.field_ratio(img, color) >= 0.12:
        return True
    p = v.field_direction(img, color, min_density=0.18)
    return p is not None and abs(p[0] - v.CHAR[0]) < 60 and abs(p[1] - v.CHAR[1]) < 60


def route_quartz(b):
    b.go_home("anneau")
    for dx, dy in TO_FLINT + ((-500, -60),):
        nav.goto(dx, dy, log=_q)
    ok = enter_field(b, "quartz")
    go_deep(b, "quartz")
    return ok, None if ok else "champ de quartz non trouvé"


def route_emerald(b):
    t0 = time.time()
    b.go_home("terrasse")
    for dx, dy in TO_FLINT:
        nav.goto(dx, dy, log=_q)
    _q(f"émeraude : campement de Flint atteint ({time.time() - t0:.0f} s)")
    for dx, dy in ((-40, -70),) * 8:      # remonter le chemin jusqu'à voir les escaliers en entier
        if v.find(b.grab(), "stairs", 0.85)[0] is not None:
            break
        nav.goto(dx, dy, log=_q)
    pos = v.find(b.grab(), "stairs", 0.8)[0]
    if pos is not None and v.CHAR[0] - pos[0] > 60 and v.CHAR[1] - pos[1] < 100:
        b.servo("stairs", (140, 140), 0.8, tol=20)     # à droite des escaliers : passer par le chemin
    if not b.servo("stairs", (38, 140), 0.8, tol=30):
        return False, "escaliers de la terrasse non atteints"
    _q(f"émeraude : pied des escaliers ({time.time() - t0:.0f} s)")
    for _ in range(3):
        inp.hold("w", 500)
        inp.hold("a", 200)
    for _ in range(3):
        inp.hold("d", 400)
        inp.hold("w", 300)
    inp.hold("w", 800)
    for dx, dy in ((-150, -100), (-250, -120)):
        nav.goto(dx, dy, log=_q)
    # Garde-fou mesuré le 2026-12-17 : 3 fois en 13 sacs, le trajet a fini au gué du champ d'améthyste (les pierres du
    # gué ressemblent aux escaliers) et l'herbe claire passe pour des émeraudes. À la terrasse il n'y a aucun violet
    # (0,000 de l'écran), au gué ~0,055 : on échoue tout de suite au lieu de 2 min de SLASH sans effet.
    if (v.color_mask(b.grab(), "amethyst") > 0).mean() > 0.02:
        return False, "mauvais endroit : champ d'améthyste en vue (gué), pas la terrasse"
    ok = enter_field(b, "emerald")
    go_deep(b, "emerald")
    return ok, None if ok else "champ d'émeraudes non trouvé"


def route_prism(b):
    """Point d'apparition -> pont à l'est -> chemin entre l'île et la falaise -> escaliers nord -> plateau du Prism."""
    b.go_home("prisme")
    for _ in range(3):           # depuis l'apparition, le pont est au bord de l'écran, sous les icônes
        if v.find(b.grab(), "bridge_e", 0.85)[0] is not None:
            break
        nav.goto(200, -50, log=_q)
    b.servo("bridge_e", (-200, -10), 0.75, tol=30)              # sur le chemin de terre, à l'ouest du pont
    bridge_ok = (b.servo("bridge_e", (-50, 10), 0.75, tol=20)   # entrée ouest du pont
                 and b.servo("bridge_e", (110, 10), 0.75, tol=20)       # sur le pont, côté est
                 and b.servo("bridge_e", (390, -10), 0.75, tol=25))     # chemin au nord-est du pont
    for dx, dy in ((80, -110), (60, -150)):
        nav.goto(dx, dy, log=_q)
    for _ in range(4):
        if v.find(b.grab(), "stairs_n", 0.85)[0] is not None:
            break
        nav.goto(-40, -100, log=_q)
    b.servo("stairs_n", (-30, 135), 0.8, tol=25)          # sur le chemin, sous les escaliers
    if not b.servo("stairs_n", (-110, 75), 0.8, tol=15):  # marche du bas
        return False, "escaliers nord non atteints" + ("" if bridge_ok else " (pont non atteint)")
    for _ in range(4):
        nav.step("up+right", 500)
    nav.step("up", 600)
    for dx, dy in ((-60, -130), (-150, -120)):
        nav.goto(dx, dy, log=_q)
    ok = enter_field(b, "any")
    return ok, None if ok else "plateau du Prism : champ non trouvé"


# The Maple Highlands (ouverte le 2026-12-17 02:27, 2.500 pièces). Arrivée par la carte : plateau du torii, au-dessus
# de la cabane de Goro. Champ des Hot Spring Rocks (améthyste + quartz, entouré de tas de sable) à l'est-nord-est.
HIGHLANDS_TILE = (640, 505)
# Mesuré le 2026-12-17. Le bosquet au nord-ouest du bassin d'eau chaude est un cul-de-sac : en montant trop tôt, on s'y
# coince. Trajet validé : à droite du torii, descente sur la place du bassin, escalier de la place, chemin vers l'est
# sous le bosquet, recalage sur le bassin (gabarit « hotpool ») au pied de l'escalier du champ, puis 3 pas.
TO_HOTSPRING_A = ((160, 20), (160, 20), (0, -45), (250, 0))   # -> place du bassin (au-dessus de l'érable), bassin visible
# Positions relevées pendant le passage réussi (personnage = bassin + décalage) : haut de la place à droite de son
# escalier, puis au-dessus du bassin, puis au pied de l'escalier du champ. Chaque étape est recalée sur le bassin.
HOTPOOL_WAYPOINTS = ((-215, -107), (-56, -122), (95, -138))
TO_HOTSPRING_B = ((50, -50), (40, -80), (150, -60))


def go_highlands(b, why="highlands"):
    x, y = b.CFG_WORLD_MAP
    inp.click(x, y)
    time.sleep(1.3)
    inp.click(*HIGHLANDS_TILE)
    time.sleep(3)
    b.ensure_zoom()


def _hotspring_to_stairs(b):
    go_highlands(b)
    for dx, dy in TO_HOTSPRING_A:
        nav.goto(dx, dy, log=_q)
    return all(b.servo("hotpool", off, 0.75, tol=15, rounds=6) for off in HOTPOOL_WAYPOINTS)


def route_hotspring(b):
    if not (_hotspring_to_stairs(b) or _hotspring_to_stairs(b)):   # 2e essai depuis la téléportation
        return False, "Hot Spring Rocks : bassin non atteint"
    for dx, dy in TO_HOTSPRING_B:
        nav.goto(dx, dy, log=_q)
    ok = enter_field(b, "any", tries=6)
    go_deep(b, "any")
    return ok, None if ok else "Hot Spring Rocks : champ non trouvé"


def route_amethyst(b):
    """Amethyst Isle : le trajet de la boucle normale (gué, tableau, téléportation)."""
    b.go_home("île")
    ok = b.go_field()
    if ok:
        go_deep(b, "amethyst")
    return ok, None if ok else "Amethyst Isle non atteinte"


ROUTE_TIMEOUT = {"hotspring": 600}     # téléportation + 11 pas souvent contournés : 240 s ne suffisent pas

ROUTES = {"amethyst": route_amethyst, "quartz": route_quartz, "emerald": route_emerald, "prism": route_prism, "hotspring": route_hotspring}
