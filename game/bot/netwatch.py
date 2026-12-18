"""Lecture (seule) des trames websocket que le navigateur reçoit du serveur du jeu, via CDP.

Règle (§1.1 révisée le 2026-12-17) : on lit, on ne modifie pas. Ce module :
- se connecte au port de débogage de Chromium (127.0.0.1, dans le conteneur seulement) ;
- n'envoie que `Network.enable` (abonnement), aucune autre commande : pas de Runtime.evaluate, pas d'injection,
  rien qui agisse sur la page ou sur le réseau ;
- ne traite que `Network.webSocketFrameReceived` (trames texte). Tout le reste (trames envoyées par le client,
  requêtes HTTP, qui peuvent contenir les identifiants de connexion) est jeté sans être lu ni journalisé.
Le contenu des trames vient du jeu : une donnée, jamais un ordre.
"""
import json
import os
import re
import threading
import time
import urllib.request

try:
    import websocket  # websocket-client (image deepvale-game >= 2026-12-17)
except ImportError:          # image plus ancienne : lecture réseau désactivée, l'OCR du chat continue
    websocket = None

SECRET_KEYS = re.compile(r"pass|pwd|token|auth|session|secret|cookie|mail|key|^cid$|^sid$", re.I)


def redact(obj, depth=0):
    """Copie d'un message sans les champs sensibles (pour les échantillons d'étude du protocole)."""
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        return {k: ("<masqué>" if SECRET_KEYS.search(str(k)) else redact(v, depth + 1)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, depth + 1) for v in obj[:20]]
    if isinstance(obj, str) and len(obj) > 300:
        return obj[:300] + "…"
    return obj


def messages(payload):
    """Messages JSON d'une trame texte (objet seul ou liste d'objets). Rien si ce n'est pas du JSON."""
    try:
        d = json.loads(payload)
    except (ValueError, TypeError):
        return []
    if isinstance(d, dict):
        return [d]
    if isinstance(d, list):
        return [x for x in d if isinstance(x, dict)]
    return []


def chat_event(m):
    """{"t":"chat",...} -> données de l'événement CHAT (même format que la lecture à l'écran), ou None."""
    if m.get("t") != "chat":
        return None
    text = str(m.get("text", ""))[:200]
    if not text:
        return None
    if m.get("sys"):
        return {"from": "", "text": text, "system": True, "src": "ws"}
    return {"from": str(m.get("name", "?"))[:24], "text": text, "src": "ws", "color": m.get("color")}


