"""Bot Deepvale : boucle principale (machine à états). Boîte noire : écran (mss) -> OpenCV -> xdotool.

États : IDLE -> GO_FIELD -> MINE -> (sac plein) -> GO_SELL -> SELL -> GO_FIELD ...
        + PAUSED, STUCK, LOGIN_REQUIRED, UNKNOWN_SCREEN.
Pont avec le superviseur : /bridge/{frame.jpg, status.json, log.txt, cmd.txt, events.log, STOP}.
"""
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
import traceback

import fcntl

import cv2
import mss
import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/opt/guard")
import input as inp  # noqa: E402
import chatparse  # noqa: E402
import chatgate  # noqa: E402  (guard/, lecture seule)
import dvm  # noqa: E402
import goal  # noqa: E402
import race  # noqa: E402
import longrun  # noqa: E402
import progress  # noqa: E402
import netwatch  # noqa: E402
import novelty  # noqa: E402
import quests  # noqa: E402
import nav  # noqa: E402
import vision  # noqa: E402

BRIDGE = os.environ.get("BRIDGE_DIR", "/bridge")
CFG = yaml.safe_load(open(os.path.join(HERE, "config.yaml"), encoding="utf-8"))


# ---------------------------------------------------------------- journal, événements, statut
def _rotate(path, max_bytes=5_000_000, keep=5):
    try:
        if os.path.getsize(path) < max_bytes:
            return
    except OSError:
        return
    try:
        longrun.archive_file(f"{path}.{keep}")      # le plus vieux passe en archive au lieu d'être effacé (données du bilan)
    except OSError:
        return                                      # disque plein : mieux vaut un journal trop gros que des données perdues
    for i in range(keep - 1, 0, -1):
        if os.path.exists(f"{path}.{i}"):
            os.replace(f"{path}.{i}", f"{path}.{i + 1}")
    os.replace(path, f"{path}.1")


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def log(msg):
    p = os.path.join(BRIDGE, "log.txt")
    _rotate(p)
    line = f"{time.strftime('%F %T')} {msg}"
    print(line, flush=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(line + "\n")


quests.LOG = log


CHAT_IN = os.environ.get("CHAT_IN_DIR", "/chat_in")
_EVENT_LOCK = threading.Lock()          # le bot et le lecteur réseau (netwatch) écrivent tous deux
CHAT_KINDS = ("CHAT", "CHAT_SENT", "CHAT_REFUSED")


def event(kind, **data):
    with _EVENT_LOCK:
        _event(kind, data)
    log(f"EVENT {kind} {data if data else ''}")


def _event(kind, data):
    p = os.path.join(BRIDGE, "events.log")
    _rotate(p)
    line = json.dumps({"ts": now_iso(), "type": kind, "data": data}, ensure_ascii=False) + "\n"
    with open(p, "a", encoding="utf-8") as f:
        f.write(line)
    if kind in CHAT_KINDS and os.path.isdir(CHAT_IN):
        # Journal chat dédié (lu par deepvale-chat, qui monte le dossier : il suit la rotation).
        q = os.path.join(CHAT_IN, "chat.jsonl")
        try:
            _rotate(q, max_bytes=1_000_000, keep=2)
            with open(q, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass


def write_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def write_json_inplace(path, obj):
    """Réécrit le fichier sur place (même inode) : il est monté seul, en lecture seule, dans deepvale-chat, et un
    montage de fichier ne suit pas un remplacement (os.replace). Le lecteur relit si le JSON est incomplet."""
    data = json.dumps(obj, ensure_ascii=False, indent=1).encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, data, 0)
    finally:
        os.close(fd)


def bot_version():
    h = hashlib.sha1()
    for n in sorted(os.listdir(HERE)):
        if n.endswith((".py", ".yaml")):
            h.update(open(os.path.join(HERE, n), "rb").read())
    return "src-" + h.hexdigest()[:8]


def stop_requested():
    """STOP posé par l'opérateur : bridge/STOP ou bridge/control/STOP (l'interface web n'écrit que dans control/)."""
    return os.path.exists(os.path.join(BRIDGE, "STOP")) or os.path.exists(os.path.join(BRIDGE, "control", "STOP"))


# ---------------------------------------------------------------- garde (socket de guardd)
def guard(op, **kw):
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(180)
        s.connect("/tmp/guard/guard.sock")
        s.sendall((json.dumps({"op": op, **kw}) + "\n").encode())
        return json.loads(s.makefile().readline())
    except OSError as e:
        return {"ok": False, "reason": f"guard_unreachable:{type(e).__name__}"}


# ---------------------------------------------------------------- le bot
class Bot:
    def __init__(self):
        self.sct = mss.MSS()
        self.state = "IDLE"
        self.paused = False
        self.admin_cut = False          # une coupure admin est en cours (fichier admin_stop vu)
        self.gave_up = False            # cinq relances ratées (fichier relances_epuisees vu)
        self.admin_why = None           # avertissement ou admin vu dans le chat (fils réseau), traité par guard_tick
        self.slashes = 0
        self._opchat_t = 0
        self._chat_t = 0
        self._chat_prev = []
        self._chat_seen = {}
        self._chat_glyph_t = 0
        self._chat_miss_t = {}
        self.net = None
        self._netstate_t = 0
        self._online_t = 0
        self._lb_t = 0
        if CFG.get("cdp_port"):
            # Lecture seule des trames websocket reçues (chat, puis état du jeu) ; l'OCR du chat reste en secours.
            self.netstate = netwatch.NetState(os.path.join(BRIDGE, "net_hello.json"),
                                              os.path.join(BRIDGE, "net_mats.jsonl"))
            # Deux sources de chat, dédupliquées : trames websocket (NetWatch) et lignes du client (ClientChat).
            # Toutes deux tournent dans leur propre fil : la pause du bot et DVM ne les arrêtent pas.
            self.chat_dedup = netwatch.ChatDedup(self.on_chat)
            self.net = netwatch.NetWatch(
                CFG["cdp_port"], self.chat_dedup, log,
                sample_dir=os.path.join(BRIDGE, "net_samples") if CFG.get("net_sample") else None,
                on_message=self.netstate.update)
            self.net.start()
            self.client_chat = netwatch.ClientChat(CFG["cdp_port"], self.chat_dedup, log)
            self.client_chat.start()
        self.novelty = novelty.Novelty(event, log, CFG.get("novelty_poll_s", 3))
        self.dvm = dvm.Supervisor(BRIDGE, event, log)   # macro DVM (guard/dvm/dvm.js), pilotée par cmd.txt dvm_*
        self.dvm.net_live = lambda: self.net is not None and self.net.live()
        # objectif du classement (Alix, 25/12) : à 5 milliards, vente, dépense, bilan, reprise du minage, sans IA (goal.py)
        self.goal = goal.Goal(self.dvm, BRIDGE, event, log, kill=dvm.kill_browser, mem=dvm.mem_share)
        # puis la course aux 15 milliards (Alix, 26/12) : ses règles d'achat, la coupure de l'IA à l'arrivée (race.py)
        self.race = race.Race(self.goal, self.dvm, BRIDGE, event, log)
        self.dvm.hours_left = lambda total, per_h: (self.race if self.goal.done() else self.goal).hours_left(total, per_h)
        self.dvm.after_goal, self.dvm.racing, self.dvm.marks, self.dvm.race_lines = self.race.auto, self.race.active, self.race.marks, self.race.lines
        # progress.json (format v2, COORDINATION.md) : fil indépendant, données exactes du client, pause et DVM compris.
        self.progress = progress.ProgressWriter(dvm.CDP(), BRIDGE, log)
        self.progress.start()
        self.dvm.on_turn_in = self.progress.record_turn_in
        self._progress = None
        self._opchat_wait_ev = 0
        self.problem = None
        self.cycle_count = 0
        self.cycle_t0 = None
        self.last_sale = None
        self.units_sold = 0
        self.bag_pct = None
        self.location = None
        self.fails = 0
        self.state_t0 = time.time()
        self.unknown_t = self.unknown_last = 0
        self.last_frame_write = 0
        self.frame_times = []
        self.sigs = []
        self.version = bot_version()
        self.cycles = []               # (durée s, unités) des derniers cycles
        self.sell_fails = 0
        self._last_abort_check = 0
        self._status_t = 0
        self._cpu_prev, self._cpu_last = None, None
        self.money = None
        self._money_seen = []
        self.spiral_i = 0
        self.homes = 0
        self.mine_color = CFG.get("mine_color", "amethyst")
        self.dense_color = None              # quête : ne miner que dans la zone dense du champ
        self.no_slash = False                # quête à couleur imposée : minage au clic seulement
        self.sparse = False                  # cristaux rares (émeraudes du Quartz Ring) : marcher vers eux
        self.quest = self.load_quest()
        self.stuck_times = []
        self.was_in_game = False
        self.lost_snaps = 0
        self.render_fps, self.render_t, self.render_slow = None, 0, 0
        nav.ABORT = self.abort_reason

    # ------------------------------------------------------------ capture
    def grab(self):
        img = np.array(self.sct.grab(self.sct.monitors[1]))[:, :, :3].copy()
        t = time.time()
        self.frame_times = [x for x in self.frame_times if t - x < 5] + [t]
        if t - self.last_frame_write > CFG["frame_every_s"] and not os.path.exists("/tmp/guard/typing"):
            tmp = os.path.join(BRIDGE, ".frame.tmp.jpg")
            cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, CFG["jpeg_quality"]])
            os.replace(tmp, os.path.join(BRIDGE, "frame.jpg"))
            self.last_frame_write = t
        return img

    # ------------------------------------------------------------ santé : rendu et CPU
    def measure_render_fps(self, dur=1.0):
        """Images distinctes par seconde rendues par le jeu (zone centrale, sous-échantillonnée)."""
        mon = {"left": 240, "top": 120, "width": 800, "height": 480}
        prev, n, t0 = None, 0, time.time()
        while time.time() - t0 < dur:
            a = np.array(self.sct.grab(mon))[::4, ::4]
            if prev is None or not np.array_equal(a, prev):
                n += 1
            prev = a
            time.sleep(0.005)
        return round(n / dur, 1)

    def check_render(self):
        """Mesure périodique ; deux mesures lentes d'affilée => RENDER_SLOW + pause."""
        if time.time() - self.render_t < CFG["render_check_every_s"]:
            return
        self.render_t = time.time()
        self.render_fps = self.measure_render_fps()
        if self.render_fps < CFG["render_min_fps"]:
            self.render_slow += 1
            log(f"rendu lent : {self.render_fps} images/s ({self.render_slow}/2)")
            if self.render_slow >= 2:
                self.pause(f"RENDER_SLOW {self.render_fps} images/s", "RENDER_SLOW", fps=self.render_fps)
            else:
                self.render_t = time.time() - CFG["render_check_every_s"] + 10   # recontrôle dans 10 s
        else:
            self.render_slow = 0

    def container_cpu(self):
        """CPU du conteneur en % d'un cœur (cgroup v2), moyenne depuis l'appel précédent."""
        try:
            with open("/sys/fs/cgroup/cpu.stat") as f:
                usage = int(next(l for l in f if l.startswith("usage_usec")).split()[1])
        except (OSError, StopIteration, ValueError):
            return None
        t = time.time()
        prev, self._cpu_prev = self._cpu_prev, (t, usage)
        if prev is None or t - prev[0] < 0.5:
            return self._cpu_last
        self._cpu_last = round(100 * (usage - prev[1]) / 1e6 / (t - prev[0]))
        return self._cpu_last

    def read_money(self, img):
        m, conf = vision.money(img)
        if m is not None and conf >= 0.9:
            if m != self.money:
                self._money_seen = (self._money_seen + [m])[-2:]
                # Deux lectures identiques d'affilée avant de publier un changement (anti-bruit).
                if len(self._money_seen) == 2 and self._money_seen[0] == self._money_seen[1]:
                    prev, self.money = self.money, m
                    event("MONEY", money=m, delta=(m - prev) if prev is not None else None)
            else:
                self._money_seen = []
        return self.money

    # ------------------------------------------------------------ statut
    def write_status(self):
        self._status_t = time.time()
        cpu = self.container_cpu()
        load = None
        try:
            with open("/proc/loadavg") as f:
                load = float(f.read().split()[0])
        except OSError:
            pass
        capture_fps = round(len(self.frame_times) / 5, 1) if self.frame_times else None
        avg = None
        if self.cycles:
            d = sum(c[0] for c in self.cycles[-10:]) / len(self.cycles[-10:])
            u = sum(c[1] for c in self.cycles[-10:]) / len(self.cycles[-10:])
            avg = {"cycle_s": round(d), "units": round(u, 1), "units_per_h": round(3600 * u / d) if d else None}
        write_json_atomic(os.path.join(BRIDGE, "status.json"), {
            "ts": now_iso(), "phase": CFG.get("phase"), "state": self.state, "paused": self.paused, "problem": self.problem,
            "bag_pct": self.bag_pct, "money": self.money, "location_guess": self.location,
            "cycle_count": self.cycle_count, "last_sale": self.last_sale, "units_sold": self.units_sold,
            "cycle_avg_last10": avg, "fps": self.render_fps, "capture_fps": capture_fps,
            "cpu_pct": cpu, "load_avg": load, "bot_version": self.version, "quest": self.quest,
            "net": None if self.net is None else {"live": self.net.live(), "counts": dict(self.net.counts),
                                                  "client_chat": {"n": self.client_chat.n,
                                                                  "ok_s": round(time.time() - self.client_chat.ok_t)}},
            "dvm": None if not self.dvm.status else {k: self.dvm.status.get(k) for k in
                    ("on", "phase", "field", "coins", "bag", "bagCap", "mats", "pos", "sellLv", "tool", "trips", "sold")}
                   | {"active": self.dvm.active},
        })
        if self.net is not None and time.time() - self._netstate_t > 5:
            self._netstate_t = time.time()
            write_json_atomic(os.path.join(BRIDGE, "net_state.json"), self.netstate.snapshot())
            with self.netstate.lock:
                adjs, self.netstate.adjs = self.netstate.adjs, []
            for a in adjs:
                field = (self.dvm.status or {}).get("field")
                event("NET_ADJ", field=field, phase=(self.dvm.status or {}).get("phase"), **a)
                # Retrait de l'anti-triche, quelle que soit sa taille : compté, jamais d'arrêt (règle du 22/12, dvm.server_loss)
                if any(isinstance(v, dict) and any((n or 0) > 0 for n in v.values() if isinstance(n, (int, float)))
                       or (k in ("coins", "coinsAll") and isinstance(v, (int, float)) and v > 0) for k, v in a.items()):
                    self.dvm.server_loss(a, (self.dvm.status or {}).get("phase"), field)
        if time.time() - self._lb_t > 300:
            self._lb_t = time.time()
            self.write_leaderboard()
        if self.net is not None and time.time() - self._online_t > 30:
            self._online_t = time.time()
            try:
                raw = self.dvm.cdp.eval("(() => { const N = window.__mine && window.__mine.NET; return N && N.players ? "
                                        "JSON.stringify({me: String(N.name || ''), ps: [...N.players.values()]"
                                        ".map(p => [p.id, String(p.name || '')])}) : null; })()")
                c = json.loads(raw) if isinstance(raw, str) else None
                if c:
                    self.netstate.sync_client([(i, str(n)[:24]) for i, n in c["ps"] if isinstance(i, int)])
            except Exception:
                c = None
            d = self.netstate.online()
            d["you"] = d["you"] or (c or {}).get("me") or None
            d["live"] = self.net.live()
            write_json_inplace(os.path.join(BRIDGE, "players_online.json"), d)

    LB_EXPR = ("(async () => { const M = window.__mine; if (!M || !M.NET || !M.NET.on) return null;"
               " const j = await (await fetch('/api/leaderboard', {cache: 'no-store'})).json();"
               " return JSON.stringify({me: String(M.NET.name || ''), mine: Math.floor(M.state.coinsAll || 0),"
               " coins: (j.coins || []).slice(0, 50).map(r => [String(r.name).slice(0, 24), +r.v || 0])}); })()")

    def write_leaderboard(self):
        """TOP MINERS (objectif d'Alix, 18/12 : être 1er) : la liste que le client lit lui-même chaque minute
        (/api/leaderboard, 12 premiers, tous serveurs, pièces gagnées au total) -> bridge/leaderboard.json."""
        try:
            raw = self.dvm.cdp.eval(self.LB_EXPR, timeout=20, wait=True)
            d = json.loads(raw) if isinstance(raw, str) else None
        except Exception:
            d = None
        if not d:
            return
        rows = d["coins"]
        me, mine = d["me"], d["mine"]
        above = [r for r in rows if r[0] != me and r[1] > mine]
        rank = len(above) + 1
        out = {"ts": now_iso(), "me": me, "coins_all": mine, "rank": rank,
               "rank_shown": any(r[0] == me for r in rows) or rank <= len(rows),
               "first": rows[0] if rows else None, "gap_first": (rows[0][1] - mine) if rows else None,
               "next_above": above[-1] if above else None, "gap_next": (above[-1][1] - mine) if above else None,
               "top": rows[:12]}
        write_json_atomic(os.path.join(BRIDGE, "leaderboard.json"), out)
        self.race.record(out)

    def abort_reason(self):
        """Appelée par nav avant chaque pas : interrompt un trajet si on n'est plus en jeu,
        si STOP est posé, ou si l'état dure trop longtemps."""
        if stop_requested():
            return "STOP"
        t = time.time()
        if t - self._last_abort_check < 2:
            return None
        self._last_abort_check = t
        if self.state in ("GO_FIELD", "GO_SELL") and t - self.state_t0 > (self.route_timeout_s or CFG["route_timeout_s"]):
            return "délai du trajet dépassé"
        img = self.grab()
        if not self.in_game(img):
            return "plus en jeu"
        self.opchat_tick(img)
        self.chat_tick(img)
        self.read_money(img)
        pct, conf = vision.bag_fill(img)
        if conf >= 0.9:
            self.bag_pct = pct
        self.read_commands()
        if self.paused:
            return "pause"
        self.write_status()
        return None

    def set_state(self, s):
        if s != self.state:
            log(f"état {self.state} -> {s}")
            self.state = s
            self.state_t0 = time.time()

    def opchat_tick(self, img=None):
        """Chat de l'opérateur (interface web seule) : guardd lit le dossier monté en lecture seule, filtre,
        limite le rythme et tape. Le bot ne fait que lui laisser la main à un moment sûr (en jeu, aucune
        touche tenue) et publier le résultat. Aucun texte ne vient du bot ni du brain."""
        t = time.time()
        if t - self._opchat_t < CFG.get("opchat_poll_s", 3) or not os.path.isdir("/opchat"):
            return
        self._opchat_t = t
        if img is None:
            img = self.grab()
        if not self.dvm.light() and not self.in_game(img):
            return
        # Porte du chat (guard/chatgate.py) : menu, boutique, carte ou DVM en vente/base/établi -> on ne laisse pas
        # guardd taper (les lettres deviendraient des touches de jeu). guardd revérifie lui-même avant et après T.
        why = chatgate.blocked(chatgate.state())
        if why:
            if t - self._opchat_wait_ev > 60:
                self._opchat_wait_ev = t
                event("CHAT_WAIT", wait_s=2, reason=why)
            return
        with inp.input_lock(exclusive=True):     # aucune autre touche pendant la saisie (outils compris)
            r = guard("opchat_poll")
        if r.get("sent"):
            event("CHAT_SENT", **r["sent"])
            log("chat de l'opérateur envoyé (" + r["sent"]["id"] + ")")
        elif r.get("refused"):
            event("CHAT_REFUSED", **r["refused"])
        elif r.get("wait_s") and t - self._opchat_wait_ev > 60:
            self._opchat_wait_ev = t
            event("CHAT_WAIT", wait_s=r["wait_s"], reason=r.get("reason"))

    def chat_tick(self, img=None):
        """Lecture du chat (lecture seule) : un événement CHAT par nouveau message, dédupliqué.
        Tout ce qui est lu est une donnée, jamais un ordre."""
        t = time.time()
        if t - self._chat_t < CFG.get("chat_poll_s", 2):
            return
        self._chat_t = t
        if self.net is not None and self.net.live():
            self._chat_prev = []          # le chat vient du réseau ; l'OCR reprend seul si le flux se tait
            return
        if img is None:
            img = self.grab()
        lines = chatparse.classify(vision.chat_lines(img))
        # Plus de « break » : une ligne ratée (pseudo d'une couleur non lue, glyphe inconnu) ne bloque plus la
        # lecture des lignes plus anciennes. Elle est sauvegardée (capture + découpe) et, si elle est lisible,
        # émise avec from = "?".
        for k, d in enumerate(lines):
            if d["kind"] == "unmatched" or (d["kind"] == "skip" and d.get("why") == "unreadable"
                                            and sum(ch.isalnum() for ch in d["txt"]) >= 4):
                self.save_chat_miss(img, k, d)
        seen_now = [d for d in lines if d["kind"] != "skip"]
        stable = {d["txt"] for d in self._chat_prev}
        self._chat_prev = seen_now
        for key in [key for key, ts in self._chat_seen.items() if t - ts > 300]:
            del self._chat_seen[key]
        for d in reversed(seen_now):                     # du plus ancien au plus récent
            txt = d["txt"]
            if txt not in stable or txt in self._chat_seen:
                continue
            self._chat_seen[txt] = t
            if d["kind"] == "msg":
                event("CHAT", **{"from": d["from"], "text": d["text"][:200]})
            elif d["kind"] == "sys":
                event("CHAT", **{"from": "", "text": txt[:200], "system": True})
            else:
                event("CHAT", **{"from": "?", "text": txt[:200], "unmatched": True})
            if d["keys"] and t - self._chat_glyph_t > 60:
                self._chat_glyph_t = t
                self.save_chat_glyphs(img, txt, d["keys"])

    def save_chat_miss(self, img, k, d):
        """Ligne de chat non reconnue : capture entière + découpe de la ligne, au plus 1 par minute et par raison,
        300 fichiers au plus (data/screenshots/chat_miss/)."""
        why = d.get("why") or d["kind"]
        t = time.time()
        if t - self._chat_miss_t.get(why, 0) < 60:
            return
        self._chat_miss_t[why] = t
        dd = "/data/screenshots/chat_miss"
        try:
            os.makedirs(dd, exist_ok=True)
            if len(os.listdir(dd)) >= 300:
                return
            top = vision.CHAT_LAST_TOP - vision.CHAT_PITCH * k
            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}_{why}"
            cv2.imwrite(f"{dd}/{stamp}.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            cv2.imwrite(f"{dd}/{stamp}_ligne.png", img[top - 4:top + 18, 0:640])
            with open(f"{dd}/{stamp}.json", "w", encoding="utf-8") as f:
                json.dump({"text": d["txt"], "unknown": d["unk"], "line": k, "top": top, "why": why,
                           "keys": d["keys"][:20]}, f, ensure_ascii=False)
            log(f"chat : ligne non reconnue sauvegardée ({why}) : {d['txt'][:60]!r}")
        except OSError:
            pass

    def save_chat_glyphs(self, img, txt, keys):
        d = "/data/screenshots/glyphs_chat"
        try:
            os.makedirs(d, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            cv2.imwrite(f"{d}/{stamp}.png", img[vision.CHAT_LAST_TOP - 200:vision.CHAT_LAST_TOP + 16, 0:700])
            with open(f"{d}/{stamp}.json", "w", encoding="utf-8") as f:
                json.dump({"text": txt, "unknown": keys}, f)
        except OSError:
            pass

    # ------------------------------------------------------------ quêtes « N sacs dans un champ »
    QUEST_PATH = os.path.join(BRIDGE, "quest.json")

    def load_quest(self):
        """Quête en cours (survit à un reload) : bridge/quest.json."""
        try:
            with open(self.QUEST_PATH, encoding="utf-8") as f:
                q = json.load(f)
            return q if isinstance(q, dict) and q.get("field") in quests.FIELDS else None
        except (OSError, ValueError):
            return None

    def save_quest(self):
        try:
            if self.quest:
                write_json_atomic(self.QUEST_PATH, self.quest)
            elif os.path.exists(self.QUEST_PATH):
                os.remove(self.QUEST_PATH)
        except OSError:
            pass

    def quest_round(self):
        """Un tour de quête : vente si besoin, trajet vers le champ, minage d'un sac. Mesures dans QUEST_BAG."""
        q = self.quest
        field = q["field"]
        t0 = time.time()
        step, why = None, None
        if (self.bag_pct or 0) > 0:
            self.set_state("GO_SELL")
            if not (self.go_sell() and self.sell()):
                step, why = "vente", "vente sans effet"
        t1 = time.time()
        if step is None and not self.paused:
            self.set_state("GO_FIELD")
            self.route_timeout_s = quests.ROUTE_TIMEOUT.get(field)
            try:
                ok, why = quests.ROUTES[field](self)
            except nav.Aborted as e:
                # Délai dépassé ou plus en jeu : c'est un échec de la quête (avant, la boucle principale
                # l'attrapait et le trajet recommençait sans fin, sans QUEST_FAIL).
                if self.paused or str(e) == "STOP":
                    raise
                ok, why = False, str(e)
            finally:
                self.route_timeout_s = None
            if not ok:
                step = "trajet"
        t2 = time.time()
        if step is None and not self.paused:
            self.set_state("MINE")
            color = q.get("color")
            # Couleur ciblée, mais seulement dans la zone dense du champ de la quête : avec dense = couleur, le bot
            # quittait le Prism pour l'île d'améthyste voisine (mesuré 2026-12-17 : 3 sacs -> +20 seulement).
            self.mine_color, self.dense_color = (color or "any"), quests.dense_color(field)
            # Émeraudes du Quartz Ring : rares, vives (masque emerald normal). Le masque sombre « emerald_dim » visait
            # les tiges vertes des fleurs violettes (mesuré 2026-12-17 : 11 sacs, 0 émeraude).
            self.sparse = (color, field) in (("emerald", "quartz"), ("quartz", "amethyst"))
            self.no_slash = bool(color)
            try:
                r = self.mine()
            finally:
                self.mine_color, self.dense_color = CFG.get("mine_color", "amethyst"), None
                self.no_slash = self.sparse = False
            if r is None:                   # pause ou commande pendant le minage
                return
            if not r:
                step, why = "minage", "délai dépassé"
        t3 = time.time()
        if self.paused or self.quest is not q:
            return                          # interrompu (pause, quest_stop) : le tour ne compte pas
        timing = {"sell_s": round(t1 - t0), "route_s": round(t2 - t1), "mine_s": round(t3 - t2)}
        if step is None:
            q["done"] += 1
            q["fails"] = 0
            q["last"] = {"ok": True, **timing}
            event("QUEST_BAG", field=field, done=q["done"], n=q["n"], **timing)
        else:
            q["fails"] += 1
            q["last"] = {"ok": False, "step": step, "why": why, **timing}
            event("QUEST_FAIL", field=field, step=step, why=why, fails=q["fails"], **timing)
            try:
                os.makedirs("/data/screenshots/quest_fail", exist_ok=True)
                cv2.imwrite(f"/data/screenshots/quest_fail/{time.strftime('%m%d_%H%M%S')}_{field}_{step}.jpg",
                            self.grab(), [cv2.IMWRITE_JPEG_QUALITY, 85])
            except OSError:
                pass
        if q["done"] >= q["n"]:
            event("QUEST_DONE", field=field, done=q["done"], n=q["n"], started=q["started"], color=q.get("color"))
            self.quest = None
        elif q["fails"] >= 3:
            event("QUEST_ABORT", reason="3 échecs de suite", field=field, done=q["done"], n=q["n"])
            self.quest = None
        self.save_quest()
        self.set_state("IDLE")
        self.write_status()

    def on_chat(self, ev):
        """Ligne de chat (réseau ou client) : journalisée ; un avertissement ou un admin fait couper le minage au prochain tick."""
        event("CHAT", **ev)
        why = self.dvm.admin_message(ev) if getattr(self, "dvm", None) else None
        if why:
            self.admin_why = why

    def guard_tick(self):
        """Points 4 et 5 de la règle du 22/12. True si le tick s'arrête là."""
        # hors DVM, la page peut être sur le menu : vérifier l'expulsion avant de cliquer PLAY
        why, self.admin_why = self.admin_why or self.dvm.gone_check(force=not self.dvm.active and not self.paused), None
        if why:
            why = why if isinstance(why, dict) else {"why": why}
            self.dvm.admin_stop(why["why"], doubt=bool(why.get("doubt")))
        self.dvm.mine_state()
        if self.dvm.admin_stopped():
            self.admin_cut = True
            self.dvm.idle_check(stopped=True)
            if not self.paused:
                self.pause("minage coupé : admin ou avertissement (bridge/control/admin_stop)")
                return True
            return False
        if self.admin_cut:                      # Alix a levé la coupure : DVM repart seul, sans autre commande
            self.admin_cut = False
            event("ADMIN_LIFTED")
            inp.release_all()
            self.unpause()
            self.fails, self.quest = 0, None
            self.dvm.ask_resume("coupure levée par Alix")
            self.set_state("IDLE")
            return True
        if self.dvm.given_up():                 # cinq relances de suite sans effet : plus d'essai avant l'accord d'Alix
            self.gave_up = True
            self.dvm.idle_check(stopped=True)
            if not self.paused:
                self.pause("relances épuisées (bridge/control/relances_epuisees)")
                return True
            return False
        if self.gave_up:
            self.gave_up = False
            event("RELAUNCH_AGAIN")
            inp.release_all()
            self.unpause()
            self.fails, self.quest = 0, None
            self.dvm.ask_resume("relances rendues par Alix")
            self.set_state("IDLE")
            return True
        # une connexion refusée compte comme une relance ratée (coupure du jeu, reboot) : cinq essais au plus, 3 par heure dans guard/login.py
        if self.dvm.idle_check():
            why = f"en pause : {self.problem}" if self.paused else ("DVM actif mais bloqué" if self.dvm.active else "DVM arrêté")
            inp.release_all()
            self.unpause()
            self.fails, self.quest = 0, None
            self.dvm.relaunch(why)
            self.set_state("DVM" if self.dvm.active else "IDLE")
            return True
        return False

    PAUSE_FLAG = "/tmp/bot_paused"
    UNKNOWN = "écran inconnu"
    TRANSIENT = (UNKNOWN, "écran figé")         # constats sur l'écran du moment : ils ne valent plus rien après un redémarrage

    def unknown_for(self, now):
        """Secondes d'écran inconnu d'affilée. Compté depuis l'écran lui-même, pas depuis l'état du bot : le 26/12, un état vieux
        de 6 h a mis le bot en pause dès la première image noire, et la pause bloquait le retour par le menu."""
        if now - self.unknown_last > 15:
            self.unknown_t = now
        self.unknown_last = now
        return now - self.unknown_t

    def restore_pause(self):
        """Au démarrage : une pause voulue (commande, connexion, admin) tient d'un processus à l'autre, un constat d'écran non."""
        try:
            with open(self.PAUSE_FLAG, encoding="utf-8") as f:
                why = f.read().strip() or "pause"
        except OSError:
            return
        if why in self.TRANSIENT:
            self.unpause()
            log(f"pause « {why} » d'avant le redémarrage : levée")
            return
        self.paused, self.problem = True, why
        self.set_state("PAUSED")
        log(f"reprise en pause ({why})")

    def unpause(self):
        self.paused, self.problem = False, None
        try:
            os.remove(self.PAUSE_FLAG)
        except OSError:
            pass

    def pause(self, problem=None, ev=None, **data):
        inp.release_all()
        try:
            inp._xdo("mouseup", 1)
        except Exception:
            pass
        self.paused = True
        self.problem = problem
        try:
            with open(self.PAUSE_FLAG, "w") as f:
                f.write(problem or "pause")
        except OSError:
            pass
        if ev:
            event(ev, **data)
        self.set_state("PAUSED")

    # ------------------------------------------------------------ commandes (cmd.txt)
    def read_commands(self):
        p = os.path.join(BRIDGE, "cmd.txt")
        try:
            # Jamais de renommage (fichier monté seul dans deepvale-web) : verrou, lecture, troncature sur place.
            with open(p, "r+", encoding="utf-8") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    lines = f.read().splitlines()
                    if lines:
                        f.seek(0)
                        f.truncate()
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)
        except FileNotFoundError:
            return
        for line in lines:
            line = line.split("#", 1)[0].strip()
            if line:
                self.run_command(line)

    def run_command(self, line):
        parts = line.split()
        op, a = parts[0].lower(), parts[1:]
        log(f"commande : {line}")
        try:
            if op == "pause" and not a:
                if self.dvm.active:
                    self.dvm.stop("pause")
                self.pause("commande pause")
            elif op == "pause" and a == ["brain_test"]:
                # Pause de test du superviseur (phase 6) : réveille le brain, qui doit la lever avec « resume ».
                self.pause("test du superviseur", "PAUSED", reason="brain_test")
            elif op == "resume" and not a and self.dvm.admin_stopped():
                self.dvm.resume_refused()          # la coupure tient : le dire, au lieu de se remettre en pause en silence (23/12 13:44)
            elif op == "resume" and not a:
                self.dvm.allow_relaunch()
                self.gave_up = False
                self.unpause()
                self.fails = 0
                self.set_state("IDLE")
                self.dvm.ask_resume("reprendre")   # sans ça, l'ancienne boucle repart et gêne DVM (23/12 17:14)
            elif op == "reload" and not a:
                log("reload : redémarrage du processus du bot")
                if self.dvm.active:
                    self.dvm.save_learned()        # sinon le compteur du lot et les dépenses repartent d'une copie de 10 min (23/12)
                sys.exit(0)
            elif op == "state" and len(a) == 1 and a[0] in ("IDLE", "GO_FIELD", "MINE", "GO_SELL", "SELL"):
                self.unpause()
                self.set_state(a[0])
            elif op == "hold" and len(a) == 2 and a[1].isdigit() and int(a[1]) <= 5000:
                inp.hold(a[0], int(a[1]))
            elif op == "press" and len(a) == 1:
                inp.press(a[0])
            elif op == "click" and len(a) == 2 and all(x.isdigit() for x in a):
                inp.click(int(a[0]), int(a[1]))
            elif op == "wait" and len(a) == 1 and a[0].isdigit() and int(a[0]) <= 30000:
                time.sleep(int(a[0]) / 1000)
            elif op == "move_to" and len(a) == 1 and a[0] in ("field", "sell"):
                self.unpause()
                self.set_state("GO_FIELD" if a[0] == "field" else "GO_SELL")
            elif op == "snap" and len(a) == 1 and a[0].replace("_", "").replace("-", "").isalnum():
                if not os.path.exists("/tmp/guard/typing"):
                    cv2.imwrite(f"/data/screenshots/{a[0]}.jpg", self.grab(), [cv2.IMWRITE_JPEG_QUALITY, 85])
            elif op == "quest_field" and len(a) in (2, 3) and a[0] in quests.FIELDS and a[1].isdigit() \
                    and 1 <= int(a[1]) <= 50 and (len(a) == 2 or a[2] in ("amethyst", "emerald", "quartz")):
                # 3e argument facultatif : ne miner qu'une couleur, au clic, sans SLASH (le SLASH prend tout).
                self.quest = {"field": a[0], "n": int(a[1]), "done": 0, "fails": 0, "started": now_iso(),
                              "last": None, "color": a[2] if len(a) == 3 else None}
                self.save_quest()
                event("QUEST_START", field=a[0], n=int(a[1]), color=self.quest["color"])
                self.unpause()
                self.set_state("IDLE")
            elif op == "route" and len(a) == 1 and a[0] in quests.FIELDS:
                # Trajet seul vers un champ, puis pause : pour agir ensuite pas à pas (porte, PNJ, exploration).
                self.unpause()
                t0 = time.time()
                ok, why = quests.ROUTES[a[0]](self)
                event("ROUTE", field=a[0], ok=ok, why=why, route_s=round(time.time() - t0))
                self.pause(f"route {a[0]} terminée")
            elif op == "talk" and len(a) == 1 and a[0] in ("flint", "bram"):
                # Comme « route » : sortir de la pause pendant le trajet (sinon nav s'interrompt tout de suite), puis
                # reprendre la pause si on y était (02:14 OK bot actif ; 05:11 « Aborted » bot en pause).
                was_paused = self.paused
                self.unpause()
                try:
                    self.talk_npc(a[0])
                finally:
                    if was_paused:
                        self.pause(f"talk {a[0]} terminé")
            elif op == "quest_stop" and not a:
                if self.quest:
                    event("QUEST_ABORT", reason="quest_stop", **{k: self.quest[k] for k in ("field", "n", "done")})
                self.quest = None
                self.save_quest()
                self.set_state("IDLE")
            elif op == "board" and not a:
                # Panneau TOP MINERS (Homestead) : capture dans bridge/board.jpg, lisible par le brain (Read).
                inp.release_all()
                def _snap(path):
                    cv2.imwrite(path, self.grab())
                r = self.dvm.board(_snap, os.path.join(BRIDGE, "board.jpg"))
                log(f"board : {r}")
            elif op.startswith("dvm_"):
                # Liste blanche (dvm.build) : expressions fixes, arguments validés ; jamais de JS libre.
                if op == "dvm_start":
                    inp.release_all()
                    self.unpause()
                    self.quest = None
                    self.save_quest()
                r = self.dvm.command(op, a)
                if op == "dvm_start":
                    self.set_state("DVM")
                log(f"{op} : {str(r)[:200]}")
            elif op == "chat":
                # Jamais depuis cmd.txt (le brain peut l'écrire). Le chat de l'opérateur passe par /opchat,
                # que seule l'interface web peut écrire, puis par guardd (voir guard/opchat.py).
                event("CMD_INVALID", line=line[:60], reason="chat_disabled")
            else:
                event("CMD_INVALID", line=line[:60])
        except SystemExit:
            raise
        except Exception as e:
            event("CMD_INVALID", line=line[:60], reason=type(e).__name__)

    CFG_WORLD_MAP = tuple(CFG["world_map_icon"])
    route_timeout_s = None          # délai propre à un trajet de quête (quests.ROUTE_TIMEOUT), sinon config

    def talk_npc(self, npc):
        """Va parler à un PNJ (rendre une quête, en prendre une) : E plusieurs fois, captures, gain mesuré.
        Flint : au point d'apparition, trajet TO_FLINT (mesuré le 2026-12-16)."""
        d = "/data/screenshots/npc"
        os.makedirs(d, exist_ok=True)
        before = self.read_money(self.grab())
        if npc == "flint":
            self.go_home(f"PNJ {npc}")
            for dx, dy in quests.TO_FLINT:
                nav.goto(dx, dy, log=lambda m: None)
        else:                       # Bram : forge en bas à gauche du champ du Prism (de jour seulement)
            ok, why = quests.route_prism(self)
            if not ok:
                event("NPC_TALK", npc=npc, ok=False, why=why)
                self.set_state("IDLE")
                return
        time.sleep(0.6)
        found = vision.talk_prompt(self.grab())
        for dx, dy in [(-80, 50)] * 6 + [(-60, -40), (60, 40), (-120, 0), (0, 80)] * 2:
            if found:
                break
            nav.goto(dx, dy, tol=12, max_steps=8, log=lambda m: None)
            time.sleep(0.5)
            found = vision.talk_prompt(self.grab())
        if not found:
            cv2.imwrite(f"{d}/{time.strftime('%H%M%S')}_{npc}_introuvable.jpg", self.grab(), [cv2.IMWRITE_JPEG_QUALITY, 85])
            event("NPC_TALK", npc=npc, ok=False, why="bouton TALK non trouvé")
            self.set_state("IDLE")
            return
        stamp = time.strftime("%H%M%S")
        cv2.imwrite(f"{d}/{stamp}_{npc}_0.jpg", self.grab(), [cv2.IMWRITE_JPEG_QUALITY, 85])
        for i in range(1, 5):
            inp.press("e")
            time.sleep(1.6)
            cv2.imwrite(f"{d}/{stamp}_{npc}_{i}.jpg", self.grab(), [cv2.IMWRITE_JPEG_QUALITY, 85])
        # Pas d'Échap : sans dialogue ouvert, il ouvre le menu pause du jeu. La récompense arrive ~1-2 s après le
        # dernier E (mesuré 2026-12-17 : +1.300 lu 1 s trop tôt) : relire l'argent jusqu'à 5 s.
        after = None
        for _ in range(10):
            time.sleep(0.5)
            after = self.read_money(self.grab())
            if after is not None and before is not None and after != before:
                break
        delta = (after - before) if (before is not None and after is not None) else None
        event("NPC_TALK", npc=npc, ok=True, money_before=before, money_after=after, delta=delta, snaps=f"npc/{stamp}_{npc}_*.jpg")
        self.set_state("IDLE")

    # ------------------------------------------------------------ écrans hors jeu
    def handle_menus(self, img):
        """Gère titre / connexion / choix du serveur / chargement. True si on n'est pas en jeu."""
        import login  # templates de guard (lecture seule) ; aucune saisie ici
        if vision.browser_crash_page(img):
            # « Aw, Snap! » : l'onglet du jeu a planté (vu le 2026-12-16 21:13, manque de mémoire dans le conteneur).
            self.was_in_game = False
            self.location = "menu"
            event("BROWSER_CRASH")
            if self.dvm.active:
                self.dvm.tab_crash("page « Aw, Snap! » (onglet planté)")
            try:
                os.makedirs("/data/screenshots/exits", exist_ok=True)
                cv2.imwrite(f"/data/screenshots/exits/{time.strftime('%m%d_%H%M%S')}_crash.jpg", img,
                            [cv2.IMWRITE_JPEG_QUALITY, 85])
            except OSError:
                pass
            inp.click(*CFG.get("crash_reload_xy", (898, 365)))
            time.sleep(8)
            return True
        k = login.screen_kind(img)
        joining = login.score(img, "joining") >= 0.85
        if (joining or k != "other") and self.was_in_game:
            # Sortie de jeu inattendue (expulsion ? coupure ?) : garder l'écran pour l'analyser.
            self.was_in_game = False
            try:
                os.makedirs("/data/screenshots/exits", exist_ok=True)
                cv2.imwrite(f"/data/screenshots/exits/{time.strftime('%m%d_%H%M%S')}_{k}.jpg", img,
                            [cv2.IMWRITE_JPEG_QUALITY, 85])
            except OSError:
                pass
            event("LEFT_GAME", screen=("joining" if joining else k))
        if joining:
            self.location = "loading"
            time.sleep(3)
            return True
        if k == "title":
            self.location = "menu"
            inp.click(640, 284)
            time.sleep(3)
            return True
        if k == "login":
            self.location = "menu"
            r = guard("login")
            log(f"connexion automatique : {r.get('ok')} {r.get('reason')}")
            if not r.get("ok") and r.get("reason") != "no_login_screen":
                self.pause("LOGIN_REQUIRED", "LOGIN_REQUIRED", reason=r.get("reason"))
                self.set_state("LOGIN_REQUIRED")
            return True
        if k == "server_select":
            self.location = "menu"
            x, y = CFG["server_join_xy"][CFG["server"]]
            inp.click(x, y)
            log(f"JOIN serveur {CFG['server']}")
            time.sleep(5)
            return True
        return False

    def in_game(self, img):
        pct, conf = vision.bag_fill(img)
        hud = vision.match(img, "hud_bag_icon", (0, 0, 60, 50))[0] if vision.tpl("hud_bag_icon") is not None else 1.0
        return conf >= 0.9 and hud >= 0.7

    # ------------------------------------------------------------ navigation par repères
    def goto_landmark(self, name, offset=(0, 0), thr=0.75, tries=3):
        """Va au repère (template) + décalage. Re-détecte après chaque tentative."""
        for _ in range(tries):
            img = self.grab()
            pos, score = vision.find(img, name, thr)
            if pos is None:
                return False
            dx = pos[0] + offset[0] - vision.CHAR[0]
            dy = pos[1] + offset[1] - vision.CHAR[1]
            if abs(dx) < 16 and abs(dy) < 16:
                return True
            nav.goto(dx, dy, max_steps=40, log=lambda m: log("nav " + m))
        img = self.grab()
        pos, _ = vision.find(img, name, thr)
        return pos is not None and abs(pos[0] + offset[0] - vision.CHAR[0]) < 24 \
            and abs(pos[1] + offset[1] - vision.CHAR[1]) < 24

    def legs(self, legs):
        for dx, dy in legs:
            ok, rx, ry = nav.goto(dx, dy, max_steps=70, log=lambda m: log("nav " + m))
            if not ok:
                log(f"segment ({dx},{dy}) incomplet, reste ({rx:.0f},{ry:.0f})")

    def servo(self, name, offset, thr, tol=18, rounds=8):
        """Asservissement visuel : amène le personnage à (repère + offset), en re-détectant le repère
        à chaque tour (pas de dérive). Renvoie True si arrivé, False si repère perdu ou pas assez proche."""
        last = None
        for _ in range(rounds):
            time.sleep(CFG["camera_settle_s"])      # la caméra suit le personnage avec retard
            pos, _ = vision.find(self.grab(), name, thr)
            if pos is None:
                # Repère perdu tout près du but : c'est le personnage qui le masque (pierres de gué, plateforme).
                return last is not None and max(abs(last[0]), abs(last[1])) < CFG["servo_occlusion_px"]
            dx = pos[0] + offset[0] - vision.CHAR[0]
            dy = pos[1] + offset[1] - vision.CHAR[1]
            last = (dx, dy)
            if abs(dx) <= tol and abs(dy) <= tol:
                return True
            # Pas courts : on re-mesure le repère souvent.
            k = min(1.0, 160 / max(abs(dx), abs(dy)))
            nav.goto(dx * k, dy * k, tol=10, max_steps=14, log=lambda m: log("nav " + m))
        return False

    def in_field(self, img):
        return vision.purple_ratio(img) > CFG["in_field_purple"]

    def see(self, img):
        """Repères visibles (nom -> position)."""
        L = CFG["landmarks"]
        out = {}
        for name, thr in (("stones", L["stones_thr"]), ("board", L["board_thr"]), ("sell_platform", L["platform_thr"])):
            pos, _ = vision.find(img, name, thr)
            if pos is not None:
                out[name] = pos
        return out

    def go_field(self):
        """Champ > pierres de gué > tableau (point M) > sinon téléportation au point d'apparition."""
        L = CFG["landmarks"]
        self.ensure_zoom()
        teleported = False
        blind_done = False
        for _ in range(CFG["route_rounds"]):
            img = self.grab()
            if self.in_field(img):
                return True
            seen = self.see(img)
            if "stones" in seen:
                if self.servo("stones", L["stones_west"], L["stones_thr"]):
                    self.legs([tuple(L["stones_to_field"])])
                continue
            # Sur la plateforme, le tableau est ~200 px au-dessus du personnage ; au point d'apparition, à côté.
            at_platform = "board" in seen and vision.CHAR[1] - seen["board"][1] > CFG["platform_board_dy"]
            if "board" in seen and (not at_platform or teleported):
                at_mid = self.servo("board", L["board_to_mid"], L["board_thr"])
                if "stones" not in self.see(self.grab()):
                    if at_mid and not blind_done:
                        blind_done = True          # nuit : gué invisible, trajet à l'aveugle depuis M
                        log("gué non reconnu depuis M : trajet à l'aveugle")
                        self.legs([tuple(v) for v in L["mid_to_field_blind"]])
                    else:
                        self.legs([tuple(L["mid_nudge_field"])])
                continue
            if at_platform:
                # Trajet à pied depuis la plateforme peu fiable (mesuré) : départ du point d'apparition,
                # d'où le champ est à ~21 s. Une seule fois par trajet.
                self.go_home("champ")
                teleported = True
                continue
            self.go_home("perdu")
            teleported = True
        return False

    def ensure_zoom(self):
        """Dézoom maximal (échelle des templates). La téléportation et la connexion remettent le zoom à ~x1,5."""
        inp.move_mouse(640, 360)
        for _ in range(CFG["zoom_out_clicks"]):
            inp._xdo("click", 5)
            time.sleep(0.04)
        time.sleep(0.6)

    def go_home(self, why="perdu"):
        """Téléportation au point d'apparition (carte du monde -> THE HOMESTEAD), puis dézoom."""
        log(f"téléportation au point d'apparition ({why})")
        if why == "perdu" and self.lost_snaps < 30:
            # Capture pour comprendre a posteriori pourquoi aucun repère n'était reconnu.
            self.lost_snaps += 1
            try:
                os.makedirs("/data/screenshots/lost", exist_ok=True)
                cv2.imwrite(f"/data/screenshots/lost/{time.strftime('%H%M%S')}_{self.state}.jpg", self.grab(),
                            [cv2.IMWRITE_JPEG_QUALITY, 80])
            except OSError:
                pass
        x, y = CFG["world_map_icon"]
        inp.click(x, y)
        time.sleep(1.3)
        x, y = CFG["world_map_homestead"]
        inp.click(x, y)
        time.sleep(3)
        self.ensure_zoom()
        self.homes += 1
        event("TELEPORT_HOME", n=self.homes, why=why)

    def explore(self, want=None):
        """Perdu (aucun repère) : spirale carrée croissante, arrêt dès qu'un repère (ou le champ) est visible.
        Reprend où la spirale s'était arrêtée au tour suivant."""
        legs = CFG["explore_spiral"]
        for _ in range(3):
            dx, dy = legs[self.spiral_i % len(legs)]
            self.spiral_i += 1
            nav.goto(dx, dy, tol=20, max_steps=10, log=lambda m: None)
            time.sleep(CFG["camera_settle_s"])
            img = self.grab()
            if self.see(img) or self.in_field(img) or vision.sell_prompt(img)[0] is not None:
                log(f"repère retrouvé après exploration ({self.spiral_i} segments)")
                self.spiral_i = 0
                return True
        return False

    def seek_prompt(self):
        """Petits pas autour de la position courante jusqu'à voir le bouton SELL ORE."""
        for dx, dy in CFG["sell_seek"]:
            nav.goto(dx, dy, tol=6, max_steps=3, log=lambda m: None)
            time.sleep(CFG["camera_settle_s"])
            if vision.sell_prompt(self.grab())[0] is not None:
                return True
        return False

    def go_sell(self):
        """Trajet normal : téléportation au point d'apparition (carte du monde), puis tableau -> zone de vente.
        Sans téléportation seulement si le tableau ou la plateforme sont déjà visibles."""
        L = CFG["landmarks"]
        self.ensure_zoom()
        for _ in range(CFG["route_rounds"]):
            img = self.grab()
            if vision.sell_prompt(img)[0] is not None:
                return True
            seen = self.see(img)
            if "board" in seen:
                # Zone de vente cartographiée le 2026-12-16 : tableau + (-67..-39, +190..+228).
                if self.servo("board", L["board_to_platform"], L["board_thr"], tol=10):
                    time.sleep(CFG["camera_settle_s"])
                    if vision.sell_prompt(self.grab())[0] is not None or self.seek_prompt():
                        return True
                continue
            if "sell_platform" in seen:
                if self.servo("sell_platform", L["on_platform"], L["platform_thr"], tol=10):
                    time.sleep(CFG["camera_settle_s"])
                    if vision.sell_prompt(self.grab())[0] is not None or self.seek_prompt():
                        return True
                continue
            self.go_home("vente")
        return False

    # ------------------------------------------------------------ minage et vente
    def try_slash(self):
        """Compétence SLASH (touche 1, apprise de Flint) : un coup sur 5 cases. Mesuré : un sac de 20 en ~2 s.
        Renvoie True si le sac a progressé."""
        if not CFG.get("slash_key"):
            return False
        before = vision.bag_fill(self.grab())[0]
        inp.press(CFG["slash_key"])
        self.slashes += 1
        t0 = time.time()
        while time.time() - t0 < CFG.get("slash_wait_s", 2.6):
            time.sleep(0.4)
            pct, conf = vision.bag_fill(self.grab())
            if conf >= 0.9 and pct >= 100:
                break
        after, conf = vision.bag_fill(self.grab())
        if conf >= 0.9:
            self.bag_pct = after
        return conf >= 0.9 and after > before

    def mine(self):
        t_end = time.time() + CFG["mine_timeout_s"]
        no_target = 0
        slash_fail = 0
        last_slash = 0
        moves = 0               # déplacements « SLASH sans effet » depuis le dernier progrès du sac
        pct_seen = self.bag_pct or 0
        while time.time() < t_end:
            self.read_commands()
            if self.paused or self.state != "MINE" or stop_requested():
                return None
            img = self.grab()
            pct, conf = vision.bag_fill(img)
            if conf >= 0.9:
                self.bag_pct = pct
            self.read_money(img)
            if (conf >= 0.9 and pct >= 100) or vision.bag_full_banner(img)[0]:
                return True
            if conf >= 0.9 and pct > pct_seen:
                pct_seen, moves = pct, 0
            if moves >= 3 and not self.sparse:
                # Mesuré le 2026-12-17 : quand le trajet finit hors du champ (gué, rebord au-dessus du Quartz Ring),
                # le bot enchaînait 7 déplacements pendant ~2 min. Après 3 sans progrès, on rend la main (échec).
                log("minage abandonné : 3 déplacements sans progrès du sac (hors du champ ?)")
                return False
            if not self.no_slash and (time.time() - last_slash >= CFG.get("slash_cooldown_s", 10.5)
                                      or slash_fail == 0 and last_slash == 0):
                last_slash = time.time()
                if self.try_slash():
                    slash_fail = 0
                    continue
                slash_fail += 1
                if slash_fail >= 2:
                    # Deux SLASH sans effet hors recharge : trop peu de cristaux ici (bord du champ, nuit).
                    c = vision.field_centroid(img, self.mine_color)
                    if c is not None:
                        dx, dy = c[0] - vision.CHAR[0], c[1] - vision.CHAR[1]
                        k = min(1.0, 140 / max(1, abs(dx), abs(dy)))
                        if max(abs(dx), abs(dy)) > 40:
                            log(f"SLASH sans effet : vers le cœur du champ ({dx * k:+.0f},{dy * k:+.0f})")
                            moves += 1
                            nav.goto(dx * k, dy * k, tol=15, max_steps=6, log=lambda m: None)
                    slash_fail = 0
                    last_slash = 0          # retenter tout de suite après le déplacement
                continue
            targets = vision.crystal_targets(img, self.mine_color)
            if self.dense_color:
                targets = vision.dense_only(img, targets, self.dense_color)
            if self.sparse:
                # Émeraudes du Quartz Ring (mesuré 2026-12-17) : on ne mine que ce qui touche le personnage. Clic à
                # 38 px : +2 quartz ; collé (~20 px) et 3 s de clic : +3 émeraudes. Donc : s'approcher, puis tenir.
                far = vision.dense_only(img, vision.crystal_targets(img, self.mine_color, radius=420), self.dense_color)
                if far and moves < 6:
                    x, y = far[0]
                    dx, dy = x - vision.CHAR[0], y - vision.CHAR[1]
                    d = max(1.0, (dx * dx + dy * dy) ** 0.5)
                    if d > 30:
                        k = (d - 20) / d
                        log(f"émeraude à {d:.0f} px : approche ({dx * k:+.0f},{dy * k:+.0f})")
                        nav.goto(dx * k, dy * k, tol=12, max_steps=4, log=lambda m: None)
                        moves += 1
                        continue
                    targets = [(x, y)]
            if not targets:
                no_target += 1
                if no_target > 3:
                    # Plus de cristaux autour : avancer un peu plus loin dans le champ.
                    nav.goto(*CFG["mine_shift"][no_target % len(CFG["mine_shift"])], max_steps=6, log=lambda m: None)
                time.sleep(0.5)
                continue
            no_target = 0
            # Un cristal à la fois : pointeur posé, clic maintenu (mesuré : ~54 s pour 20, contre 263 s
            # en balayant plusieurs cristaux pendant un même appui).
            x, y = targets[0]
            inp.move_mouse(x, y)
            time.sleep(0.08)
            inp._xdo("mousedown", 1)
            try:
                time.sleep(3.0 if self.sparse else CFG["mine_hold_s"])
            finally:
                inp._xdo("mouseup", 1)
            self.write_status()
        # Sac de 300 : à l'échéance, un sac à moitié plein vaut mieux vendu qu'abandonné.
        return (self.bag_pct or 0) >= 50

    def sell(self):
        units = round((self.bag_pct or 0) * CFG["bag_size"] / 100)
        money_before = self.read_money(self.grab())
        inp.press("e")
        t0 = time.time()
        # Vente à 16/s (SALES CHUTE niveau 2) : 300 cristaux = ~19 s.
        while time.time() - t0 < 15 + CFG["bag_size"] / 10:
            img = self.grab()
            pct, conf = vision.bag_fill(img)
            if conf >= 0.9 and pct == 0:
                self.bag_pct = 0
                self.units_sold += units
                for _ in range(3):
                    time.sleep(0.4)
                    self.read_money(self.grab())
                before, after = money_before, self.money
                amount = (after - before) if (before is not None and after is not None) else None
                self.last_sale = {"ts": now_iso(), "units": units, "amount": amount}
                event("SOLD", units=units, coins=amount, money=after)
                return True
            time.sleep(0.5)
        return False

    # ------------------------------------------------------------ boucle
    def dvm_tick(self):
        """DVM joue : le bot lit le chat, publie les vraies valeurs et surveille (dvm.Supervisor.poll)."""
        if self.state != "DVM":
            self.set_state("DVM")
        self.dvm.allow_light(self.net is not None and self.net.live())
        img = self.grab()
        self.opchat_tick(img)
        if self.in_game(img):
            self.chat_tick(img)
        st = self.dvm.poll()
        if st:
            self.money = st.get("coins", self.money)
            if st.get("bagCap"):
                self.bag_pct = round(100 * (st.get("bag") or 0) / st["bagCap"])
        if not self.dvm.active:
            # DVM_FAIL : retour à la boucle vision.
            log("DVM inactif : retour à la boucle vision")
            self.unpause()
            self.set_state("IDLE")
            return
        if time.time() - self._status_t > 2:
            self.write_status()
        time.sleep(1)

    def check_frozen(self, img):
        sig = vision.frame_signature(img)
        self.sigs = (self.sigs + [sig])[-CFG["frozen_frames"]:]
        if len(self.sigs) == CFG["frozen_frames"] and all(np.array_equal(sig, s) for s in self.sigs[:-1]):
            return True
        return False

    def fail(self, what):
        self.fails += 1
        log(f"échec {what} ({self.fails}/{CFG['max_recoveries']})")
        if self.fails >= CFG["max_recoveries"]:
            now = time.time()
            self.stuck_times = [t for t in self.stuck_times if now - t < 3600] + [now]
            if len(self.stuck_times) > CFG["max_stuck_recoveries_per_hour"]:
                # Trop de blocages dans l'heure : vrai problème, on s'arrête et on attend.
                self.pause(f"STUCK: {what}", "STUCK", where=what, state=self.state, recovered=False)
                self.set_state("STUCK")
                return
            # Récupération automatique : téléportation au point d'apparition, puis reprise du cycle.
            event("STUCK", where=what, state=self.state, recovered=True,
                  recoveries_last_hour=len(self.stuck_times))
            self.fails = 0
            try:
                self.go_home("STUCK")
            except nav.Aborted:
                pass
            self.set_state("IDLE")

    def goal_tick(self):
        """Étapes finales de l'objectif : ni minage, ni reprise automatique, ni routine. Un avertissement ou une expulsion coupe aussi la dépense."""
        why, self.admin_why = self.admin_why or self.dvm.gone_check(force=True), None
        if why:
            why = why if isinstance(why, dict) else {"why": why}
            self.dvm.admin_stop(why["why"], doubt=bool(why.get("doubt")))
        cut = "avertissement, expulsion ou demande d'un admin" if self.dvm.admin_stopped() else None
        try:
            there = self.goal.step(cut=cut, paused=self.paused)
        except Exception as e:                  # l'heure limite est vérifiée en tête de step : une erreur ne bloque jamais l'arrêt
            log(f"objectif : {type(e).__name__} {e}")
            time.sleep(5)
            return
        self.dvm.mine_state()
        img = self.grab()
        if there:
            self.opchat_tick(img)
            if self.in_game(img):
                self.was_in_game = True
                self.chat_tick(img)
        elif not self.paused:
            self.handle_menus(img)              # navigateur relancé : retour en jeu par les menus, rien d'autre
        if time.time() - self._status_t > 2:
            self.write_status()
        time.sleep(1)

    def tick(self):
        self.read_commands()
        self.goal.sample()
        if self.race.s["phase"] != "bilan":     # un seul générateur à la fois
            self.goal.daily()
        self.race.tick()
        if stop_requested():
            if self.dvm.active:
                self.dvm.stop("STOP")
            elif self.goal.running():
                self.goal.js_stop()
            if not self.paused:
                self.pause("STOP")
            self.dvm.idle_check(stopped=True)
            self.dvm.mine_state(cut="stop")
            time.sleep(2)
            return
        if self.goal.running() or self.goal.watch():
            self.goal_tick()
            return
        if self.guard_tick():
            return
        self.dvm.watchdog(self.paused)
        if self.dvm.active:
            self.dvm_tick()
            return
        if self.dvm.resume and not self.paused and self.dvm.try_resume():
            # onglet planté / navigateur relancé : DVM et le mode argent repartent seuls dès le retour en jeu
            inp.release_all()
            self.set_state("DVM")
            return
        if self.paused:
            img = self.grab()
            self.opchat_tick(img)
            seen = self.in_game(img)
            if seen:
                self.chat_tick(img)
            if self.problem == self.UNKNOWN and (seen or self.handle_menus(img)) and self.problem == self.UNKNOWN:
                event("SCREEN_BACK", screen="jeu" if seen else "menu")      # le jeu ou son menu est revenu : cette pause n'a plus de raison
                self.unpause()
                self.set_state("IDLE")
                return
            if time.time() - self._status_t > 2:
                self.write_status()          # l'interface doit voir la pause
            time.sleep(1)
            return
        img = self.grab()
        if self.check_frozen(img) and self.in_game(img):     # hors du jeu (navigateur qui se relance), une image fixe est normale
            self.pause("écran figé", "UNKNOWN_SCREEN", reason="frozen")
            return
        if self.handle_menus(img):
            return
        if not self.in_game(img):
            self.location = None
            if self.unknown_for(time.time()) > 30:
                self.pause(self.UNKNOWN, "UNKNOWN_SCREEN")
            time.sleep(1)
            return
        self.was_in_game = True
        self.opchat_tick(img)
        self.chat_tick(img)
        self.novelty.tick(img, zone=self.location or self.state)
        if self.net is not None and self.netstate.snap_wanted:
            # Un objet vient de tomber pour nous (trame mat+) : capture pour le repérer à l'écran.
            name, self.netstate.snap_wanted = self.netstate.snap_wanted, None
            try:
                d = "/data/screenshots/drops"
                os.makedirs(d, exist_ok=True)
                if len(os.listdir(d)) < 200:
                    cv2.imwrite(f"{d}/{time.strftime('%H%M%S')}_{re.sub(r'[^A-Za-z0-9_,-]', '_', name)}.jpg", img,
                                [cv2.IMWRITE_JPEG_QUALITY, 90])
            except OSError:
                pass
        pct, conf = vision.bag_fill(img)
        if conf >= 0.9:
            self.bag_pct = pct
        self.read_money(img)
        self.check_render()
        if self.paused:
            return

        if self.quest:
            self.quest_round()
            return
        if self.state in ("IDLE", "LOGIN_REQUIRED", "UNKNOWN_SCREEN", "STUCK"):
            self.cycle_t0 = self.cycle_t0 or time.time()
            self.set_state("GO_SELL" if (self.bag_pct or 0) >= 100 else "GO_FIELD")
        elif self.state == "GO_FIELD" and "Amethyst Isle" in self.dvm.banned():
            time.sleep(1)               # la boucle vision ne connaît que ce champ, interdit : la reprise automatique relance DVM
        elif self.state == "GO_FIELD":
            if self.go_field():
                self.location, self.fails = "champ_amethyste", 0
                self.set_state("MINE")
            else:
                self.fail("trajet vers le champ")
        elif self.state == "MINE":
            r = self.mine()
            if r:
                event("BAG_FULL")
                self.set_state("GO_SELL")
            elif r is False:
                self.fail("minage (délai dépassé)")
        elif self.state == "GO_SELL":
            if self.go_sell():
                self.location, self.fails = "plateforme_vente", 0
                self.set_state("SELL")
            else:
                self.fail("trajet vers la vente")
        elif self.state == "SELL":
            if self.sell():
                self.sell_fails = 0
                dur = time.time() - (self.cycle_t0 or time.time())
                units = self.last_sale["units"]
                self.cycles = (self.cycles + [(dur, units)])[-50:]
                self.cycle_count += 1
                event("CYCLE_DONE", n=self.cycle_count, seconds=round(dur), units=units)
                self.cycle_t0 = time.time()
                self.set_state("GO_FIELD")
            else:
                # Plateforme souvent occupée par d'autres joueurs : on attend, puis on se repositionne.
                self.sell_fails += 1
                log(f"vente sans effet ({self.sell_fails}/{CFG['max_sell_retries']}), attente puis repositionnement")
                if self.sell_fails >= CFG["max_sell_retries"]:
                    self.sell_fails = 0
                    self.fail("vente")
                else:
                    time.sleep(CFG["sell_retry_wait_s"])
                    nav.goto(0, -60, tol=10, max_steps=4, log=lambda m: None)
                    self.set_state("GO_SELL")
        self.write_status()


def main():
    os.makedirs(BRIDGE, exist_ok=True)
    bot = Bot()
    event("STARTED", version=bot.version)
    bot.restore_pause()
    while True:
        try:
            bot.tick()
        except SystemExit:
            raise
        except nav.Aborted as e:
            log(f"trajet interrompu : {e}")
            if str(e) == "délai du trajet dépassé":
                bot.fail(f"{bot.state} trop long")
            if not bot.paused:
                bot.set_state("IDLE")
        except Exception as e:
            log("erreur : " + "".join(traceback.format_exception_only(type(e), e)).strip())
            bot.fail(f"exception {type(e).__name__}")
            time.sleep(2)


if __name__ == "__main__":
    main()
