"""Tenir longtemps sans personne (Alix, 25/12) : journaux archivés sans perte, bilan régénéré chaque jour, serveur du jeu joignable ou non.

Rien ici n'appelle une IA ni n'agit dans le jeu."""
import gzip
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

BILAN = os.environ.get("BILAN_SCRIPT", "/bilan/generer.py")
BILAN_MAX_S = 900
BILAN_TRIES, BILAN_RETRY_S = 3, 60
DAILY_HOUR = 5               # bilan du jour, à partir de 5 h (heure du conteneur)
DAILY_RETRY_S = 1800


# ---------------------------------------------------------------- archives
def archive_dir(path):
    return os.path.join(os.path.dirname(path), "archives")


def _pack(write, dst):
    """Écrit une archive .gz entière ou pas du tout : le journal n'est raccourci qu'ensuite."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with gzip.open(dst + ".tmp", "wb", compresslevel=6) as f:
        write(f)
    os.replace(dst + ".tmp", dst)


def archive_file(path):
    """Garde un journal que la rotation allait effacer. Nom tiré de sa date : refaire l'opération n'en crée pas un double."""
    if not os.path.exists(path):
        return None
    base = os.path.basename(path).rsplit(".", 1)[0] if path.rsplit(".", 1)[-1].isdigit() else os.path.basename(path)
    dst = os.path.join(archive_dir(path), f"{base}-{time.strftime('%Y%m%dT%H%M%S', time.localtime(os.path.getmtime(path)))}.gz")

    def write(f):
        with open(path, "rb") as src:
            shutil.copyfileobj(src, f)
    _pack(write, dst)
    return dst


def trim(path, max_bytes, keep_lines):
    """Journal trop gros : ses anciennes lignes passent en archive, les dernières restent. Vrai si le journal a été raccourci."""
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
    except OSError:
        return False
    with open(path, "rb") as f:
        lines = f.readlines()
    old, keep = lines[:-keep_lines], lines[-keep_lines:]
    if not old:
        return False
    stamp = time.strftime("%Y%m%dT%H%M%S")
    _pack(lambda f: f.writelines(old), os.path.join(archive_dir(path), f"{os.path.basename(path)}-{stamp}.gz"))
    with open(path + ".tmp", "wb") as f:
        f.writelines(keep)
    os.replace(path + ".tmp", path)
    return True


# ---------------------------------------------------------------- serveur du jeu
def server_up(url=None, timeout=10):
    """Le site du jeu répond-il ? Une erreur 5xx ou une connexion impossible = coupure du jeu, pas une relance ratée."""
    url = url or os.environ.get("GAME_URL")
    if not url:
        return True
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=timeout) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- bilan
class Report:
    """Lance le générateur du bilan à part, sans bloquer le bot. Un échec est écrit dans bridge/bilan.log et ne casse rien d'autre."""

    def __init__(self, bridge, event, log, *, cmd=None):
        self.bridge, self.event, self.log = bridge, event, log
        self.cmd = cmd or ["nice", "-n", "15", "python3", "-I", BILAN]
        self.p, self.t0, self.n, self.t_next = None, 0.0, 0, 0.0
        self.t_day = 0.0

    def _say(self, text):
        p = os.path.join(self.bridge, "bilan.log")
        try:
            if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
                os.replace(p, p + ".1")
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%F %T')} {text}\n")
        except OSError:
            pass

    def _start(self, now, args=()):
        self.n, self.t0 = self.n + 1, now
        self._say(f"bilan, essai {self.n}")
        try:
            with open(os.path.join(self.bridge, "bilan.log"), "ab") as out:
                self.p = subprocess.Popen([*self.cmd, *args], stdout=out, stderr=out, stdin=subprocess.DEVNULL)
        except OSError as e:
            self.p = None
            self._say(f"lancement impossible : {e}")

    def run(self, now=None, args=()):
        """À rappeler jusqu'à la fin. None : en cours ; True : fait ; False : raté après 3 essais."""
        now = now or time.time()
        if self.p is None:
            if self.n and now < self.t_next:
                return None
            self._start(now, args)
            if self.p is not None:
                return None
            rc = -1
        else:
            rc = self.p.poll()
            if rc is None:
                if now - self.t0 <= BILAN_MAX_S:
                    return None
                self.p.kill()
                self.p.wait()
                rc = "trop long"
        self.p = None
        if rc == 0:
            self.n = 0
            self.event("BILAN", ok=True)
            return True
        self._say(f"essai {self.n} raté (code {rc})")
        if self.n >= BILAN_TRIES:
            self.n = 0
            self.event("BILAN", ok=False)
            return False
        self.t_next = now + BILAN_RETRY_S
        return None

    def daily(self, now=None):
        """Une fois par jour à partir de 5 h, que le bot mine ou non. Raté : nouvel essai une demi-heure plus tard."""
        now = now or time.time()
        if self.p is None and not self.n:
            if now < self.t_day:
                return None
            self.t_day = now + 60
            lt, day = time.localtime(now), time.strftime("%Y-%m-%d", time.localtime(now))
            try:
                done = open(os.path.join(self.bridge, "bilan_jour"), encoding="utf-8").read().strip()
            except OSError:
                done = ""
            if lt.tm_hour < DAILY_HOUR or done == day:
                return None
        r = self.run(now)
        if r:
            with open(os.path.join(self.bridge, "bilan_jour"), "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d", time.localtime(now)))
        elif r is False:
            self.t_day = now + DAILY_RETRY_S
        return r
