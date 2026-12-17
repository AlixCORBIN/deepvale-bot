"""guardd : démon des garde-fous du conteneur de jeu. Lecture seule pour le brain.

Démarre en root (seul moment où le fichier d'identifiants est lisible), lit les identifiants,
passe immédiatement en uid/gid 1001, puis répond sur un socket Unix aux processus du bot (uid 1000).
Le bot ne peut ni lire ce fichier, ni lire la mémoire de ce processus (autre uid, non « dumpable »).

Protocole : une ligne JSON par requête, une ligne JSON par réponse.
  {"op": "ping"}                     -> {"ok": true, "creds": bool}
  {"op": "check_chat", "text": "..."} -> {"ok": bool, "reason": str|null}
  {"op": "login"}                    -> voir login.py (phase 2)
  {"op": "opchat_poll"}              -> voir opchat.py (chat de l'opérateur, écrit par l'interface web seule)
Rien de ce qui sort d'ici, ni des journaux, ne contient un identifiant.
"""
import ctypes
import json
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat_filter  # noqa: E402
import chatgate  # noqa: E402
import login  # noqa: E402
import opchat  # noqa: E402

SECRET_FILE = "/run/secrets/game.env"
EXTRA_WORDS_FILE = "/run/secrets/chat_extra.txt"
SOCK_DIR = "/tmp/guard"
SOCK = SOCK_DIR + "/guard.sock"
GUARD_UID = 1001
WANTED = ("DEEPVALE_USER", "DEEPVALE_PASS")


def log(msg):
    print(time.strftime("%F %T"), "[guardd]", msg, flush=True)


def load_secrets():
    vals = {}
    try:
        with open(SECRET_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip().removeprefix("export ").strip()
                if k in WANTED:
                    vals[k] = v.strip().strip('"').strip("'")
    except OSError as e:
        log(f"fichier d'identifiants illisible ({type(e).__name__})")
    log("identifiants chargés : " + ", ".join(f"{k}={'oui' if vals.get(k) else 'non'}" for k in WANTED))
    return vals


def load_extra_words():
    try:
        with open(EXTRA_WORDS_FILE, encoding="utf-8") as f:
            words = tuple(w.strip() for w in f if w.strip() and not w.startswith("#"))
    except OSError:
        words = ()
    log(f"mots interdits locaux : {len(words)}")
    return words


def drop_privileges():
    os.makedirs(SOCK_DIR, exist_ok=True)
    os.chmod(SOCK_DIR, 0o711)
    os.chown(SOCK_DIR, GUARD_UID, GUARD_UID)
    os.setgroups([])
    os.setresgid(GUARD_UID, GUARD_UID, GUARD_UID)
    os.setresuid(GUARD_UID, GUARD_UID, GUARD_UID)
    # PR_SET_DUMPABLE = 4 : ni ptrace, ni /proc/<pid>/mem, ni core dump.
    ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)
    assert os.geteuid() == GUARD_UID


def handle(req, creds, state, extra=()):
    op = req.get("op")
    if op == "ping":
        return {"ok": True, "creds": bool(creds.get("DEEPVALE_USER") and creds.get("DEEPVALE_PASS"))}
    if op == "check_chat":
        ok, reason = chat_filter.check(req.get("text", ""), tuple(creds.values()), extra)
        return {"ok": ok, "reason": reason}
    if op == "login":
        return login.attempt(creds, state)
    if op == "opchat_poll":
        return opchat.poll(state.opchat, tuple(creds.values()), extra, send_chat)
    return {"ok": False, "reason": "unknown_op"}


def send_chat(text, gate=chatgate):
    """Ouvre le chat (T), tape le texte (par stdin, jamais en argument), valide (Entrée).
    Ne tape RIEN si le chat n'est pas réellement ouvert (chatgate) : renvoie "sent", "menu_open", "dvm_busy" ou
    "unverifiable" (opchat garde alors le message et réessaie)."""
    why = gate.blocked(gate.state())
    if why:
        return why
    login._xdo("key", "t")
    time.sleep(0.4)
    if not gate.is_open(gate.state()):
        return "menu_open"            # T n'a pas ouvert le chat : surtout ne pas taper le texte
    login._xdo("type", "--delay", "40", "--file", "-", stdin=text.encode())
    time.sleep(0.2)
    login._xdo("key", "Return")
    time.sleep(0.3)
    return "sent"


def serve(creds, extra=()):
    state = login.State()
    state.opchat = opchat.State()
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o666)
    srv.listen(4)
    lock = threading.Lock()  # une requête à la fois (le clavier est partagé)
    log("prêt")
    while True:
        conn, _ = srv.accept()
        with conn, lock:
            conn.settimeout(120)
            try:
                raw = conn.makefile("r", encoding="utf-8").readline(4096)
                resp = handle(json.loads(raw), creds, state, extra)
            except Exception as e:  # jamais le détail : il pourrait contenir une saisie
                resp = {"ok": False, "reason": f"error:{type(e).__name__}"}
            conn.sendall((json.dumps(resp) + "\n").encode())


if __name__ == "__main__":
    if os.geteuid() != 0:
        log("doit démarrer en root (lecture du fichier d'identifiants)")
        sys.exit(1)
    creds = load_secrets()
    extra = load_extra_words()
    drop_privileges()
    serve(creds, extra)
