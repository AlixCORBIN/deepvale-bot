"""Porte du chat : guardd ne tape un message que si le chat du jeu est RÉELLEMENT ouvert (lecture seule par CDP).

Bug du 2026-12-17 08:30-08:31 : trois messages « envoyés » (CHAT_SENT) sans écho dans le chat ; le jeu n'ouvre pas le
chat quand un menu, une boutique, la carte ou un dialogue est ouvert (chatCanOpen() du client), et guardd tapait quand
même : les lettres partaient comme touches de jeu (déplacements, E = interaction ou achat en boutique, chiffres =
compétences). Désormais :
  1. avant T : aucun menu du client ouvert, et DVM pas dans une phase qui ouvre un menu (vente, base, établi, convoyeur) ;
  2. après T : CHAT.open vrai ET champ de saisie du chat focalisé ; sinon on ne tape RIEN ;
  3. état illisible (pas de CDP, page absente) : on ne tape rien non plus (échec fermé).
Une seule expression, fixe et en lecture seule. Lecture seule pour le brain (dossier guard/).
"""
import json
import urllib.request

try:
    import websocket
except ImportError:      # tests
    websocket = None

PORT = 9222
DVM_BUSY = ("vente", "base", "établi", "convoyeur")
EXPR = ("(() => { const M = window.__mine; if (!M || !M.CHAT) return JSON.stringify({mine: false});"
        " const o = x => !!(x && x.open);"
        " const menus = [o(M.UPG), o(M.NSP), o(M.ENC), o(M.EGGP), o(M.CRP), o(M.MAPP), o(M.LKP), o(M.SKP), o(M.CHP),"
        " !!M.shopNear, !!(M.MENU && M.MENU.on)];"
        " return JSON.stringify({mine: true, open: !!M.CHAT.open, focused: document.activeElement === M.CHAT.el,"
        " menus: menus.filter(Boolean).length, dvm: window.DVM ? String(window.DVM.phase || '') : ''}); })()")


def _eval(expr, timeout=5):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=3) as r:
        pages = json.load(r)
    page = next(p for p in pages if p.get("type") == "page" and "deepvale" in p.get("url", ""))
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                            "params": {"expression": expr, "returnByValue": True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                break
    finally:
        ws.close()
    return m["result"]["result"].get("value")


def state(ev=_eval):
    """{"mine", "open", "focused", "menus", "dvm"} ou None si illisible."""
    try:
        return json.loads(ev(EXPR))
    except Exception:
        return None


def blocked(st):
    """Raison de ne pas tenter d'ouvrir le chat maintenant (None = on peut appuyer sur T)."""
    if not st or not st.get("mine"):
        return "unverifiable"
    if st.get("menus"):
        return "menu_open"
    if st.get("dvm") in DVM_BUSY:
        return "dvm_busy"
    return None


def is_open(st):
    return bool(st and st.get("mine") and st.get("open") and st.get("focused"))