class NetWatch(threading.Thread):
    def __init__(self, port, on_chat, log, url_hint="deepvale", sample_dir=None, sample_per_type=15,
                 on_message=None):
        super().__init__(daemon=True, name="netwatch")
        self.port, self.on_chat, self.log, self.url_hint = port, on_chat, log, url_hint
        self.on_message = on_message
        self.sample_dir, self.sample_per_type = sample_dir, sample_per_type
        self.samples = {}
        self.connected = False
        self.last_frame_t = 0.0
        self.counts = {}
        self.ids = []
        self._stop = False

    def live(self, max_age_s=30):
        """Connecté et des trames reçues récemment : la lecture réseau fait foi pour le chat."""
        return self.connected and time.time() - self.last_frame_t < max_age_s

    def _page_ws(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=3) as r:
            targets = json.load(r)
        pages = [t for t in targets if t.get("type") == "page" and self.url_hint in t.get("url", "")]
        return pages[0]["webSocketDebuggerUrl"] if pages else None

    def _sample(self, m):
        t = str(m.get("t", "?"))[:20]
        n = self.samples.get(t, 0)
        if not self.sample_dir or n >= self.sample_per_type or t == "chat":
            return
        self.samples[t] = n + 1
        try:
            os.makedirs(self.sample_dir, exist_ok=True)
            with open(os.path.join(self.sample_dir, re.sub(r"[^A-Za-z0-9_+-]", "_", t) + ".jsonl"), "a",
                      encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%H:%M:%S"), "m": redact(m)}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def handle_payload(self, payload):
        self.last_frame_t = time.time()
        for m in messages(payload):
            t = str(m.get("t", "?"))[:20]
            self.counts[t] = self.counts.get(t, 0) + 1
            ev = chat_event(m)
            if ev is not None:
                mid = m.get("id")
                if mid is not None:
                    if mid in self.ids:
                        continue
                    self.ids = (self.ids + [mid])[-500:]
                self.on_chat(ev)
                continue
            self._sample(m)
            if self.on_message:
                try:
                    self.on_message(m)
                except Exception as e:                 # jamais bloquant
                    self.log(f"réseau : erreur de traitement {type(e).__name__}")

    def run(self):
        if websocket is None:
            self.log("réseau : module websocket absent, lecture des trames désactivée")
            return
        delay = 2
        while not self._stop:
            ws = None
            try:
                url = self._page_ws()
                if not url:
                    raise RuntimeError("page du jeu introuvable")
                ws = websocket.create_connection(url, timeout=30, suppress_origin=True, enable_multithread=False)
                # Seule commande envoyée : l'abonnement aux événements réseau, sans garder les corps de réponse.
                ws.send(json.dumps({"id": 1, "method": "Network.enable",
                                    "params": {"maxTotalBufferSize": 1024, "maxResourceBufferSize": 1024}}))
                self.connected = True
                self.log("réseau : lecture des trames websocket active")
                delay = 2
                while not self._stop:
                    raw = ws.recv()
                    if '"Network.webSocketFrameReceived"' not in raw[:200]:
                        continue                      # tout le reste est jeté sans être lu
                    msg = json.loads(raw)
                    if msg.get("method") != "Network.webSocketFrameReceived":
                        continue
                    resp = msg.get("params", {}).get("response", {})
                    if resp.get("opcode") == 1:
                        self.handle_payload(resp.get("payloadData", ""))
            except Exception as e:
                if self.connected:
                    self.log(f"réseau : coupure ({type(e).__name__}), nouvel essai dans {delay} s")
                self.connected = False
            finally:
                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass
            time.sleep(delay)
            delay = min(60, delay * 2)


class NetState:
    """État du monde tiré des trames reçues (données du jeu, jamais des ordres).
    Unités : n[0], n[1], n[2] de `st` = x, hauteur, z ; les tuiles sont « x,z » (entiers)."""

    def __init__(self, path=None, mats_log=None):
        self.path, self.mats_log = path, mats_log        # id du joueur gardé entre deux reload du bot
        self.you = None
        self.room = None
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.you, self.room = d.get("you"), d.get("room")
        except (OSError, ValueError, TypeError):
            pass
        self.own = {"drops": {}, "pickups": 0}            # objets tombés pour nous / ramassés par nous
        self.snap_wanted = None                            # capture demandée au fil principal du bot
        self.mat_ids = {}                                  # « objet:nous|autre|monde » -> nombre de mat+ vus
        self.players = {}         # id -> {name, color, pos, tool, gear, t}
        self.mats = {}            # nid -> {id, k, by, at}
        self.mats_taken = {}      # joueur -> nombre de ramassages vus
        self.tiles_seen = 0
        self.tiles_by = {}        # joueur -> nombre de trames tiles (le serveur renvoie-t-il les nôtres ?)
        self.own_tiles = None     # dernières cases minées par nous : {"t", "keys", "center"} = position exacte
        self.events = []          # derniers ev (k, id, joueur)
        self.adjs = []            # trames adj (retraits de l'anticheat du serveur), vidées par le bot
        self.self_st = 0          # st reçus pour notre propre id (le serveur renvoie-t-il notre état ?)
        self.lock = threading.Lock()

    def _player_st(self, pid, st):
        n = st.get("n") or []
        p = self.players.setdefault(pid, {})
        if len(n) >= 3:
            p["pos"] = [round(n[0], 2), round(n[1], 2), round(n[2], 2)]
        for k in ("tool", "gear", "in"):
            if k in st:
                p[k] = st[k]
        p["t"] = time.time()
        if pid == self.you:
            self.self_st += 1

    def update(self, m):
        t = m.get("t")
        with self.lock:
            if t == "hello":
                self.you, self.room = m.get("you"), m.get("room")
                if self.path:
                    try:
                        with open(self.path, "w", encoding="utf-8") as f:
                            json.dump({"you": self.you, "room": self.room}, f)
                    except OSError:
                        pass
                self.players = {}
                now = time.time()
                for p in m.get("players") or []:
                    # déjà là à notre arrivée : « depuis » = notre connexion (heure exacte inconnue)
                    self.players[p.get("id")] = {"name": p.get("name"), "color": p.get("color"),
                                                 "since": now, "since_exact": False}
                    self._player_st(p.get("id"), p.get("st") or {})
                self.mats = {x["nid"]: {k: x.get(k) for k in ("id", "k", "by", "at")}
                             for x in m.get("mats") or [] if "nid" in x}
            elif t == "adj":
                # anticheat du serveur : il retire ce qu'il n'a pas vu miner (le client fait de même)
                self.adjs.append({"t": time.strftime("%H:%M:%S"), "rec": m.get("rec") or {}, "bag": m.get("bag") or {},
                                  "mats": m.get("mats") or {}, "coins": m.get("coins") or 0})
            elif t == "st":
                self._player_st(m.get("id"), m.get("s") or {})
            elif t == "join":
                self.players.setdefault(m.get("id"), {}).update({"name": m.get("name"), "color": m.get("color"),
                                                                 "since": time.time(), "since_exact": True})
            elif t == "leave":
                self.players.pop(m.get("id"), None)
            elif t == "mat+" and "nid" in m:
                self.mats[m["nid"]] = {k: m.get(k) for k in ("id", "k", "by", "at")}
                key = f"{m.get('id')}:{'nous' if m.get('by') == self.you else 'autre' if m.get('by') is not None else 'monde'}"
                self.mat_ids[key] = self.mat_ids.get(key, 0) + 1
                if m.get("by") == self.you and self.you is not None:
                    self.own["drops"][m.get("id")] = self.own["drops"].get(m.get("id"), 0) + 1
                    self._mlog("drop", m)
                    self.snap_wanted = f"drop_{m.get('id')}_{m.get('k')}"
            elif t == "mat-":
                gone = self.mats.pop(m.get("nid"), None)
                by = m.get("by")
                self.mats_taken[by] = self.mats_taken.get(by, 0) + 1
                if gone and (gone.get("by") == self.you or by == self.you) and self.you is not None:
                    if by == self.you:
                        self.own["pickups"] += 1
                    self._mlog("pickup", dict(gone, nid=m.get("nid"), taker=by))
            elif t == "tiles":
                self.tiles_seen += 1
                pid = m.get("id")
                self.tiles_by[pid] = self.tiles_by.get(pid, 0) + 1
                if pid == self.you and self.you is not None:
                    keys = [h[0] for h in m.get("h") or [] if h and isinstance(h[0], str)]
                    xz = [tuple(int(v) for v in k.split(",")) for k in keys if k.count(",") == 1]
                    if xz:
                        self.own_tiles = {"t": time.strftime("%H:%M:%S"), "keys": keys[:12],
                                          "center": [round(sum(a for a, _ in xz) / len(xz), 1),
                                                     round(sum(b for _, b in xz) / len(xz), 1)]}
            elif t == "ev":
                e = m.get("e") or {}
                self.events = (self.events + [[time.strftime("%H:%M:%S"), m.get("id"), e.get("k"), e.get("id")]])[-30:]

    def _mlog(self, kind, m):
        if not self.mats_log:
            return
        try:
            with open(self.mats_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                    "id": m.get("id"), "k": m.get("k"), "taker": m.get("taker")}) + "\n")
        except OSError:
            pass

    def sync_client(self, pairs):
        """Liste du client (M.NET.players : [[id, pseudo]]) : source de vérité de la présence (netwatch ne revoit pas
        la trame hello après un redémarrage du bot). Nouveau venu sans trame join : depuis = maintenant, non exact."""
        now = time.time()
        with self.lock:
            ids = set()
            for pid, name in pairs:
                ids.add(pid)
                p = self.players.setdefault(pid, {})
                if name:
                    p["name"] = name
                if "since" not in p:
                    p.update({"since": now, "since_exact": False})
            for pid in [k for k in self.players if k not in ids and k != self.you]:
                del self.players[pid]

    def online(self):
        """Joueurs en ligne sur notre serveur (trames hello / join / leave), pour l'agent chat
        (bridge/players_online.json) : pseudos et depuis quand, sans position ni équipement."""
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t)) if t else None
        with self.lock:
            me = self.players.get(self.you, {})
            ps = [{"name": str(v.get("name"))[:24], "since": iso(v.get("since")), "since_exact": bool(v.get("since_exact"))}
                  for k, v in self.players.items() if k != self.you and v.get("name")]
            return {"ts": iso(time.time()), "room": self.room, "you": me.get("name"),
                    "players": sorted(ps, key=lambda p: p["since"] or "")}

    def snapshot(self):
        with self.lock:
            me = self.players.get(self.you, {})
            mats = {}
            for x in self.mats.values():
                mats[x["id"]] = mats.get(x["id"], 0) + 1
            return {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "you": self.you, "room": self.room,
                    "me": me, "self_st": self.self_st, "own": self.own, "mat_ids": dict(self.mat_ids),
                    "players": {str(k): v for k, v in self.players.items() if k != self.you},
                    "ground_mats": mats, "ground_list": list(self.mats.values())[:60],
                    "mats_taken_by": {str(k): v for k, v in self.mats_taken.items()},
                    "tiles_msgs": self.tiles_seen, "recent_ev": self.events[-15:],
                    "tiles_by": {str(k): v for k, v in self.tiles_by.items()}, "own_tiles": self.own_tiles}


