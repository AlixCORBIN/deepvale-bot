"""Titre -> PLAY -> (connexion auto si besoin) -> JOIN serveur N -> attente de la fin du chargement.
python3 join.py [serveur] ; affiche l'étape atteinte. Coordonnées 1280x720."""
import json
import socket
import sys
import time

sys.path.insert(0, "/opt/guard")
sys.path.insert(0, "/app/bot")
import input as inp  # noqa: E402
import login  # noqa: E402

JOIN = {1: (794, 300), 2: (794, 358)}


def guard(op):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(150)
    s.connect("/tmp/guard/guard.sock")
    s.sendall((json.dumps({"op": op}) + "\n").encode())
    return json.loads(s.makefile().readline())


def kind():
    img = login.grab()
    if login.score(img, "joining") >= 0.85:
        return "joining"
    return login.screen_kind(img)


server = int(sys.argv[1]) if len(sys.argv) > 1 else 1
for _ in range(20):
    k = kind()
    if k == "title":
        inp.click(640, 284)
        time.sleep(3)
    elif k == "login":
        print("connexion :", guard("login"))
    elif k == "server_select":
        inp.click(*JOIN[server])
        time.sleep(3)
        break
    else:
        time.sleep(2)
t0 = time.time()
while time.time() - t0 < 240:
    if kind() == "other":
        time.sleep(8)  # « CONNECTING TO SERVER » puis le monde
        print(f"chargé après {time.time() - t0:.0f} s")
        break
    time.sleep(3)
else:
    print("toujours en chargement après 240 s")
