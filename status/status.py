"""Page d'état pour une surveillance extérieure (Uptime Kuma, etc.) : 200 si le bot mine, 503 sinon.

Lit seulement mine_state.json, écrit toutes les 20 s par le bot : aucun secret, aucun pseudo, aucun montant.
GET / : une ligne de texte. MAX_IDLE_S (900) : durée sans rien miner avant l'erreur. MAX_SILENCE_S (180) : bot muet.
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PATH = os.environ.get("STATE_FILE", "/status/mine_state.json")
MAX_IDLE = int(os.environ.get("MAX_IDLE_S", "900"))
MAX_SILENCE = int(os.environ.get("MAX_SILENCE_S", "180"))
GOAL_ALERT = int(os.environ.get("GOAL_ALERT_S", "600"))      # erreur voulue de 10 min à l'arrivée : c'est elle qui prévient sur le téléphone
STEPS = {"arret": "fin de la dernière vente", "vente": "vente du sac", "depense": "grande dépense en cours", "fin": "fin de la dépense",
         "bilan": "bilan en cours, puis reprise du minage"}
CUTS = {"admin": "minage coupé par la règle admin, en attente d'Alix", "stop": "arrêt demandé (STOP)",
        "relances": "5 relances de suite ont échoué, le bot n'essaie plus"}


def ago(s):
    s = max(0, int(s))
    return f"{s} s" if s < 120 else f"{s // 60} min" if s < 7200 else f"{s // 3600} h {s % 3600 // 60:02d}"


def check(now=None, path=PATH):
    """(code HTTP, texte)"""
    now = now or time.time()
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        ts, mined, cut = float(d["ts"]), float(d["mined"]), d.get("cut")
        hit, since, billions = float(d.get("hit") or 0), float(d.get("since") or 0), int(d.get("billions") or 5)
    except (OSError, ValueError, KeyError, TypeError):
        return 503, "ERREUR : état du bot illisible"
    if 0 <= now - hit < GOAL_ALERT:
        return 503, f"ERREUR : {billions} milliards atteints"
    if now - ts > MAX_SILENCE:
        return 503, f"ERREUR : le bot ne répond plus depuis {ago(now - ts)}"
    if cut:
        return 503, "ERREUR : " + CUTS.get(cut, "minage coupé")
    if d.get("goal") in STEPS:
        return 200, "OK : objectif atteint, " + STEPS[d["goal"]]
    if d.get("goal") == "fini" and now - max(mined, since) <= MAX_IDLE < now - mined:
        return 200, f"OK : le minage reprend après la grande dépense, depuis {ago(now - since)}"
    if now - mined > MAX_IDLE:
        return 503, "ERREUR : rien miné depuis " + (ago(now - mined) if mined else "le démarrage")
    return 200, f"OK : ça mine, dernier cristal il y a {ago(now - mined)}"


class H(BaseHTTPRequestHandler):
    server_version, sys_version = "status", ""

    def do_GET(self):
        code, text = check() if self.path.split("?")[0] == "/" else (404, "introuvable")
        body = (text + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), H).serve_forever()