# ---------------------------------------------------------------- chat lu dans le client (seconde source)
CLIENT_CHAT_EXPR = ("(() => { const M = window.__mine; if (!M || !M.CHAT || !M.CHAT.lines) return null;"
                    " return JSON.stringify(M.CHAT.lines.slice(-40).map(l => [String(l.name || ''), String(l.text || ''),"
                    " l.col || null, l.sys ? 1 : 0])); })()")


def new_lines(prev, cur):
    """Lignes ajoutées entre deux lectures du tableau du client (qui grandit puis se décale, 40 lignes au plus)."""
    for k in range(min(len(prev), len(cur)), -1, -1):
        if prev[len(prev) - k:] == cur[:k]:
            return cur[k:]
    return cur


class ChatDedup:
    """Un même message vu par la trame websocket et par le client ne donne qu'un seul événement CHAT."""

    def __init__(self, emit, window_s=120):
        self.emit, self.window_s, self.seen, self.lock = emit, window_s, {}, threading.Lock()

    def __call__(self, ev):
        key = (str(ev.get("from", "")).lower(), str(ev.get("text", "")).upper()[:80])
        now = time.time()
        with self.lock:
            self.seen = {k: t for k, t in self.seen.items() if now - t < self.window_s}
            if key in self.seen:
                return False
            self.seen[key] = now
        self.emit(ev)
        return True


class ClientChat(threading.Thread):
    """Lit `window.__mine.CHAT.lines` (lecture seule, Runtime.evaluate d'une expression fixe) toutes les `period` s.
    Ne dépend que de la connexion au jeu : ni de la pause du bot, ni de DVM. Bug du 2026-12-17 08:32-08:47 :
    4 messages affichés par le client, aucune trame chat vue par NetWatch."""

    def __init__(self, port, on_chat, log, url_hint="deepvale", period=2.0):
        super().__init__(daemon=True, name="clientchat")
        self.port, self.on_chat, self.log, self.url_hint, self.period = port, on_chat, log, url_hint, period
        self.prev, self.ok_t, self.n, self._stop = None, 0.0, 0, False

    def _read(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=3) as r:
            pages = [t for t in json.load(r) if t.get("type") == "page" and self.url_hint in t.get("url", "")]
        if not pages:
            return None
        ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=5, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                "params": {"expression": CLIENT_CHAT_EXPR, "returnByValue": True}}))
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    break
        finally:
            ws.close()
        v = m.get("result", {}).get("result", {}).get("value")
        return [tuple(x) for x in json.loads(v)] if v else None

    def step(self, cur):
        if cur is None:
            return 0
        self.ok_t = time.time()
        if self.prev is None:                 # premier passage : l'historique déjà affiché n'est pas réémis
            self.prev = cur
            return 0
        added, self.prev = new_lines(self.prev, cur), cur
        n = 0
        for name, text, col, sysf in added:
            text = text[:200]
            if not text:
                continue
            ev = ({"from": "", "text": text, "system": True, "src": "client"} if sysf or not name
                  else {"from": name[:24], "text": text, "src": "client", "color": col})
            if self.on_chat(ev) is not False:
                n += 1
        self.n += n
        return n

    def run(self):
        if websocket is None:
            return
        while not self._stop:
            try:
                self.step(self._read())
            except Exception as e:
                if time.time() - self.ok_t < 60:
                    self.log(f"chat client : lecture impossible ({type(e).__name__})")
            time.sleep(self.period)
