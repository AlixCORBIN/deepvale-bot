"""Superviseur de DVM (macro de farm dans la page, règle §1.1 mise à jour par Alix le 2026-12-17).

- Le JavaScript injecté vient UNIQUEMENT de /opt/guard/dvm/dvm.js (guard/dvm/, lecture seule pour le brain et le bot).
- Les commandes cmd.txt `dvm_*` sont traduites en expressions FIXES, arguments validés (liste blanche, bornes) et
  encodés en JSON : aucun texte libre n'atteint Runtime.evaluate. Le chat n'a aucun chemin vers ce module.
- Toutes les 10 s : DVM.status() -> bridge/dvm.json, valeurs exactes pour status.json et progress.json.
- Garde-fous : rien gagné pendant 5 min, DVM arrêté seul, ou window.__mine absent -> dvm_stop, DVM_FAIL, retour à la
  boucle vision du bot.
- SHOP_CHECK : quand un article de shop_targets.json devient achetable selon les règles (réserve 2.000, 30 % au plus),
  un événement réveille le brain (une fois par article et par heure).
"""
import json
import signal
import os
import re
import time
import urllib.request

import adminmsg
import longrun

try:
    import websocket
except ImportError:          # tests hors conteneur
    websocket = None

JS_VERSION = "ac-110"   # doit égaler D.version dans guard/dvm/dvm.js
START_S, START_RETRY_S = 90, 10     # démarrage du mode argent : délai de réponse de la page, attente avant le second essai
GATE_GOALS = ("plug", "mount")        # ROOT GATE puis SACRED GATE (objectif fixé par Alix)
FALLBACK_FIELD = "Quartz Ring"   # champ de repli (trajet sûr depuis la Homestead)
JS_PATH = "/opt/guard/dvm/dvm.js"
HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("Quartz Ring", "Amethyst Isle", "Emerald Terrace", "Prism Plateau", "Hot Spring Rocks", "Bamboo Grove",
          "Quartz Cavern", "Obsidian Shelf", "Charred Grove", "Pyrite Steps", "The Sacred Circle")
FIELD_IDS = {"quartz": "Quartz Ring", "amethyst": "Amethyst Isle", "emerald": "Emerald Terrace", "prism": "Prism Plateau",
             "onsen": "Hot Spring Rocks", "bamboo": "Bamboo Grove", "cavern": "Quartz Cavern", "obsidian": "Obsidian Shelf",
             "charred": "Charred Grove", "pyrite": "Pyrite Steps", "sacred": "The Sacred Circle"}   # id du jeu -> nom
IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,23}$")
# option -> (type, min, max)
SET_SPEC = {"field": ("field",), "want": ("ident",), "sellAt": ("float", 0.5, 1.0), "autoBuy": ("bool",),
            "payback": ("int", 600, 86400), "keep": ("int", 2000, 10_000_000), "usePouch": ("bool",),
            "base": ("bool",), "eggs": ("bool",), "enchAbove": ("int", 0, 10_000_000), "enchMax": ("int", 0, 100),
            "fuse": ("bool",), "autoCharms": ("bool",),
            # v2 (2026-12-17) :
            "chaseMeteor": ("bool",), "aimLoss": ("float", 0.0, 0.2), "flameW": ("float", 0.0, 20.0),
            "potionHorizon": ("int", 60, 7200), "benchVisit": ("int", 0, 300), "chalStock": ("int", 0, 5),
            "chalCharms": ("bool",), "boosts": ("idents",),
            # chantier du 22/12 : interrupteurs coupés par défaut (D.optCd…), et les compétences posées
            "optCd": ("bool",), "optFull": ("bool",), "optFlameSell": ("bool",), "optCad": ("bool",), "optSec": ("bool",), "optChamp": ("bool",), "optAlt": ("bool",), "optNoFlame": ("bool",), "optVente": ("bool",), "optMarche": ("bool",), "optPlein": ("int", 0, 2), "planS": ("int", 0, 900), "flameMax": ("int", 0, 100), "walkMax": ("int", 0, 9), "optLeger": ("int", 0, 99), "hot": ("idents",),
            # liste noire de champs (Alix, 18/12) : ids du jeu, exclus du mode argent, des quêtes et des relances
            "banFields": ("fieldids",)}
# Règle d'autonomie du 22/12 : 60 % de l'argent par achat, réserve de 10 % (tenue par DVM.canSpend), remboursement < 24 h
# au gain prudent (convoyeur : la formule de DVM n'est pas réduite, d'où les 60 % de 24 h).
RESERVE, MAX_SHARE = 2000, 0.60
PAYBACK_H = 24
SELL_LV_MAX = 60          # garde-fou de saisie ; le budget (DVM.canSpend) et le remboursement décident
PAYBACK_RAW_S = int(PAYBACK_H * 3600 * 0.6)
STALL_S, STALL_RATIO, STALL_AGAIN_S = 3600, 0.60, 7200      # alerte STALLED : 1 h, 60 % de la prévision
SLOW_CLOCK = 0.60      # vitesse du jeu (temps du jeu / temps réel) : sous 20 images/s le jeu perd du temps ; 0,70 à 0,80 le 23/12, 0,66 avant le correctif du navigateur
# RETRAITS DU SERVEUR (Alix, 22/12, accord du dev) : bug connu au volcan, au Quartz Cavern et au Prism Plateau. Journalisés
# (bridge/losses.jsonl), pas bloquants ; plus de 5 % du gain sur 1 h : champ laissé 1 h. Autre champ : lui seul est interdit.
TOLERATED = ("Obsidian Shelf", "Charred Grove", "Pyrite Steps", "Quartz Cavern", "Prism Plateau")
_W, _P, _G = "white", "purple", "green"
COLORS = {"Quartz Ring": {_W, _P, _G}, "Amethyst Isle": {_P, _W}, "Emerald Terrace": {_G, _W}, "Prism Plateau": {_W, _P, _G},
          "Hot Spring Rocks": {_P, _W}, "Bamboo Grove": {_G, _W}, "Obsidian Shelf": {_P, _G}, "Charred Grove": {_G, _P},
          "Pyrite Steps": {_W, _P, _G}, "Quartz Cavern": {_W}, "The Sacred Circle": {_W}}      # cristaux que donne chaque champ (jeu : FIELDS.mix)
COLOR_BACK_S = 300           # couleur absente du champ joué : le retrait vient d'un champ quitté depuis moins de 5 min
LOSS_GRACE_S = 60            # le client sauvegarde toutes les 10 s : au-delà d'1 min, le retrait vient du champ joué
LOSS_MAX, LOSS_WINDOW_S, LOSS_REST_S = 0.05, 3600, 3600
# Point 4 (Alix, 22/12) : avertissement, expulsion ou message d'un admin -> minage coupé, Alix prévenue, pas de reprise seule.
GONE_RE = re.compile(r"BANNED|KICKED", re.I)
IDLE_S = 600                 # point 5 : rien miné, vendu ou fabriqué par DVM depuis 10 min -> relance
# Cinq relances de suite sans effet : le bot n'essaie plus (Alix, 25/12). Attente avant chacune, puis avant d'abandonner ; elles s'espacent
# pour laisser passer une longue panne. Site du jeu injoignable : on attend qu'il revienne, sans compter de relance.
IDLE_WAITS = (IDLE_S, IDLE_S, 1200, 2400, 3600, 1200)
RELAUNCH_MAX = len(IDLE_WAITS) - 1
AFTER_PAYBACK_H = 72         # mode automatique (après la grande dépense ou la course) : achats remboursés en moins de 72 h, plus de tirages
RACE_SHARE = 0.80            # course aux 15 milliards (Alix, 26/12) : 80 % de l'argent, remboursé en moins de 72 h et avant l'arrivée ; tirages permis (15 %/h)
NO_GAIN_S, NO_MINE_GRACE_S = 300, 90


def field_arg(words):
    name = " ".join(words)
    for f in FIELDS:
        if f.lower() == name.lower():
            return f
    raise ValueError("champ inconnu")


def parse_value(opt, raw):
    """Valeur validée pour dvm_set (lève ValueError sinon)."""
    spec = SET_SPEC.get(opt)
    if spec is None:
        raise ValueError("option interdite")
    kind = spec[0]
    if kind == "field":
        return field_arg(raw)
    if kind == "fieldids":
        if not 0 <= len(raw) <= len(FIELD_IDS) or not all(x in FIELD_IDS for x in raw):
            raise ValueError("champ inconnu (ids : " + " ".join(FIELD_IDS) + ")")
        return sorted(set(raw))
    if kind == "idents":          # liste d'identifiants (filtrée sur M.CONSUMABLES dans la page)
        if not 0 <= len(raw) <= 20 or not all(IDENT.match(x) for x in raw):
            raise ValueError("liste invalide")
        return list(raw)
    if len(raw) != 1:
        raise ValueError("une seule valeur")
    v = raw[0]
    if kind == "ident":
        if not IDENT.match(v):
            raise ValueError("identifiant invalide")
        return v
    if kind == "bool":
        if v.lower() not in ("true", "false", "1", "0", "on", "off"):
            raise ValueError("booléen invalide")
        return v.lower() in ("true", "1", "on")
    num = float(v) if kind == "float" else int(v)
    if not spec[1] <= num <= spec[2]:
        raise ValueError("hors bornes")
    return num


def build(op, args):
    """Commande dvm_* -> expression JavaScript fixe (arguments validés et encodés en JSON). ValueError si refusée."""
    J = json.dumps
    if op == "dvm_stop" and not args:
        return "window.DVM && window.DVM.stop(), 'ok'"
    if op == "dvm_status" and not args:
        return "window.DVM ? window.DVM.status() : 'NODVM'"
    if op == "dvm_upgrade" and not args:
        return "window.DVM && window.DVM.upgrade(), 'ok'"
    if op == "dvm_upgrade" and len(args) == 1 and args[0].isdigit() and 1 <= int(args[0]) <= SELL_LV_MAX:
        return f"(window.DVM.upTo = {int(args[0])}, 'ok')"      # fait par DVM à son prochain passage à la base
    if op == "dvm_set" and args and args[0] == "boosts":
        val = parse_value("boosts", args[1:])
        return f"(window.DVM.boosts = {J(val)}.filter(k => window.__mine.CONSUMABLES[k]), JSON.stringify(window.DVM.boosts))"
    if op == "dvm_set" and args and args[0] == "banFields":
        val = parse_value("banFields", args[1:])
        return f"(window.DVM.banned = new Set({J(val)}), JSON.stringify([...window.DVM.banned]))"
    if op == "dvm_set" and len(args) >= 2:
        opt, val = args[0], parse_value(args[0], args[1:])
        return f"(window.DVM[{J(opt)}] = {J(val)}, 'ok')"
    if op == "dvm_money_preview" and not args:
        return "JSON.stringify(window.DVM.moneySetup(false))"
    if op == "dvm_fields" and not args:
        return "JSON.stringify(window.DVM.fields())"
    if op == "dvm_potionplan" and not args:
        return "JSON.stringify(window.DVM.potionPlan())"
    if op == "dvm_lot" and len(args) == 1 and args[0].isdigit() and int(args[0]) <= 30000:
        return f"(window.DVM.lot = {int(args[0])}, 'ok')"       # gros lot de charms ; ce qui reste est gardé dans dvm_learned.json
    if op == "dvm_fetch" and len(args) == 2 and IDENT.match(args[0]) and args[1].isdigit() and 1 <= int(args[1]) <= 2000:
        return f"(window.__mine.MATS[{J(args[0])}] ? (window.DVM.fetch = {{k: {J(args[0])}, n: {int(args[1])}}}, 'ok') : 'matière inconnue')"
    if op == "dvm_budget" and not args:
        return "JSON.stringify(window.DVM.budget())"
    if op == "dvm_craft" and len(args) == 2 and IDENT.match(args[0]) and args[1].isdigit() and 1 <= int(args[1]) <= 100:
        return f"(window.DVM.craft = {{[{J(args[0])}]: {int(args[1])}}}, window.DVM.total = false, window.DVM.craftDone = {{}}, JSON.stringify(window.DVM.plan()))"
    if op == "dvm_fortool" and 1 <= len(args) <= 5 and all(IDENT.match(a) for a in args):
        return f"JSON.stringify(window.DVM.forTool(...{J(args)}))"
    if op == "dvm_optimize" and len(args) == 1 and IDENT.match(args[0]):
        return f"JSON.stringify(window.DVM.optimize({J(args[0])}))"
    raise ValueError("commande dvm refusée")


CLOCK_JS = "(() => { const M = window.__mine; return M && M.gameTime ? [M.gameTime(), performance.now() / 1000, M.FPS ? M.FPS.val : 0].join(' ') : ''; })()"


class CDP:
    def __init__(self, port=9222):
        self.port = port

    def eval(self, expr, timeout=20, wait=False):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=3) as r:
            pages = json.load(r)
        page = next((p for p in pages if p.get("type") == "page" and "deepvale" in p.get("url", "")), None)
        if page is None:
            raise RuntimeError("page du jeu introuvable")
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                "params": {"expression": expr, "returnByValue": True, "awaitPromise": bool(wait)}}))
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    break
        finally:
            ws.close()
        res = m.get("result", {})
        if "exceptionDetails" in res:
            ex = res["exceptionDetails"]
            raise RuntimeError("exception JS : " + str((ex.get("exception") or {}).get("description") or ex.get("text", ""))[:160])
        return res.get("result", {}).get("value")


CGROUP = "/sys/fs/cgroup"


def mem_share():
    """Part de la mémoire du conteneur utilisée (cgroup), 0 si elle est illisible."""
    try:
        cur, mx = (open(os.path.join(CGROUP, "memory." + n)).read().strip() for n in ("current", "max"))
        return int(cur) / int(mx)
    except (OSError, ValueError, ZeroDivisionError):
        return 0.0


def kill_browser():
    """Arrête proprement le processus principal de Chromium (SIGTERM) ; session.sh le relance (keep) avec le même
    profil. Rien d'autre n'est touché."""
    if os.environ.get("PYTEST_CURRENT_TEST"):      # 22/12 10:47 : des tests lancés dans le conteneur du jeu ont coupé le vrai navigateur
        return 0
    n = 0
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            args = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        if any(a == b"--user-data-dir=/data/chromium-profile" for a in args) and not any(a.startswith(b"--type=") for a in args):
            try:
                os.kill(int(pid), signal.SIGTERM)
                n += 1
            except OSError:
                pass
    return n


class Supervisor:
    def __init__(self, bridge, event, log, cdp=None):
        self.bridge, self.log = bridge, log
        self._event = event
        self.cdp = cdp or CDP()
        self.flag = os.path.join(bridge, "dvm_active.json")
        self.active, self.field = False, None
        self.status = None
        self.t_status = 0
        self.t_progress = time.time()
        self.prog_key = None
        self.no_mine_since = None
        self.reinjected_t = 0
        self.shop_seen = {}
        self.t_learned, self.lot_on = time.time(), False
        self.quest_wait, self.quest_retry = None, {}
        self.settings = {}
        self.t_replan, self.manual_field_until = 0.0, 0.0
        self.retry_t = 0.0
        self.reinjects = []
        self.on_turn_in = None
        self.bad_fields = {}            # champ -> fin de mise à l'écart (trajet bloqué), gardé dans dvm_active.json
        self.money = False              # mode argent voulu (dvm_money on), gardé dans dvm_active.json
        self.money_hold = None          # quête qui suspend le mode argent (rapporte plus) : {"quest", "field"}
        self.drops_seen, self.t_reject = 0, 0.0
        self.t_gate = time.time()          # dernier essai d'ouverture d'une porte payante (objectif ROOT GATE)
        self.boot_t = time.time()                 # au démarrage, la page peut mettre minutes à se connecter
        self.resume = None              # onglet planté ou navigateur relancé : {"field", "since", "why"}, relance auto
        self.crashes = []               # heures des plantages d'onglet (TAB_CRASH), pour le redémarrage préventif
        self.t_mem, self.t_restart = 0.0, 0.0
        self.want = JS_VERSION          # version attendue dans la page
        self.sale_t = []
        self.t_resume_try, self.lot_on = 0.0, False
        self.admin_seen, self.t_mine, self.mine = {}, 0.0, None
        self.last_tol = (0.0, None)     # dernier passage dans un champ toléré : (heure, champ)
        self.bag_seen, self.ban_sent = None, None
        self.hours_left = None          # heures avant l'objectif du classement (goal.py, branché par bot.py)
        self.after_goal = lambda: False # mode automatique : règles d'achat d'après l'objectif (race.py, auto)
        self.racing = lambda: False     # course aux 15 milliards en cours (race.py)
        self.race_lines = lambda: []    # lignes du compte rendu de 20 h
        self.marks = lambda: {}         # étape de l'objectif, pour la page d'état
        self.server_up = longrun.server_up
        self.down, self.paybacks = False, {}
        self.net_live = lambda: False   # lecture des trames du serveur active (branché par bot.py)
        self.act_key, self.t_act, self.t_idle = None, time.time(), 0.0
        self.net_err, self.t_err = "", 0.0
        self.goal = None                # achat visé (dvm_goal <id>) : matières gardées et préparées, achat automatique
        self.t_goal, self.t_watch, self._plan_seen = 0.0, 0.0, None
        self.watch = self._load_watch()
        self.idle_n = self.watch["relances"]      # relances de suite sans effet : un redémarrage du bot ne remet pas le compte à zéro
        self.t_spend = time.time() - 3300   # routine dépenses : premier passage 5 min après le démarrage
        try:
            d = json.load(open(self.flag))
            self.active, self.field = bool(d.get("active")), d.get("field")
            self.settings = {k: v for k, v in (d.get("settings") or {}).items() if isinstance(v, list)}
            self.bad_fields = {k: float(v) for k, v in (d.get("bad_fields") or {}).items()
                               if k in FIELDS and isinstance(v, (int, float))}
            self.money = bool(d.get("money"))
            g = d.get("goal")
            self.goal = g if isinstance(g, str) and IDENT.match(g) else None
            r = d.get("resume")
            if isinstance(r, dict) and r.get("field") in FIELDS:
                self.resume = {"field": r["field"], "since": float(r.get("since") or time.time()), "why": str(r.get("why"))[:80]}
            self.crashes = [float(t) for t in d.get("crashes") or [] if isinstance(t, (int, float))][-20:]
        except (OSError, ValueError):
            pass

    def _save(self):
        tmp = self.flag + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"active": self.active, "field": self.field, "settings": self.settings,
                       "bad_fields": {k: v for k, v in self.bad_fields.items() if v > time.time()},
                       "money": self.money, "goal": self.goal, "resume": self.resume,
                       "crashes": [t for t in self.crashes if t > time.time() - 86400],
                       "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, f)
        os.replace(tmp, self.flag)

    def inject(self):
        src = open(JS_PATH, encoding="utf-8").read()
        r = self.cdp.eval(src + "\n;typeof window.DVM === 'object' && typeof window.DVM.status === 'function' ? 'ok' : 'non'")
        if r != "ok":
            raise RuntimeError("injection sans effet")
        m = re.search(r"\bD\.version = '([\w.-]{1,20})'", src)
        if m:                                    # macro modifiée sur le disque avant le rechargement du bot : c'est elle qui tourne (boucle de réinjection le 23/12)
            self.want = m[1]
        self.log("DVM injecté depuis guard/dvm/dvm.js")

    def ensure(self):
        """DVM présent et à la bonne version dans la page ; sinon arrêter l'ancienne boucle et réinjecter."""
        if self.cdp.eval("window.DVM && window.DVM.version || ''") != self.want:
            # Ancienne version (ou absente) : arrêter sa boucle avant de réinjecter, sinon deux boucles tourneraient.
            self.cdp.eval("(window.DVM && window.DVM.on && window.DVM.stop && window.DVM.stop(), 'ok')")
            for _ in range(90):              # la boucle finit son étape puis passe en phase « idle »
                if self.cdp.eval("!window.DVM || window.DVM.phase === 'idle' || window.DVM.phase === undefined") is True:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("l'ancienne boucle DVM ne s'arrête pas")
            time.sleep(2)
            self.inject()

    def banned(self):
        """Champs interdits : dvm_set banFields, et champs touchés par un retrait non toléré (seule Alix les retire de
        rejected_fields.json)."""
        return {FIELD_IDS[i] for i in self.settings.get("banFields", []) if i in FIELD_IDS} | set(self.rejected())

    def rejected(self):
        """Champs normaux touchés par un retrait du serveur : {nom: heure du dernier}."""
        try:
            d = json.load(open(os.path.join(self.bridge, "rejected_fields.json"), encoding="utf-8"))
            return {k: float(v) for k, v in d.items() if k in FIELDS and k not in TOLERATED}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def safe_field(self, avoid=None):
        """Champ de repli autorisé ; en dernier recours un champ toléré."""
        for f in (FALLBACK_FIELD, "Amethyst Isle", "Emerald Terrace", "Hot Spring Rocks", "Bamboo Grove") + TOLERATED:
            if f != avoid and self.field_ok(f):
                return f
        return FALLBACK_FIELD

    def field_ok(self, f, now=None):
        return f in FIELDS and f not in self.banned() and self.bad_fields.get(f, 0) <= (now or time.time())

    def start_patient(self, field):
        """start(), avec un second essai si la page ne répond pas : juste après une injection, le choix d'équipement la fige 13 à 26 s
        (24/12 20:09 : délai de 20 s dépassé, DVM abandonné alors qu'il allait partir)."""
        try:
            return self.start(field)
        except Exception as e:
            if "timed out" not in str(e).lower() and "timeout" not in type(e).__name__.lower():
                raise
            self.log(f"démarrage de DVM : page figée ({str(e)[:60]}), second essai")
            time.sleep(START_RETRY_S)
            return self.start(field)

    def start(self, field):
        if self.admin_stopped():
            raise RuntimeError("minage coupé : avertissement, expulsion ou message d'un admin (bridge/control/admin_stop) ; seule Alix le lève")
        if field not in FIELDS or field in self.banned():
            field = self.safe_field()
        if self.cdp.eval("typeof window.__mine") != "object":
            raise RuntimeError("window.__mine absent")
        self.ensure()
        try:
            # retraits déjà dans la page : déjà signalés ; seuls les nouveaux comptent
            self.drops_seen = int(self.cdp.eval("window.DVM && window.DVM.drops ? window.DVM.drops.length : 0") or 0)
        except (TypeError, ValueError):
            self.drops_seen = 0
        J = json.dumps
        self.cdp.eval(f"(window.DVM.field = {J(field)}, window.DVM.keep = Math.max(window.DVM.keep || 0, {RESERVE}), "
                      f"window.DVM.maxShare = {self.share()}, window.DVM.enchAbove = 0, window.DVM.payback = {PAYBACK_RAW_S}, "
                      f"window.DVM.goal = {J(self.goal)}, 'ok')")
        self.apply_settings()
        self.load_learned(field)
        self.apply_rules()
        self.sync_banned(force=True)
        if self.money:
            only = self.money_hold["field"] if self.money_hold and self.field_ok(self.money_hold.get("field")) else None
            # le mode argent choisit champ et équipement AVANT le départ (sinon le champ change en plein trajet)
            self.cdp.eval(f"(window.DVM.money(true, {J(only)}), window.DVM.on || window.DVM.start(), 'ok')", timeout=START_S)
        else:
            self.cdp.eval("(window.DVM.start(), 'ok')")
        self.active, self.field, self.resume = True, field, None
        self.t_progress, self.prog_key, self.no_mine_since = time.time(), None, None
        self._save()
        self.event("DVM_START", field=field)

    def share(self):
        return RACE_SHARE if self.racing() else MAX_SHARE

    def apply_rules(self):
        """Règles d'achat du moment, posées dans la macro : à chaque départ, et dès que la course commence ou finit."""
        js = f"window.DVM.maxShare = {self.share()}, window.DVM.noDraw = {json.dumps(self.after_goal())}, "
        if self.after_goal():
            js += f"window.DVM.eggs = false, window.DVM.enchAbove = 0, window.DVM.lot = 0, window.DVM.payback = {int(AFTER_PAYBACK_H * 3600 * 0.6)}, "
        try:
            self.cdp.eval(f"(window.DVM && ({js}'ok'))")
        except Exception as e:
            self.log(f"règles d'achat non posées ({str(e)[:80]})")

    def apply_settings(self):
        for k, v in list(self.settings.items()):      # nos réglages d'abord (ils gagnent sur ceux du navigateur)
            try:
                self.cdp.eval(build("dvm_set", [k] + v))
            except ValueError:
                self.settings.pop(k, None)

    def prepare(self):
        """Étapes finales (goal.py) : macro présente avec ses réglages et ses mesures, sans rien lancer (jamais de minage)."""
        if self.cdp.eval("window.DVM && window.DVM.version || ''") == self.want:
            return
        self.ensure()
        field = self.field if self.field_ok(self.field) else self.safe_field()
        self.cdp.eval(f"(window.DVM.field = {json.dumps(field)}, 'ok')")
        self.apply_settings()
        self.load_learned(field)
        self.cdp.eval("(window.DVM.money(true), 'ok')", timeout=START_S)

    def unban(self, fid):
        """Rend un champ interdit après un retrait. Seule Alix le décide : accepté pendant le traitement d'un de ses messages
        (operator_override, posé par le watcher du brain) et si ce message nomme le champ."""
        name, rej = FIELD_IDS[fid], self.rejected()
        try:
            p = os.path.join(self.bridge, "control", "operator_override")
            order = str(json.load(open(p, encoding="utf-8")).get("order") or "").lower() if time.time() - os.path.getmtime(p) < 3600 else ""
        except (OSError, ValueError, AttributeError):
            order = ""
        key = name.lower().replace("the ", "")
        if key not in order:
            self.event("DVM_CMD", op="dvm_unban", result=f"refusé : aucun message d'Alix en cours ne nomme {name}")
            return "refusé"
        if name in rej:
            rej.pop(name)
            p = os.path.join(self.bridge, "rejected_fields.json")
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(rej, f)
            os.replace(p + ".tmp", p)
            self.sync_banned(force=True)
            self.t_replan = 0
        self.event("FIELD_UNBANNED", field=name)
        self.notify(f"{name} est de nouveau permis, d'après ton message. Un nouveau retrait l'interdirait encore.")
        return "ok"

    def sync_banned(self, force=False, now=None):
        """Liste noire de la page = champs interdits + champs mis à l'écart (la fin d'une mise à l'écart y rend le champ)."""
        now, no = now or time.time(), self.banned()
        ids = sorted(i for i, n in FIELD_IDS.items() if n in no or self.bad_fields.get(n, 0) > now)
        if force or ids != self.ban_sent:
            self.cdp.eval(f"(window.DVM.banned = new Set({json.dumps(ids)}), 'ok')")
            self.ban_sent = ids

    def board(self, grab, save_path):
        """Panneau TOP MINERS : DVM marche jusqu'au panneau et l'ouvre (E), capture, fermeture, reprise de DVM."""
        was, field = self.active, self.field
        if was:
            self.cdp.eval("(window.DVM.stop(), 'ok')")
            for _ in range(90):
                if self.cdp.eval("window.DVM.phase === 'idle'") is True:
                    break
                time.sleep(1)
        self.ensure()
        r = self.cdp.eval("window.DVM.boardGo()", timeout=120, wait=True)
        if r == "ok":
            time.sleep(0.8)
            grab(save_path)
            self.cdp.eval("window.DVM.boardClose()")
        self.event("BOARD_SNAP", ok=r == "ok", path="bridge/board.jpg" if r == "ok" else None, why=None if r == "ok" else r)
        if was:
            self.active = False
            self.start(field or "Quartz Ring")
        return r

    def buy(self, item, scout=False):
        """dvm_buy <id> : achat d'un outil, sac ou tenue par le chemin d'un joueur (DVM.buyGo), puis reprise de DVM.
        Contrôles faits par DVM.buyCheck avant de bouger et juste avant d'acheter : id connu, pas déjà acheté, boutique
        gérée, matériaux, 30 % de l'argent au plus, réserve de 2.000 pièces. Résultat : BUY_OK ou BUY_FAIL (raison)."""
        if not isinstance(item, str) or not IDENT.match(item):
            raise ValueError("identifiant invalide")
        J = json.dumps
        was, field = self.active, self.field       # avant ensure() : une réinjection arrête l'ancienne boucle
        self.ensure()
        why = self.cdp.eval(f"(window.DVM.scouting = {J(scout)}, (r => (window.DVM.scouting = false, r))"
                            f"(window.DVM.buyCheck({J(item)})))")
        if why:
            self.event("BUY_FAIL", id=item, why=str(why)[:160])
            if was and self.cdp.eval("!!(window.DVM && window.DVM.on)") is not True:
                self.active = False
                self.start(field or self.safe_field())
            return f"refusé : {why}"
        if was:
            self.cdp.eval("(window.DVM.stop(), 'ok')")
            for _ in range(90):
                if self.cdp.eval("window.DVM.phase === 'idle'") is True:
                    break
                time.sleep(1)
        try:
            try:
                raw = self.cdp.eval(f"window.DVM.buyGo({J(item)}, {J(scout)})", timeout=300, wait=True)
            except RuntimeError as e:
                raw = json.dumps({"ok": False, "why": str(e)})
            try:
                r = json.loads(raw) if isinstance(raw, str) else {}
            except ValueError:
                r = {}
            if r.get("ok") and scout:
                self.event("BUY_SCOUT", id=item, front=r.get("front"))
            elif r.get("ok"):
                self.event("BUY_OK", id=item, name=str(r.get("name"))[:40], cost=r.get("cost"),
                           before=r.get("before"), after=r.get("after"))
            else:
                self.event("BUY_FAIL", id=item, why=str(r.get("why") or raw)[:160])
            self.save_learned()          # présentoirs appris
        finally:
            self.go_home()
            if was:
                self.active = False
                self.start(field or self.safe_field())
        return "ok" if r.get("ok") else f"échec : {r.get('why')}"

    def loss_field(self, field, adj=None, now=None):
        """Champ à qui imputer un retrait. Une couleur que le champ joué ne donne pas vient forcément d'un champ d'avant : le
        dernier joué (5 min) qui donne ces couleurs, toléré ou non (22/12 : du vert du Charred Grove avait fait interdire le
        Sacred Circle, tout blanc). Couleurs possibles ici : le champ joué, sauf champ toléré quitté depuis moins d'1 min."""
        now = now or time.time()
        got = {c for k in ("rec", "bag") for c, n in ((adj or {}).get(k) or {}).items() if isinstance(n, (int, float)) and n > 0}
        if got and field in COLORS and not got <= COLORS[field]:
            past = sorted(((t, f) for f, t in self.watch["recent"].items() if f != field and now - t < COLOR_BACK_S and got <= COLORS.get(f, set())), reverse=True)
            return past[0][1] if past else field
        t, last = self.last_tol
        if field in TOLERATED or not last or now - t >= LOSS_GRACE_S:
            return field
        return last if got <= COLORS[last] else field

    @staticmethod
    def loss_size(adj):
        """Cristaux perdus : le record et le sac racontent le même retrait (le plus grand des deux), les pièces s'il
        est déjà vendu, ou la perte vue par la page."""
        tot = lambda k: sum(n for n in ((adj or {}).get(k) or {}).values() if isinstance(n, (int, float)) and n > 0)
        return round(max(tot("rec"), tot("bag"), (adj or {}).get("coins") or 0, (adj or {}).get("perdu") or 0))

    def server_loss(self, adj, phase=None, field=None, now=None):
        """Retrait du serveur (règle du 22/12) : journalisé, jamais d'arrêt. Champ toléré : on continue, sauf si les pertes
        dépassent 5 % du gain sur 1 h (champ laissé 1 h). Autre champ : interdit, lui seul, et on continue ailleurs."""
        now, st = now or time.time(), self.status or {}
        field, n = self.loss_field(field or st.get("field") or self.field, adj, now), self.loss_size(adj)
        self.t_reject = now
        w = self.watch
        w["losses"] = [x for x in w["losses"] if now - x[0] < LOSS_WINDOW_S] + [[round(now), field, n]]
        lost, mined = sum(x[2] for x in w["losses"]), sum(x[1] for x in w["mined"] if now - x[0] < LOSS_WINDOW_S)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)), "field": field, "n": n, "phase": phase, "lost_1h": lost, "mined_1h": mined,
               "boosts": {"field": [b for b in st.get("boost") or [] if b.get("left")], "buffs": st.get("buffs") or {}},
               "adj": {k: v for k, v in adj.items() if k != "t"}}
        try:
            with open(os.path.join(self.bridge, "losses.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            self.log(f"retrait non journalisé : {e}")
        for name in ("losses.jsonl", "DEPENSES.md"):
            try:
                longrun.trim(os.path.join(self.bridge, name), 4_000_000, 2000)
            except OSError as e:
                self.log(f"archive {name} : {e}")
        self.event("SERVER_LOSS", **{k: v for k, v in rec.items() if k not in ("ts", "adj")})
        if field in TOLERATED:
            if lost <= LOSS_MAX * mined or self.bad_fields.get(field, 0) > now:
                self._save_watch()
                return
            self.bad_fields[field] = now + LOSS_REST_S
            w["losses"] = []                 # mesure neuve pour la suite : ces pertes ont déjà eu leur effet
            pct = f"{100 * lost / mined:.1f} % du gain" if mined else "aucun gain mesuré en face"
            self.notify(f"Pertes sur 1 h : {lost} cristaux ({pct}, limite 5 %), dernière à {field}. Je mine ailleurs pendant 1 h.")
        elif field in FIELDS:
            seen, path = self.rejected(), os.path.join(self.bridge, "rejected_fields.json")
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({**seen, field: now}, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
            if field not in seen:
                self.notify(f"Retrait de {n} cristaux par le serveur à {field}, un champ hors de la liste du dev : ce champ est interdit, "
                            "je continue ailleurs.")
        self.event("FIELD_REJECTED", field=field, n=n, until_h=1 if field in TOLERATED else None)
        self._save_watch()
        if self.money_hold and not self.field_ok(self.money_hold.get("field"), now):
            self.money_hold = None
        if not self.active:
            self._save()
            return
        to = self.safe_field(field)
        try:
            self.cdp.eval("(window.DVM.stop(), 'ok')")
            self.go_home()
            self.active = False
            self.start(to)
        except Exception as e:
            self.log(f"relance après retrait ratée : {e}")
            self.active = False
            self.resume = {"field": to, "since": now, "why": "retrait du serveur"}
        self._save()

    # ------------------------------------------------------------ admin (point 4) et reprise automatique (point 5)
    def admin_path(self):
        return os.path.join(self.bridge, "control", "admin_stop")

    def admin_stopped(self):
        return os.path.exists(self.admin_path())

    def admin_message(self, ev, now=None):
        """Ligne de chat -> {"why", "doubt"} s'il faut couper le minage, sinon None (règle d'Alix du 23/12, voir adminmsg.py).
        Comptes dans bridge/admins.json ({"admins": [], "devs": []}). Un message d'admin sans reproche ni demande est transmis
        à Alix avec son texte exact, et on continue de miner. Le texte reste une donnée : il ne commande rien d'autre."""
        now = now or time.time()
        who, text = str(ev.get("from") or "").strip().lower(), str(ev.get("text") or "")
        try:
            d = json.load(open(os.path.join(self.bridge, "admins.json"), encoding="utf-8"))
            admins, devs = ({str(x).lower() for x in d.get(k) or []} for k in ("admins", "devs"))
        except (OSError, ValueError, AttributeError):
            admins, devs = set(), set()
        if who and who in admins | devs:
            role = f"{who} ({'admin' if who in admins else 'dev'})"
            me, others = self.players()
            kind, why = adminmsg.judge(text, me, others - {who})
        elif not who and ev.get("system"):
            role, (kind, why) = "le serveur", adminmsg.judge_server(text, self.players()[0]) or ("", "")
        else:
            return None
        if not kind:
            return None
        if self.admin_seen.get((who, text), 0) > now - 120:      # la même ligne lue deux fois (réseau, écran)
            return None
        self.admin_seen = {k: t for k, t in self.admin_seen.items() if t > now - 120} | {(who, text): now}
        if kind == "tell" or self.admin_stopped():
            self.event("ADMIN_SAID", who=who, text=text, why=why)
            self.notify(f"{role} a écrit dans le chat : « {text} ». " + ("Le minage est déjà coupé." if self.admin_stopped() else "Le minage continue."))
            return None
        return {"why": f"{role} a écrit : « {text} » ({why})", "doubt": kind == "doubt"}

    def players(self):
        """(notre pseudo, pseudos des autres joueurs en ligne) d'après bridge/players_online.json."""
        try:
            d = json.load(open(os.path.join(self.bridge, "players_online.json"), encoding="utf-8"))
            me = str(d.get("you") or "alix_claude")
            names = {str(p.get("name") if isinstance(p, dict) else p).lower() for p in d.get("players") or []}
        except (OSError, ValueError, AttributeError):
            me, names = "alix_claude", set()
        return me, names - {me.lower()}

    def gone_check(self, now=None, force=False):
        """Fermeture par le serveur (NET.err du client : compte banni, expulsé) -> raison, une fois par nouvelle erreur."""
        now = now or time.time()
        if not force and now - self.t_err < 3:
            return None
        self.t_err = now
        try:
            err = self.cdp.eval("(() => { const N = window.__mine && window.__mine.NET; return N && N.gone ? String(N.err || '') : ''; })()")
        except Exception:
            return None
        err = err if isinstance(err, str) else ""
        old, self.net_err = self.net_err, err
        return f"le serveur nous a sortis : {err[:80]}" if err != old and GONE_RE.search(err) else None

    def admin_stop(self, why, doubt=False):
        """Coupe le minage jusqu'à l'accord d'Alix (admin_stop retiré : le bot repart seul). doubt : on lui demande son avis tout de suite."""
        if self.admin_stopped():
            return
        os.makedirs(os.path.dirname(self.admin_path()), exist_ok=True)
        with open(self.admin_path(), "w", encoding="utf-8") as f:
            json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "why": why, "doubt": doubt}, f, ensure_ascii=False)
        self.resume = None
        self.stop(reason="admin")
        self.event("ADMIN_ALERT", why=why, doubt=doubt)
        if doubt:
            self.notify(f"J'AI UN DOUTE, MINAGE COUPÉ : {why}. Est-ce que ça nous vise ? Si non, écris « reprends le minage ». Si oui, dis-moi quoi changer.")
        else:
            self.notify(f"MINAGE COUPÉ : {why}. Rien ne repart sans toi : écris « reprends le minage », ou supprime bridge/control/admin_stop.")

    def ask_resume(self, why, now=None):
        """Demande à DVM de repartir (« reprendre », coupure levée) : try_resume le fait au tick suivant, au lieu de l'ancienne boucle."""
        now = now or time.time()
        if self.active or self.admin_stopped() or self.given_up():
            return
        self.resume = {"field": self.field if self.field_ok(self.field, now) else self.safe_field(), "since": now, "why": why}
        self.t_resume_try, self.t_act = 0.0, now
        self._save()                         # un redémarrage juste après ne perd pas la reprise

    def given_up_path(self):
        return os.path.join(self.bridge, "control", "relances_epuisees")

    def given_up(self):
        return os.path.exists(self.given_up_path())

    def allow_relaunch(self):
        """Accord d'Alix : les relances repartent de zéro."""
        try:
            os.remove(self.given_up_path())
        except OSError:
            pass
        self._count_relaunch(0)

    def give_up(self, why, now=None):
        """Cinq relances de suite sans effet : plus aucun essai, page d'état en erreur, jusqu'à l'accord d'Alix (fichier retiré)."""
        if self.given_up():
            return
        os.makedirs(os.path.dirname(self.given_up_path()), exist_ok=True)
        with open(self.given_up_path(), "w", encoding="utf-8") as f:
            json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "why": why, "relances": self.idle_n}, f, ensure_ascii=False)
        self.stop(reason="relances épuisées")
        self.resume = None
        self._save()
        self.event("RELAUNCH_LIMIT", n=self.idle_n, why=why)
        self.notify(f"J'ARRÊTE D'ESSAYER : {self.idle_n} relances de suite sans effet ({why}). La page d'état reste en erreur. Quand le problème est réglé, "
                    "écris « reprends le minage », ou supprime bridge/control/relances_epuisees.")

    def mine_state(self, cut=None, now=None):
        """bridge/status/mine_state.json, toutes les 20 s, pour la page d'état surveillée de l'extérieur (status/status.py) : heure du dernier
        cristal miné, coupure en cours, étape de l'objectif, son heure et celle de la reprise. Ni texte du chat, ni pseudo, ni argent."""
        now = now or time.time()
        if now - self.t_mine < 20:
            return
        self.t_mine = now
        p = os.path.join(self.bridge, "status", "mine_state.json")
        if self.mine is None:
            try:
                d = json.load(open(p, encoding="utf-8"))
                self.mine = [d["n"], float(d["mined"])]
            except (OSError, ValueError, KeyError, TypeError):
                self.mine = [None, 0.0]
        try:
            n = self.cdp.eval("(() => { const S = window.__mine && window.__mine.state; return S && S.rec ? Math.round(Object.keys(S.rec)"
                              ".filter(k => k !== 'crits').reduce((a, k) => a + (+S.rec[k] || 0), 0)) : -1; })()")
        except Exception:
            n = -1
        if isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0:
            if self.mine[0] is not None and n > self.mine[0]:
                self.mine[1] = now
            self.mine[0] = n
        cut = cut or ("admin" if self.admin_stopped() else "relances" if self.given_up() else None)
        m = self.marks()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"ts": now, "mined": self.mine[1], "n": self.mine[0], "cut": cut, "goal": m.get("goal"), "hit": m.get("hit"), "since": m.get("since"),
                           "billions": m.get("billions")}, f)
            os.replace(p + ".tmp", p)
        except OSError as e:
            self.log(f"page d'état : {e}")

    def resume_refused(self, now=None):
        """« resume » reçu pendant une coupure admin : rien ne repart, Alix est prévenue de la marche à suivre (une fois par 10 min)."""
        now = now or time.time()
        if now - getattr(self, "_refus_t", 0) < 600:
            return
        self._refus_t = now
        try:
            why = json.load(open(self.admin_path(), encoding="utf-8")).get("why") or "raison inconnue"
        except (OSError, ValueError, AttributeError):
            why = "raison inconnue"
        self.event("RESUME_REFUSED", why=why)
        self.notify(f"Reprise refusée : le minage est coupé par la règle admin ({why}). Le bouton « reprendre » ne lève pas cette coupure. "
                    "Pour relancer : écris « reprends le minage », ou supprime bridge/control/admin_stop.")

    def idle_check(self, stopped=False, now=None):
        """Rien miné, vendu ni fabriqué PAR DVM depuis 10 min, sans STOP ni coupure admin : True = relancer (voir relaunch)."""
        now = now or time.time()
        if stopped or self.admin_stopped():
            self.t_act = now
            self._count_relaunch(0)
            return False
        if now - self.t_idle < 30:
            return False
        self.t_idle = now
        try:
            key = self.cdp.eval("(() => { const M = window.__mine, S = M && M.state, D = window.DVM; if (!S) return ''; const sum = o => "
                                "Object.values(o || {}).reduce((a, b) => a + (+b || 0), 0); return [Math.round(S.coinsAll || 0), sum(S.rec), "
                                "sum(S.bag), D && D.crafted || 0, D && D.drawn || 0].join(); })()")
        except Exception:
            key = None
        if self.active and isinstance(key, str) and key and key != self.act_key:
            # relance réussie = quelque chose a augmenté ; une page neuve remet des compteurs de DVM à zéro, ce n'est pas un progrès
            old, new = ([float(x or 0) for x in str(k or "").split(",")] for k in (self.act_key, key))
            if self.act_key is not None and any(b > a for i, (a, b) in enumerate(zip(old, new)) if i != 2):
                self._count_relaunch(0)
            self.act_key, self.t_act = key, now
        if now - self.t_act < IDLE_WAITS[min(self.idle_n, RELAUNCH_MAX)]:
            return False
        up = self.server_up()
        if not up:                           # coupure du jeu : ce n'est pas une relance ratée, on attend son retour
            if not self.down:
                self.event("GAME_DOWN")
            self.down, self.t_act = True, now - IDLE_WAITS[min(self.idle_n, RELAUNCH_MAX)] + 60
        elif self.down:
            self.event("GAME_BACK")
        return up

    def _count_relaunch(self, n):
        if n != self.idle_n or n != self.watch["relances"]:
            self.idle_n = self.watch["relances"] = n
            self._save_watch()

    def relaunch(self, why, now=None):
        """Reprise automatique : DVM relancé depuis la Homestead ; page absente, ou deuxième essai de suite sans effet :
        navigateur relancé, puis try_resume repart dès le retour en jeu. Cinq essais de suite au plus (IDLE_WAITS), un message par heure."""
        now = now or time.time()
        if self.idle_n >= RELAUNCH_MAX:
            self.give_up(why)
            return
        back, self.down = self.down, False   # retour d'une coupure du jeu : page neuve tout de suite
        self.t_act = now
        self._count_relaunch(self.idle_n + 1)
        field = self.field if self.field_ok(self.field, now) else self.safe_field()
        mins, how = IDLE_S // 60, "DVM relancé"
        if self.active:
            self.stop(reason="reprise automatique")
        try:
            live = self.cdp.eval("(() => { const M = window.__mine; return !!(M && M.state && M.NET && M.NET.live); })()") is True
        except Exception:
            live = False
        self.resume = {"field": field, "since": now, "why": "reprise automatique"}
        if live and self.idle_n < 2 and not back:
            try:
                self.go_home()
                self.start(field)
                self.resume = None
            except Exception as e:
                how = f"relance ratée ({str(e)[:80]}), nouvel essai en cours"
        elif self.idle_n >= 2 or back:
            kill_browser()
            how = "navigateur relancé, DVM repart au retour en jeu"
        else:
            how = "retour en jeu par les menus, puis DVM"
        self._save()
        self.event("AUTO_RESUME", why=why, field=field, n=self.idle_n, how=how)
        a = self.watch["alerts"]
        if now - a.get("auto_resume", 0) >= 3600:
            a["auto_resume"] = now
            self._save_watch()
            self.notify(f"Reprise automatique : rien miné, vendu ni fabriqué depuis {mins} min ({why}). {how[0].upper() + how[1:]}, champ {field}.")

    # ------------------------------------------------------------ messages, alerte STALLED, compte rendu
    def event(self, kind, /, **kw):
        """Transmet l'événement et garde ce qui sert au compte rendu du jour."""
        day = getattr(self, "watch", {}).get("day") if hasattr(self, "watch") else None
        if day is not None:
            if kind == "QUEST_TURNED_IN":
                day["quests"].append([kw.get("quest"), kw.get("reward") or 0])
            elif kind == "BUY_OK":
                day["buys"].append(str(kw.get("name") or kw.get("id")))
        self._event(kind, **kw)

    def notify(self, text):
        """Message pour Alix dans l'onglet Messages (bridge/outbox)."""
        try:
            d = os.path.join(self.bridge, "outbox")
            os.makedirs(d, exist_ok=True)
            # heure lue une seule fois : à cheval sur deux secondes, un message passait avant le précédent ; même milliseconde : la suivante
            ms = int(time.time() * 1000)
            while os.path.exists(p := os.path.join(d, f"{time.strftime('%Y%m%dT%H%M%S', time.localtime(ms // 1000))}-bot{ms % 1000:03d}.json")):
                ms += 1
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": text}, f, ensure_ascii=False)
            os.replace(p + ".tmp", p)
        except OSError as e:
            self.log(f"message non déposé : {e}")

    def _load_watch(self):
        base = {"sellLv": 0, "relances": 0, "samples": [], "clk": [], "mined": [], "losses": [], "recent": {}, "quests": {}, "goal": None, "alerts": {}, "day": {"quests": [], "buys": [], "coins": None, "t": None}, "report": None}
        try:
            d = json.load(open(os.path.join(self.bridge, "stall_state.json"), encoding="utf-8"))
            base.update({k: v for k, v in d.items() if k in base and isinstance(v, type(base[k]) if base[k] is not None else object)})
        except (OSError, ValueError, AttributeError):
            pass
        return base

    def watchdog(self, paused=False, now=None):
        """Toutes les minutes, DVM actif ou non : gain réel contre prévision, quêtes figées, compte rendu de 20 h."""
        now = now or time.time()
        if now - self.t_watch < 60:
            return
        self.t_watch = now
        if self.active:
            try:
                self.sync_banned(now=now)
            except Exception as e:
                self.log(f"liste noire non envoyée : {e}")
        w, st = self.watch, (self.status or {}) if self.active else {}
        try:
            total = float(self.cdp.eval("window.__mine && window.__mine.state ? Math.round(window.__mine.state.coinsAll || 0) : 0") or 0)
        except Exception:
            total = 0
        if paused:                      # pause voulue : la mesure repart de zéro à la reprise ; le compte rendu de 20 h part quand même
            w["samples"], w["quests"], w["goal"] = [], {}, None
            self._daily(w, total, now)
            self._save_watch()
            return
        lv = st.get("sellLv")                          # convoyeur acheté, quel que soit le chemin (routine, commande, à la main)
        if isinstance(lv, int) and lv > 0:
            if w["sellLv"] and lv > w["sellLv"]:
                w["day"]["buys"].append(f"convoyeur {lv}")
            w["sellLv"] = lv
        last = w["samples"][-1] if w["samples"] else None
        pred = (st.get("coinsPerS") or 0) * 3600 or (last[2] if last else 0)
        if total > 0:
            if last and total < last[1]:
                w["samples"] = []
            # lot de charms en cours : ce temps à la table est voulu, ni le gain ni les quêtes ne sont « figés »
            draw = st.get("phase") == "base" and (st.get("lot") or 0) > 0
            if draw:
                for q in list(w["quests"].values()) + ([w["goal"]] if w.get("goal") else []):
                    q["t"] = now
            w["samples"].append([round(now), total, 0 if draw else round(pred)])
            clk = self._clock()
            if clk and 0 < clk[0] < 1.5:
                w["clk"].append([round(now), clk[0]])
            self._history(st, total, pred, now, clk)
        w["clk"] = [x for x in w["clk"] if now - x[0] <= STALL_S]
        w["samples"] = [x for x in w["samples"] if now - x[0] <= STALL_S + 300]
        self._stall_income(w, now)
        self._stall_clock(w, now)
        self._stall_quests(w, st, now)
        self._daily(w, total, now)
        self._save_watch()

    def _clock(self):
        """(vitesse du jeu depuis la dernière mesure, images/s), lecture seule ; None si la page a changé ou ne répond pas."""
        try:
            gt, t, fps = map(float, str(self.cdp.eval(CLOCK_JS)).split())
        except (ValueError, TypeError, OSError, RuntimeError):
            self._clk = None
            return None
        old, self._clk = getattr(self, "_clk", None), (gt, t)
        if not old or t - old[1] < 20 or gt < old[0]:
            return None
        return round((gt - old[0]) / (t - old[1]), 3), round(fps)

    def _stall_clock(self, w, now):
        S = w["clk"]
        if len(S) < 30:
            return
        v = sum(x[1] for x in S) / len(S)
        if v < SLOW_CLOCK:
            self._alert(w, "clock", now, f"le jeu tourne au ralenti : {round(100 * v)} % de sa vitesse depuis 1 h (page trop lente : chantier/outils/profil.py).", speed=round(v, 2))

    def _history(self, st, total, pred, now, clk=None):
        """Une ligne par minute dans gain_hist.jsonl (6 à 18 jours, le reste en archive) : sert aux mesures avant/après et au simulateur."""
        try:
            p = os.path.join(self.bridge, "gain_hist.jsonl")
            longrun.trim(p, 4_000_000, 9000)          # les anciennes lignes passent dans bridge/archives/, pour le bilan
            row = {"t": round(now), "ca": round(total), "pred": round(pred), "c": st.get("coins"), "f": st.get("field"), "ph": st.get("phase"),
                   "v": st.get("version"), "mode": st.get("mode"), "bf": sorted((st.get("buffs") or {}).keys()),
                   "tot": sum(b.get("n") or 0 for b in st.get("boost") or [] if b.get("id") == "totem" and (b.get("left") or 0) > 0)}
            if clk:
                row["clk"], row["fps"] = clk
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        except (OSError, ValueError, AttributeError, TypeError) as e:
            self.log(f"historique du gain non écrit : {e}")

    def _save_watch(self):
        try:
            p = os.path.join(self.bridge, "stall_state.json")
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.watch, f, ensure_ascii=False)
            os.replace(p + ".tmp", p)
        except OSError:
            pass

    def _alert(self, w, key, now, text, **kw):
        if now - w["alerts"].get(key, 0) < STALL_AGAIN_S:
            return
        w["alerts"][key] = now
        self.event("STALLED", what=key.split(":")[0], why=text[:300], **kw)
        self.notify("STALLED : " + text)

    def _stall_income(self, w, now):
        S = w["samples"]
        if len(S) < 10 or now - S[0][0] < STALL_S - 60:
            return
        if sum(not x[2] for x in S) > .3 * len(S):      # surtout à la table (lot voulu) : un tour isolé par séance ne vaut pas le régime établi (23/12 20:40)
            return
        real = (S[-1][1] - S[0][1]) / max(1, S[-1][0] - S[0][0]) * 3600
        pred = sum(x[2] for x in S) / len(S)
        if pred > 0 and real < STALL_RATIO * pred:
            self._alert(w, "income", now, f"gain réel {round(real):,} pièces/h depuis 1 h, prévision {round(pred):,} ({round(100 * real / pred)} %).".replace(",", " "),
                        real_h=round(real), forecast_h=round(pred))

    def _stall_quests(self, w, st, now):
        """Quête jouée, ou quête à qui il ne reste que fabriquer / boire / faire éclore : sans progrès depuis 1 h -> alerte.
        Une quête qui attend son tour derrière une autre (minage) n'est pas figée ; un œuf qui couve non plus."""
        qs = st.get("questState")
        if not isinstance(qs, dict):
            return
        hold = (self.money_hold or {}).get("quest")
        for c, q in qs.items():
            if not q or q.get("st") != 1:
                w["quests"].pop(c, None)
                continue
            sig, old = [q.get("title"), q.get("p")], w["quests"].get(c)
            rest = [g for g, v in zip(q.get("goals") or [], q.get("p") or []) if (v or 0) < g.get("n", 0)]
            kinds = {g.get("t") for g in rest}
            if kinds == {"hatch"} and st.get("nest"):
                played = False
            else:
                played = (q.get("title") == hold and (not self.goal or bool(st.get("goalWait")))) or bool(kinds) and kinds <= {"craft", "use", "hatch"}
            if not old or old["sig"] != sig or not played:
                w["quests"][c] = {"sig": sig, "t": now}
            elif now - old["t"] >= STALL_S:
                left = ", ".join(f"{g.get('t')} {g.get('mat') or ''}".strip() for g in rest)
                self._alert(w, "quest:" + c, now, f"la quête {q.get('title')} n'avance plus depuis {round((now - old['t']) / 60)} min (reste : {left}).",
                            quest=q.get("title"), p=q.get("p"))
        if self.goal:
            sig, old = json.dumps([self.goal, st.get("goalRaw"), st.get("orbHP"), st.get("crafted")], sort_keys=True), w["goal"]
            if not old or old["sig"] != sig or st.get("goalWait") or "The Sacred Circle" in self.banned():      # orbe hors d'atteinte ; quêtes courtes d'abord : l'achat attend son tour
                w["goal"] = {"sig": sig, "t": now}
            elif now - old["t"] >= STALL_S:
                self._alert(w, "goal", now, f"la préparation de l'achat {self.goal} n'avance plus depuis 1 h (manque : {st.get('goalRaw')}).", goal=self.goal)

    def _daily(self, w, total, now):
        """Compte rendu de 20 h (onglet Messages) : chiffres du superviseur, textes de bridge/rapport_notes.json."""
        day, lt = w["day"], time.localtime(now)
        if day.get("t") is None and total:
            day.update(t=now, coins=total)
        today = time.strftime("%Y-%m-%d", lt)
        if lt.tm_hour != 20 or w["report"] == today or not total:
            return
        fr = lambda n: f"{round(n):,}".replace(",", ".")
        h = max(0.1, (now - day["t"]) / 3600)
        load = lambda n: json.load(open(os.path.join(self.bridge, n), encoding="utf-8"))
        try:
            lb = load("leaderboard.json")
        except (OSError, ValueError):
            lb = {}
        try:
            notes = load("rapport_notes.json")
        except (OSError, ValueError):
            notes = {}
        up = lb.get("next_above") or ["?", 0]
        q = day["quests"]
        lines = [f"Compte rendu du {today}",
                 f"Argent : {fr((self.status or {}).get('coins') or 0)}", f"Gagné au total : {fr(total)} (+{fr(total - (day.get('coins') or total))} en {round(h)} h)",
                 f"Rang : {lb.get('rank', '?')} ; devant : {up[0]}, écart {fr(lb.get('gap_next') or 0)}",
                 f"Moyenne : {fr((total - (day.get('coins') or total)) / h)} pièces/h",
                 f"Quêtes rendues : {len(q)} (+{fr(sum(x[1] for x in q))})" + (f", dernière {q[-1][0]}" if q else ""),
                 *self.race_lines(),
                 "Achats : " + (", ".join(dict.fromkeys(day["buys"])) or "aucun"),
                 "Amélioré : " + ("; ".join(notes.get("ameliore") or []) or "rien de noté"),
                 "Bloque : " + ("; ".join(notes.get("bloque") or []) or "rien"),
                 "Suite : " + ("; ".join(notes.get("suite") or []) or (f"achat visé {self.goal}" if self.goal else "commandes de Flint"))]
        self.notify("\n".join(lines))
        self.event("DAILY_REPORT", rank=lb.get("rank"), coins_all=round(total))
        w["report"], w["day"] = today, {"quests": [], "buys": [], "coins": total, "t": now}

    def goal_check(self, st, now):
        """Achat visé (dvm_goal) : dès que DVM.buyCheck l'accepte (matières, 60 % de l'argent, réserve), dvm_buy."""
        if not self.goal or now - self.t_goal < 60 or st.get("phase") not in ("farm", "voyage"):
            return
        self.t_goal = now
        try:
            why = self.cdp.eval(f"window.DVM.buyCheck({json.dumps(self.goal)})")
        except Exception:
            return
        if why == "déjà acheté":
            self.goal = None
        elif why is None and self.after_goal() and not (self.paybacks.get(self.goal) or 1e9) <= AFTER_PAYBACK_H:
            return                       # remboursement inconnu ou de plus de 72 h : la routine horaire tranchera
        elif why is None:
            if self.buy(self.goal) == "ok":
                self.goal = None
            else:
                self.t_goal = now + 1200
                return
        else:
            return
        self._save()
        self.cdp.eval(f"(window.DVM.goal = {json.dumps(self.goal)}, 'ok')")

    # ------------------------------------------------------------ plantage de l'onglet, relance automatique
    def tab_crash(self, why, now=None):
        """L'onglet du jeu a planté ou s'est rechargé (manque de mémoire du conteneur : oom_kill du cgroup, 18/12).
        DVM est arrêté, le bot repasse par les menus (boucle vision), puis try_resume relance DVM et le mode argent
        dès que la page est de nouveau en jeu."""
        now = now or time.time()
        field = self.field or self.safe_field()
        self.save_learned()
        self.active = False
        self.crashes = [t for t in self.crashes if now - t < 86400] + [now]
        if not self.resume:
            self.resume = {"field": field, "since": now, "why": why[:80]}
        self._save()
        n3 = len([t for t in self.crashes if now - t < 3 * 3600])
        self.event("TAB_CRASH", why=why[:160], field=field, crashes_3h=n3)
        self.log(f"TAB_CRASH : {why} ; relance automatique de DVM dès le retour en jeu")

    def try_resume(self, now=None):
        """Relance DVM après un plantage ou un redémarrage du navigateur. True si DVM est reparti."""
        now = now or time.time()
        if not self.resume or self.active or self.admin_stopped():
            return False
        if now - self.t_resume_try < 30:
            return False
        self.t_resume_try = now
        try:
            ok = self.cdp.eval("(() => { const M = window.__mine; return !!(M && M.state && M.NET && M.NET.live); })()")
        except Exception:
            return False
        if ok is not True:
            return False
        r = self.resume
        try:
            self.go_home()
            time.sleep(2)
            self.start(r["field"])
        except Exception as e:
            self.log(f"relance après plantage ratée : {e}")
            return False
        down = round(now - r["since"])
        self.resume = None
        self._save()
        self.event("DVM_RESUMED", field=r["field"], why=r["why"], down_s=down, money=self.money)
        return True

    def mem_check(self, st, now=None):
        """Mémoire du conteneur (cgroup) : au-delà du seuil, redémarrage préventif du navigateur entre deux tours
        (juste après une vente, sac presque vide). Seuil 80 %, 70 % si l'onglet a planté 2 fois en 3 h.
        Au plus un redémarrage par heure."""
        now = now or time.time()
        if now - self.t_mem < 60 or now - self.t_restart < 3600:
            return
        self.t_mem = now
        try:
            cur = int(open(os.path.join(CGROUP, "memory.current")).read())
            mx = open(os.path.join(CGROUP, "memory.max")).read().strip()
            mx = int(mx) if mx.isdigit() else 0
        except (OSError, ValueError):
            return
        if not mx:
            return
        pct = cur / mx
        limit = 0.70 if len([t for t in self.crashes if now - t < 3 * 3600]) >= 2 else 0.80
        cap = (st or {}).get("bagCap") or 0
        between = cap and ((st or {}).get("bag") or 0) < 0.05 * cap
        if pct < limit or not between:
            return
        self.t_restart = now
        field = self.field or self.safe_field()
        self.stop(reason="redémarrage préventif du navigateur")
        self.resume = {"field": field, "since": now, "why": "redémarrage préventif"}
        self._save()
        killed = kill_browser()
        self.event("BROWSER_RESTART", mem_pct=round(100 * pct), limit_pct=round(100 * limit), killed=killed, field=field)
        self.log(f"BROWSER_RESTART : mémoire du conteneur {round(100 * pct)} % (seuil {round(100 * limit)} %)")

    # ------------------------------------------------------------ routine dépenses (1 fois par heure)
    def spend_routine(self, now=None):
        """Règle d'Alix (18/12) : une fois par heure, toutes les options de dépense chiffrées (DVM.spendOptions),
        classées (déblocages d'abord, puis gain/coût), achat des rentables (remboursement < 24 h au gain prudent)
        dans le budget de DVM (réserve 10 %, 60 %/achat, 15 %/h tirages et défi) ; matière manquante du meilleur
        achat -> fabrication commandée à DVM pour le passage suivant. Trace : bridge/DEPENSES.md, depenses_last.json."""
        now = now or time.time()
        if now - getattr(self, "t_spend", 0) < 3600:
            return
        last_p = os.path.join(self.bridge, "depenses_last.json")
        try:
            last = json.load(open(last_p, encoding="utf-8"))
        except (OSError, ValueError):
            last = None
        if last and now - float(last.get("t") or 0) < 3600:
            self.t_spend = float(last["t"])
            return
        self.t_spend = now
        try:
            d = json.loads(self.cdp.eval("window.DVM && window.DVM.spendOptions ? window.DVM.spendOptions() : 'null'") or "null")
        except Exception as e:
            self.log(f"routine dépenses : lecture impossible ({str(e)[:80]})")
            return
        if not isinstance(d, dict):
            return
        opts = [o for o in d.get("options") or [] if isinstance(o, dict) and IDENT.match(str(o.get("id") or ""))]
        rank = sorted(opts, key=lambda o: (0 if o.get("unlock") else 1,
                                           -((o.get("gain_h") or 0) / max(1, o.get("cost") or 1))))
        override = os.path.exists(os.path.join(self.bridge, "control", "operator_override"))
        # objectif (Alix, 25/12) : plus d'achat ni d'œuf qui ne serait pas remboursé avant les 5 milliards, déblocages compris
        left, after = self.hours_left(d.get("coinsAll"), (last or {}).get("real_h_since_last")) if self.hours_left else None, self.after_goal()
        # après (Alix, 25/12) : remboursé en moins de 72 h, déblocages compris, et plus aucun tirage (charms, œufs)
        # course (Alix, 26/12) : remboursé en moins de 72 h et avant les 15 milliards ; tirages par petits lots permis
        cap = AFTER_PAYBACK_H if after or self.racing() else PAYBACK_H
        horizon = cap if after or left is None else min(cap, left)
        self.paybacks = {o["id"]: o.get("payback_h") for o in opts}
        bought, craft_for, notes = [], None, []
        gates = {"eggs": False}
        for o in rank:
            k = o.get("kind")
            if k in ("tirage", "oeuf", "fusion", "forge", "bâtiment", "erreur"):
                o["décision"] = self.spend_special(o, gates, override, left, after, cap)
                continue
            pb_max = horizon            # règle d'autonomie du 22/12 : remboursé en moins de 24 h au gain prudent
            if not (o.get("unlock") and left is None and not after and not self.racing() or (o.get("payback_h") is not None and o["payback_h"] <= pb_max)):
                o["décision"] = "pas rentable"
                continue
            miss = o.get("missing") or []
            why = str(o.get("why") or "")
            if why and not why.startswith("matériaux manquants"):
                # boutique non gérée, budget, porte fermée… : rien à fabriquer tant que l'achat reste impossible
                o["décision"] = "bloqué : " + why[:80]
                continue
            if miss:
                if craft_for is None and not self.goal and o.get("kind") in ("tool", "bag", "gear") and not override:
                    # devient l'achat visé : DVM garde, récolte et fabrique ses matières, goal_check l'achète dès que possible
                    try:
                        self.goal = craft_for = o["id"]
                        self._save()
                        self.cdp.eval(f"(window.DVM.goal = {json.dumps(self.goal)}, 'ok')")
                        o["décision"] = "achat visé, matières en préparation : " + ", ".join(f"{m.get('k')} {m.get('have')}/{m.get('n')}" for m in miss)
                        self.event("SPEND_CRAFT", id=o["id"], craft={str(m.get("k")): m.get("n") for m in miss})
                        continue
                    except Exception as e:
                        notes.append(f"préparation ratée ({str(e)[:60]})")
                o["décision"] = "matières manquantes : " + ", ".join(f"{m.get('k')} {m.get('have')}/{m.get('n')}" for m in miss)
                continue
            if o.get("why"):
                o["décision"] = "bloqué : " + str(o["why"])[:80]
                continue
            if override:
                o["décision"] = "consigne d'opérateur en cours : pas d'achat"
                continue
            if o.get("kind") == "convoyeur":
                lv = int(o.get("level") or 0)
                if 1 <= lv <= SELL_LV_MAX:
                    self.cdp.eval(build("dvm_upgrade", [str(lv)]))
                    o["décision"] = "commandé (DVM achète au prochain passage à la borne)"
                    bought.append(o)
                continue
            r = self.buy(o["id"])
            o["décision"] = "acheté" if r == "ok" else f"achat raté : {r}"[:100]
            if r == "ok":
                bought.append(o)
        # œufs : DVM les fait à la base, seulement si l'espérance est rentable ; tirages de charms : jamais par petits paquets, par lots décidés au simulateur
        try:
            self.cdp.eval(f"(window.DVM.noDraw = {json.dumps(after)}, window.DVM.eggs = {json.dumps(gates['eggs'])}, window.DVM.enchAbove = 0, "
                          f"window.DVM.enchMax = 20, window.DVM.payback = {int(horizon * 3600 * 0.6)}, 'ok')")
        except Exception:
            pass
        rec = {"t": now, "ts": time.strftime("%Y-%m-%d %H:%M"), "coins": d.get("coins"), "coinsAll": d.get("coinsAll"),
               "base_h": round((d.get("base_s") or 0) * 3600), "bought": [o["id"] for o in bought], "craft_for": craft_for}
        real = None
        if last and last.get("coinsAll") and d.get("coinsAll") and now > float(last["t"]):
            real = round((d["coinsAll"] - last["coinsAll"]) / ((now - float(last["t"])) / 3600))
        rec["real_h_since_last"] = real
        self.write_spend_report(rec, rank, last, notes)
        tmp = last_p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, last_p)
        self.event("SPEND_ROUTINE", bought=rec["bought"], craft_for=craft_for, real_h=real, coins=d.get("coins"))

    @staticmethod
    def spend_special(o, gates, override, left=None, after=False, cap=PAYBACK_H):
        """Multiplicateurs à espérance (règle d'Alix du 18/12) : décision sans achat direct."""
        k, why, pb = o.get("kind"), o.get("why"), o.get("payback_h")
        if k == "erreur":
            return "calcul impossible : " + str(o.get("name"))[:80]
        if k == "forge":
            return "objectif long terme : achat sur ordre explicite (dvm_buy) après le simulateur"
        if k == "bâtiment":
            return str(why or "matières manquantes : " + ", ".join(f"{m.get('k')} {m.get('have')}/{m.get('n')}" for m in o.get("missing") or []))[:100]
        if k == "fusion":
            return "fusions faites par DVM à la table (gratuites)" if not why else str(why)
        if after:
            return "plus de tirages en mode automatique"
        hatch = 0
        if k == "oeuf":
            import re as _re
            m = _re.search(r"couvaison (\d+) h", str(o.get("name")))
            hatch = int(m.group(1)) if m else 0
        if pb is None or pb - hatch > cap or left is not None and pb > left:
            return "pas rentable (espérance)"
        if k == "tirage":      # 24/12 : 30 charms par passage, 45 s de table à chaque tour ; le temps perdu coûte 10 à 15 fois le prix du charm
            return "par lots seulement (dvm_lot, taille choisie au simulateur) : le temps de table n'est pas dans ce remboursement"
        if override:
            return "consigne d'opérateur en cours : pas d'achat"
        gates["eggs"] = True
        return ("autorisé : DVM achète au passage à la base" if not why else "autorisé, en attente : " + str(why)[:70])

    def write_spend_report(self, rec, rank, last, notes):
        fr = lambda n: f"{int(n):,}".replace(",", ".") if isinstance(n, (int, float)) else "—"
        L = [f"\n## {rec['ts']} : argent {fr(rec['coins'])}, gain prévu {fr(rec['base_h'])}/h",
             (f"- Gain réel depuis le passage précédent ({last.get('ts')}, achats : {', '.join(last.get('bought') or []) or 'aucun'}) : "
              f"**{fr(rec['real_h_since_last'])} pièces/h** (pièces gagnées au total)") if last else "- Premier passage.",
             "", "| # | Option | Prix | Gain prudent /h | Remboursement | Décision |", "|---|---|---|---|---|---|"]
        for i, o in enumerate(rank[:15], 1):
            pb = "déblocage" if o.get("unlock") else (f"{o['payback_h']} h" if o.get("payback_h") is not None else "—")
            L.append(f"| {i} | {str(o.get('name'))[:30]} ({o.get('kind')}) | {fr(o.get('cost'))} | {fr(o.get('gain_h'))} | {pb} | "
                     f"{str(o.get('décision') or '')[:90]} |")
        L.append("- Non chiffré, pas d'achat automatique : bâtiments (établi, table, nid), œufs, tirages et fusions de charms "
                 "(erreur passée : 109 tirages pour +5,8 %), forge sacrée, défi de Pip (géré à part, allow_challenge).")
        L += [f"- {n}" for n in notes]
        p = os.path.join(self.bridge, "DEPENSES.md")
        try:
            new = not os.path.exists(p)
            with open(p, "a", encoding="utf-8") as f:
                if new:
                    f.write("# DEPENSES : routine dépenses (1 passage par heure, superviseur)\n\nGain prudent = modèle × 0,6 "
                            "(le modèle surestime). Règles : CLAUDE.md, « Routine dépenses ».\n")
                f.write("\n".join(L) + "\n")
        except OSError:
            pass

    def cdp_field(self):
        try:
            f = self.cdp.eval("window.DVM && window.DVM.field")
            return f if f in FIELDS else None
        except Exception:
            return None

    def stop(self, reason="dvm_stop"):
        self.save_learned()
        try:
            self.cdp.eval("window.DVM && window.DVM.stop(), 'ok'")
        except Exception as e:  # page absente : rien à arrêter
            self.log(f"dvm_stop : {e}")
        was = self.active
        self.active = False
        self._save()
        if was:
            self.event("DVM_STOP", reason=reason)

    def go_home(self):
        """Téléportation de la carte vers la Homestead : les trajets de DVM partent bien de là (pas de chez un PNJ)."""
        self.cdp.eval("(window.__mine.tp(28.1, 9.1), 'ok')")
        time.sleep(3)

    def fail(self, why):
        tail = (self.status or {}).get("log", [])[-5:]
        stall = "chemin" in why or "aucun gain" in why      # trajet bloqué ou cases inaccessibles (Obsidian Shelf, 16:29)
        cur = self.cdp_field() or self.field
        # chemin perdu en rentrant vendre : le champ n'y est pour rien, on repart de la Homestead (4 fois par 10 min au plus) sans l'écarter (23/12 22:06)
        vente = "station de vente" in why
        if vente:
            self.sale_t = [t for t in self.sale_t if time.time() - t < 600] + [time.time()]
        if stall and self.field and (len(self.sale_t) <= 4 if vente else time.time() - self.retry_t > 600):
            # Trajet bloqué (départ hors de la maison) : un nouvel essai depuis la Homestead, une fois par 10 min.
            self.retry_t = time.time()
            try:
                self.cdp.eval("(window.DVM.stop(), 'ok')")
                time.sleep(2)
                self.go_home()
                self.active = False
                self.start(self.field)
                self.event("DVM_RETRY", why=why[:160], field=self.field)
                return
            except Exception as e:
                why = f"{why} ; nouvel essai raté : {e}"
        elif stall and not vente and cur and cur != self.safe_field():
            # Deuxième blocage en 10 min : ce champ est écarté (aussi pour le mode argent), DVM se rabat ailleurs.
            # Pas de chemin : 30 min seulement (souvent un départ du mauvais endroit, ex. juste après un PNJ : 18/12,
            # Emerald Terrace écartée 2 h alors que le chemin existait) ; aucun gain : 2 h.
            bad = cur
            self.bad_fields[bad] = time.time() + (1800 if "chemin" in why else 7200)
            self._save()
            try:
                self.cdp.eval("(window.DVM.stop(), 'ok')")
                time.sleep(2)
                self.go_home()
                self.active = False
                self.manual_field_until = time.time() + 1800
                self.start(self.safe_field(bad))
                self.event("DVM_FIELD_BLOCKED", field=bad, fallback=self.field, why=why[:160], until_h=round((self.bad_fields[bad] - time.time()) / 3600, 1))
                return
            except Exception as e:
                why = f"{why} ; repli raté : {e}"
        self.stop(reason="échec")
        self.event("DVM_FAIL", why=why, log=tail)
        self.log(f"DVM_FAIL : {why}")

    def command(self, op, args):
        if op == "dvm_start":
            self.go_home()
            self.start(field_arg(args) if args else (self.field or "Amethyst Isle"))
            return "ok"
        if op == "dvm_stop" and not args:
            self.stop()
            return "ok"
        if op == "dvm_money" and len(args) == 1 and args[0] in ("on", "off"):
            self.money, self.money_hold = args[0] == "on", None
            self._save()
            r = self.cdp.eval(f"JSON.stringify(window.DVM.money({json.dumps(self.money)}))")
            if self.money:
                self.manual_field_until = 0
            self.event("DVM_MONEY", on=self.money, result=str(r)[:300])
            return r
        if op == "dvm_challenge" and len(args) == 1:
            if args[0] == "off":
                return self.cdp.eval("(window.DVM.challenge(0), 'ok')")
            if not (args[0].isdigit() and 1 <= int(args[0]) <= 20):
                raise ValueError("nombre de défis invalide")
            if not os.path.exists(os.path.join(self.bridge, "control", "allow_challenge")):
                self.event("DVM_CMD", op=op, result="refusé : défi de Pip non autorisé par Alix (bridge/control/allow_challenge)")
                return "refusé"
            return self.cdp.eval(f"(window.DVM.challenge({int(args[0])}), 'ok')")
        if op == "dvm_goal" and len(args) == 1 and IDENT.match(args[0]):
            self.goal = None if args[0] == "off" else args[0]
            self.t_goal = 0
            self._save()
            r = self.cdp.eval(f"(window.DVM.goal = {json.dumps(self.goal)}, window.DVM._plan = null, 'ok')")
            self.event("DVM_CMD", op=op, result=f"achat visé : {self.goal}")
            return r
        if op == "dvm_unban" and len(args) == 1 and args[0] in FIELD_IDS:
            return self.unban(args[0])
        if op == "dvm_buy" and len(args) == 1:
            return self.buy(args[0])
        if op == "dvm_scout" and len(args) == 1:
            return self.buy(args[0], scout=True)
        expr = build(op, args)
        if self.after_goal() and op == "dvm_lot" and args != ["0"]:
            self.event("DVM_CMD", op=op, result="refusé : plus de tirages en mode automatique")
            return "refusé"
        if op == "dvm_set" and args[0] != "field":
            self.settings[args[0]] = list(args[1:])     # réappliqués à chaque démarrage (réinjection, mise à jour du jeu)
            self._save()
        if op in ("dvm_craft", "dvm_fortool", "dvm_optimize") or (op == "dvm_set" and args[0] == "field"):
            self.manual_field_until = time.time() + 1800    # DVM choisit lui-même le champ des matériaux
        if op == "dvm_set" and args[0] == "field":
            self.field = parse_value("field", args[1:])
            self._save()
        r = self.cdp.eval(expr)
        if op == "dvm_status":
            self.t_status = 0
        self.event("DVM_CMD", op=op, result=str(r)[:300])
        return r

    def count_mined(self, st, now):
        """Cristaux minés, par minute (hausses du sac), gardés 1 h : le gain en face des pertes."""
        bag, old = st.get("bag") or 0, self.bag_seen
        self.bag_seen = bag
        if old is None or bag <= old:
            return
        m = self.watch["mined"]
        if m and now - m[-1][0] < 60:
            m[-1][1] += bag - old
        else:
            m.append([round(now), bag - old])
            self.watch["mined"] = [x for x in m if now - x[0] < LOSS_WINDOW_S]

    def allow_light(self, chat_ok, now=None):
        """Dessin léger (DVM.optLeger) : le jeu dessine moins de pixels, donc l'écran n'est plus lisible par le bot. Permis seulement tant que le chat
        arrive par le réseau : l'autorisation tient 20 s dans la page et se renouvelle ici toutes les 5 s. Sans elle, la pleine finesse revient seule."""
        now = now or time.time()
        if not (self.active and chat_ok):
            return
        if now - getattr(self, "_light_t", 0) < 5:
            return
        self._light_t = now
        try:
            v = self.cdp.eval("window.DVM && window.DVM.optLeger ? (window.DVM.vueOk = Date.now(), 'leger') : 'plein'")
            self._light_on = now if v == "leger" else 0
        except Exception:            # page occupée : l'autorisation expire d'elle-même
            pass

    def light(self, now=None):
        """L'écran peut être en dessin léger : ne pas conclure « plus en jeu » d'après l'image."""
        return bool(self.active and (now or time.time()) - getattr(self, "_light_on", 0) < 25)

    def poll(self):
        """Relevé (toutes les 10 s quand DVM est actif). Renvoie le statut (dict) ou None."""
        now = time.time()
        if now - self.t_status < 10:
            return self.status
        self.t_status = now
        try:
            r = self.cdp.eval("typeof window.__mine !== 'object' ? 'NOMINE' : "
                              "(window.DVM && window.DVM.status ? window.DVM.status() : 'NODVM')")
        except Exception as e:
            r = "ERR " + str(e)[:80]
        if r == "NOMINE" or (isinstance(r, str) and r.startswith("ERR")):
            self.no_mine_since = self.no_mine_since or now
            if self.active and now - self.no_mine_since > NO_MINE_GRACE_S and now - self.boot_t > 120:
                self.tab_crash("window.__mine absent (" + r[:60] + ")")
                if "timed out" in r:        # onglet figé (script sans fin) : il ne se rechargera jamais seul (22/12 08:16)
                    self.event("BROWSER_RESTART", why="onglet figé", killed=kill_browser())
            return None
        self.no_mine_since = None
        if r == "NODVM":
            # Page rechargée (reconnexion) : DVM a disparu. On le remet une fois par 10 min, sinon échec.
            if self.active:
                # Page rechargée (mise à jour ou reconnexion du serveur, parfois plusieurs fois de suite) :
                # réinjection, sauf au-delà de 4 en 30 min (boucle).
                self.reinjects = [t for t in self.reinjects if now - t < 1800]
                if len(self.reinjects) < 4:
                    self.reinjects.append(now)
                    self.reinjected_t = now
                    try:
                        self.start_patient(self.field or "Amethyst Isle")
                        self.event("DVM_REINJECT")
                    except Exception as e:
                        self.fail(f"réinjection : {e}")
                else:
                    self.fail("DVM disparu plus de 4 fois en 30 min")
            return None
        try:
            st = json.loads(r)
        except (TypeError, ValueError):
            return None
        self.status = st
        if self.active and st.get("version") not in (None, self.want):      # bot rechargé avec une nouvelle macro
            self.log(f"DVM {st.get('version')} -> {self.want} : réinjection")
            try:
                self.start_patient(self.field or self.safe_field())
            except Exception as e:
                self.fail(f"réinjection : {e}")
            return st
        drops = st.get("drops") or []
        if len(drops) < self.drops_seen:          # page réinjectée : D.drops repart de zéro
            self.drops_seen = 0
        if st.get("field") in TOLERATED:
            self.last_tol = (now, st.get("field"))
        if st.get("field") in FIELDS and st.get("phase") == "farm":
            self.watch["recent"][st["field"]] = round(now)
        self.count_mined(st, now)
        if len(drops) > self.drops_seen:
            self.drops_seen = len(drops)
            if self.net_live():
                # la trame adj du serveur fait foi (bot.py) ; la page se trompe quand un achat suit la vente (22/12 08:30 :
                # convoyeur payé à la dernière seconde de la vente, Sacred Circle interdit à tort)
                self.log(f"baisse du sac vue par la page, sans suite : {drops[-1]}")
            elif now - self.t_reject > 60:    # le même retrait est souvent déjà traité par le réseau (NET_ADJ)
                self.server_loss(drops[-1], st.get("phase"), st.get("field"), now)
                if not self.active or self.status is not st or self.field != st.get("field"):
                    return st
        tmp = os.path.join(self.bridge, "dvm.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(self.bridge, "dvm.json"))
        if self.active:
            key = (st.get("sold"), st.get("trips"), st.get("bag"), st.get("crafted"), st.get("drawn"))   # un lot de charms dure plus de 5 min
            if key != self.prog_key:
                self.prog_key, self.t_progress = key, now
            elif now - self.t_progress > NO_GAIN_S:
                self.fail("aucun gain depuis 5 min")
            elif not st.get("on"):
                self.fail("DVM s'est arrêté seul : " + " | ".join(st.get("log", [])[-2:])[:200])
        lot = bool(st.get("lot"))                # lot de charms en cours : compteur et dépenses gardés à la minute près
        if now - self.t_learned > (60 if lot else 600) or lot != self.lot_on:
            self.lot_on = lot
            self.save_learned()
        self.shop_check(st)
        if self.active:
            self.quest_check(st)
        if self.active and self.status is st:
            self.gate_check(st, now)
        if self.active and self.status is st:
            self.goal_check(st, now)
        if self.active and self.status is st:
            self.mem_check(st, now)
        if self.active and self.status is st:
            self.spend_routine(now)
        return st

    # ------------------------------------------------------------ objectif : portes payantes
    def gate_check(self, st, now):
        """Objectif d'Alix (17/12) : ROOT GATE (zone 4) dès que le budget le permet, puis SACRED GATE (zone 5).
        Toutes les 5 min, juste après une vente : si DVM.buyCheck accepte (réserve, 30 % par achat, 30 % par heure),
        ouverture par dvm_buy (marche jusqu'à la grille, E, OPEN). Après un échec : 30 min d'attente."""
        if now - self.t_gate < 300 or st.get("phase") not in ("farm", "voyage") or self.after_goal():
            return
        if (st.get("bag") or 0) > 0.15 * (st.get("bagCap") or 1):
            return
        self.t_gate = now
        for k in GATE_GOALS:
            try:
                why = self.cdp.eval(f"window.DVM && window.DVM.buyCheck ? window.DVM.buyCheck({json.dumps(k)}) : 'DVM absent'")
            except Exception:
                return
            if why == "déjà ouvert":
                continue
            if why is None:
                self.event("GATE_BUY", id=k)
                r = self.buy(k)
                if r != "ok":
                    self.t_gate = now + 1500
            return

    # ------------------------------------------------------------ quêtes automatiques
    def quest_check(self, st):
        """Quête finie (M.state.quests[..].st == 2) -> QUEST_READY ; après la vente suivante : arrêt de DVM, remise au
        PNJ (DVM.questTurnIn : marche, E, dialogue, acceptation de la suivante), champ choisi par DVM.questPlan, relance."""
        now = time.time()
        try:
            ready = json.loads(self.cdp.eval("JSON.stringify(window.DVM && window.DVM.questReady ? window.DVM.questReady() : [])"))
        except Exception:
            return
        ready = [q for q in ready if isinstance(q, str) and IDENT.match(q) and now >= self.quest_retry.get(q, 0)]
        if not ready:
            self.quest_wait = None
            self.replan(now)
            return
        if self.quest_wait is None:
            self.quest_wait = {"ids": ready, "trips": st.get("trips") or 0, "t": now}
            self.event("QUEST_READY", npcs=ready)
            return
        cap = st.get("bagCap") or 1
        after_sale = (st.get("trips") or 0) > self.quest_wait["trips"] or (st.get("bag") or 0) < 0.15 * cap
        if "pell" in ready and st.get("phase") in ("farm", "voyage"):
            after_sale = True           # commandes de Flint : rendues tout de suite (il est près de l'arrivée), elles s'enchaînent
        if not (after_sale and st.get("phase") in ("farm", "voyage")) and now - self.quest_wait["t"] < 900:
            return
        self.turn_in(ready)

    def replan(self, now):
        """Toutes les 10 min : si le champ qui fait avancer les quêtes a changé (objectif atteint), y aller.
        Pas dans les 30 min qui suivent un « dvm_set field » manuel (expérience, récolte de matériaux)."""
        # quête en cours : 30 s (les petites commandes changent de champ en quelques minutes) ; sinon 10 min
        if now - self.t_replan < (30 if self.money_hold else 600) or now < self.manual_field_until:
            return
        self.t_replan = now
        try:
            plan = json.loads(self.cdp.eval("window.DVM.questPlan()") or "{}")
        except Exception as e:
            self.log(f"replan : questPlan illisible ({str(e)[:80]})")
            return
        f = plan.get("field")
        if self._plan_seen != (plan.get("quest"), f):
            self._plan_seen = (plan.get("quest"), f)
            self.log(f"replan : quête {plan.get('quest')} ({f}), mode argent {self.money}")
        if self.bad_fields.get(f, 0) > now or f in self.banned():
            if self.money and self.money_hold:
                # champ de la quête écarté (chemin bloqué) : le mode argent reprend en attendant
                self.money_hold = None
                self.cdp.eval("JSON.stringify(window.DVM.money(true))")
                self.event("DVM_MONEY", on=True, why=f"champ de la quête écarté ({f})")
            return
        if plan.get("side") or (f is None and plan.get("rest")):
            self.quest_side_goals(plan, now)          # plus rien à miner : fabriquer / boire seulement (21/12)
        if self.money:
            # Règle d'Alix : quête contre mode argent, en pièces/h (récompense étalée sur le temps pour la finir).
            if f not in FIELDS:
                self.money_hold = None
                return
            goal = plan.get("goal") or {}
            rest = [r for r in (plan.get("rest") or []) if isinstance(r, dict)]
            self.quest_side_goals(plan, now)          # fabriquer / boire : commandés à DVM, ils ne bloquent plus
            mine = [r for r in rest if r.get("t") == "mine"]
            # Un objectif de minage dans un champ que DVM ne peut pas atteindre (écarté, liste noire) : quête bloquée.
            # (sans champ imposé = objectif de couleur : DVM choisit le champ, toujours faisable)
            unreachable = [r.get("field") for r in mine if r.get("field") and not self.field_ok(r.get("field"), now)]
            unlocks = plan.get("unlocks") or {}
            if plan.get("slow") and not unreachable:
                # champ sous la moitié du meilleur : la suite débloquée ne vaut pas le manque à gagner (22/12) ; reprise dès
                # qu'un meilleur champ peut servir (comparé toutes les 10 min)
                quest_h, v = 0, {"money": None}
            elif unlocks and not unreachable:
                # Règle d'Alix (18/12) : une quête qui débloque quelque chose (compétence, zone, recette, PNJ, bâtiment,
                # suite de la chaîne) se fait même si sa récompense en pièces seule n'est pas rentable.
                quest_h, v = float("inf"), {"money": None, "why": "débloque " + ", ".join(f"{k} {w}" for k, w in unlocks.items())}
            elif unreachable or not mine:
                quest_h = 0
                v = {"money": None}
            else:
                # fabriquer / boire ne se mine pas ; couleur sans champ imposé : au champ choisi (22/12 : BLACK GLASS jamais comparée)
                todo = [{"field": r.get("field") or f, "left": int(r.get("left") or 0)} for r in rest if r.get("t") not in ("craft", "use", "hatch")]
                try:
                    v = json.loads(self.cdp.eval(
                        f"window.DVM.questValueAll({json.dumps(todo)}, "
                        f"{int(plan.get('reward') or 0)})") or "null")
                except Exception:
                    return
                if not v or v.get("quest") is None:
                    return
                quest_h = v["quest"]
            if v.get("money") is None:
                v["money"] = 0 if quest_h == float("inf") else float("inf")
            better = quest_h > v.get("money", 0)
            self.write_quest_status(plan, unreachable, better, v)
            if better and not self.money_hold:
                self.money_hold = {"quest": plan.get("quest"), "field": f}
                self.cdp.eval(f"JSON.stringify(window.DVM.money(true, {json.dumps(f)}))")    # équipement et potions POUR ce champ
                self.field = f
                self._save()
                self.event("QUEST_FIELD", field=f, quest=plan.get("quest"), goal=goal, p=plan.get("p"),
                           why=v.get("why") or "quête > mode argent",
                           quest_h=None if quest_h == float("inf") else quest_h, money_h=v.get("money"))
            elif better and f != self.money_hold.get("field"):
                # même quête (ou la suivante), objectif suivant dans un autre champ : y aller
                self.money_hold = {"quest": plan.get("quest"), "field": f}
                self.cdp.eval(f"JSON.stringify(window.DVM.money(true, {json.dumps(f)}))")
                self.field = f
                self._save()
                self.event("QUEST_FIELD", field=f, quest=plan.get("quest"), goal=goal, p=plan.get("p"),
                           why="objectif suivant de la quête")
            elif better:
                self.money_hold["quest"] = plan.get("quest")
            elif self.money_hold:
                self.money_hold = None
                self.cdp.eval("JSON.stringify(window.DVM.money(true))")
                self.event("DVM_MONEY", on=True, why="mode argent > quête", quest_h=quest_h, money_h=v.get("money"))
            return
        if f in FIELDS:
            self.quest_side_goals(plan, now)          # fabriquer / boire : aussi hors mode argent (19/12)
        if f in FIELDS and f != self.field:
            self.cdp.eval(build("dvm_set", ["field"] + f.split()))
            self.field = f
            self._save()
            self.event("QUEST_FIELD", field=f, quest=plan.get("quest"), goal=plan.get("goal"), p=plan.get("p"), why="replan")

    def quest_side_goals(self, plan, now):
        """Objectifs sans champ de la quête visée : fabriquer (commande à l'établi de DVM) et boire (consommable ajouté
        aux boosts de DVM). Une commande par objet toutes les 30 min au plus."""
        done = getattr(self, "_side_t", {})
        self._side_t = done
        seen = set()
        for r in (plan.get("rest") or []) + (plan.get("side") or []):
            if not isinstance(r, dict) or (r.get("t"), r.get("mat")) in seen:
                continue
            seen.add((r.get("t"), r.get("mat")))
            mat, left = r.get("mat"), int(r.get("left") or 0)
            if not (isinstance(mat, str) and IDENT.match(mat)) or left <= 0 or now - done.get((r.get("t"), mat), 0) < 1800:
                continue
            try:
                if r.get("t") == "craft" and left <= 100:
                    self.cdp.eval(f"window.DVM.addCraft({json.dumps(mat)}, {left})")      # s'ajoute (dvm_craft remplaçait la commande)
                elif r.get("t") == "use":
                    self.cdp.eval(f"(window.DVM.boosts = [...new Set([...(window.DVM.boosts || []), {json.dumps(mat)}])]"
                                  f".filter(k => window.__mine.CONSUMABLES[k]), window.DVM.must = {{...(window.DVM.must || {{}}), "
                                  f"[{json.dumps(mat)}]: {left}}}, 'ok')")
                    # à boire mais pas en stock : le fabriquer d'abord (21/12 : tonicKeen et fertilizer à 0, quêtes figées)
                    try:
                        have = int(self.cdp.eval(f"window.__mine.state.mats[{json.dumps(mat)}] | 0") or 0)
                    except (TypeError, ValueError):
                        have = 0
                    if have < left <= 100:
                        self.cdp.eval(f"window.DVM.addCraft({json.dumps(mat)}, {left - have})")
                else:
                    continue
            except Exception:
                continue
            done[(r.get("t"), mat)] = now
            self.event("QUEST_GOAL", quest=plan.get("quest"), t=r.get("t"), mat=mat, left=left)

    def write_quest_status(self, plan, unreachable, better, v):
        """Statut de chaque quête active pour l'onglet Missions (bridge/quest_status.json)."""
        try:
            allq = json.loads(self.cdp.eval("window.DVM.questAll ? window.DVM.questAll() : '[]'") or "[]")
        except Exception:
            allq = []
        out = {}
        for q in allq:
            name = str(q.get("quest") or "")[:60]
            bad = [r.get("field") for r in q.get("rest") or [] if r.get("t") == "mine" and r.get("field") and not self.field_ok(r.get("field"))]
            if bad:
                st = "bloquée : champ inaccessible (" + ", ".join(bad) + ")"
            elif name == plan.get("quest") and better:
                st = "en cours" + (" (" + v["why"] + ")" if v.get("why") else " (rapporte plus que le mode argent)")
            elif q.get("unlocks"):
                st = "à faire ensuite (débloque " + ", ".join(f"{k} {w}" for k, w in q["unlocks"].items()) + ")"
            elif not [r for r in q.get("rest") or [] if r.get("t") == "mine"]:
                st = "en cours (fabrication, matières)"
            else:
                st = "écartée : pas rentable"
            out[name] = st
        try:
            tmp = os.path.join(self.bridge, "quest_status.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "quests": out}, f, ensure_ascii=False)
            os.replace(tmp, os.path.join(self.bridge, "quest_status.json"))
        except OSError:
            pass

    def turn_in(self, ids):
        self.money_hold = None          # quête rendue : le mode argent reprend (sauf si la suivante rapporte plus)
        field0 = self.field
        try:
            self.cdp.eval("(window.DVM.stop(), 'ok')")
            for _ in range(90):
                if self.cdp.eval("window.DVM.phase === 'idle'") is True:
                    break
                time.sleep(1)
            for q in ids:
                J = json.dumps(q)
                title = self.cdp.eval(f"(() => {{ const M = window.__mine, C = M.QUEST_CHAINS.find(c => c.id === {J}); "
                                      f"const i = M.state.quests[{J}].i, Q = C && (C.quests[i] || (C.gen && C.gen(i - C.quests.length))); return Q ? Q.title : ''; }})()")
                raw = self.cdp.eval(f"window.DVM.questTurnIn({J})", timeout=240, wait=True)
                r = json.loads(raw) if raw else {"ok": False, "why": "pas de réponse"}
                if r.get("ok") and r.get("accepted"):
                    self.event("QUEST_ACCEPTED", npc=q, next=r.get("next"))
                elif r.get("ok"):
                    self.event("QUEST_TURNED_IN", npc=q, quest=str(title or "")[:40], reward=r.get("reward"),
                               next=r.get("next"))
                    if self.on_turn_in:
                        self.on_turn_in(str(title or ""), r.get("reward"))
                else:
                    # acceptation impossible (chaîne verrouillée) : ne pas y retourner toutes les 30 min
                    self.quest_retry[q] = time.time() + (21600 if "acceptation" in str(r.get("why")) else 1800)
                    self.event("QUEST_TURNIN_FAIL", npc=q, why=str(r.get("why"))[:80])
            plan = json.loads(self.cdp.eval("window.DVM.questPlan()") or "{}")
            field = plan.get("field") if self.field_ok(plan.get("field")) else field0
            if plan.get("field"):
                self.event("QUEST_FIELD", field=field, quest=plan.get("quest"), goal=plan.get("goal"), p=plan.get("p"))
            if self.money and plan.get("slow"):
                field = field0          # champ pauvre : le mode argent décide, pas de détour (22/12 : Hot Spring Rocks après BLACK GLASS)
            elif self.money and plan.get("unlocks") and self.field_ok(plan.get("field")):
                self.money_hold = {"quest": plan.get("quest"), "field": plan["field"]}    # repartir droit vers ce champ
        except Exception as e:
            self.log(f"remise de quête : {e}")
            field = field0
        self.quest_wait = None
        self.t_replan = 0.0             # quête suivante comparée tout de suite (22/12 : BLACK GLASS, sans déblocage, attendait 10 min)
        self.active = False
        try:
            self.go_home()
            self.start(field or "Quartz Ring")
        except Exception as e:
            self.fail(f"relance après remise : {e}")

    # ------------------------------------------------------------ mémoire (bridge/dvm_learned.json)
    def _learned_path(self):
        return os.path.join(self.bridge, "dvm_learned.json")

    def save_learned(self):
        """Fusionne ce que DVM a mesuré dans dvm_learned.json : recharges, et par champ (outil, sac) les mesures."""
        self.t_learned = time.time()
        try:
            raw = self.cdp.eval("window.DVM && window.DVM.learnedExport ? window.DVM.learnedExport() : ''")
            cur = json.loads(raw) if raw else None
        except Exception as e:
            self.log(f"dvm_learned : lecture impossible ({e})")
            return
        if not cur or not cur.get("field"):
            return
        try:
            data = json.load(open(self._learned_path(), encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("cds", {}).update({k: v for k, v in (cur.get("cds") or {}).items() if isinstance(v, (int, float))})
        if isinstance(cur.get("fm"), dict):
            data.setdefault("fm", {}).update({k: v for k, v in cur["fm"].items() if k in FIELDS and isinstance(v, dict)})
        # dépenses de l'heure (limite de 15 %/h) et lot de charms en cours : gardés d'un rechargement à l'autre
        data["spent"] = [x for x in (cur.get("spent") or []) if isinstance(x, dict)][-200:]
        data["upTo"] = {"n": cur["upTo"], "t": time.time()} if isinstance(cur.get("upTo"), int) and cur["upTo"] > 0 else None   # convoyeur commandé
        data["lot"] = {"n": cur["lot"], "t": time.time()} if isinstance(cur.get("lot"), int) and cur["lot"] > 0 else None
        key = f"{cur['field']}|tool{cur.get('tool')}|bag{cur.get('bagCap')}"
        m = cur.get("m") or {}
        rate = (m.get("mineN") or 0) / max(1.0, m.get("mineT") or 0)
        data.setdefault("fields", {})[key] = {
            "field": cur["field"], "tool": cur.get("tool"), "bagCap": cur.get("bagCap"), "sellLv": cur.get("sellLv"),
            "m": m, "crystals_per_s": round(rate, 2), "coins_per_crystal": m.get("perC"),
            "trip_s": round((m.get("over") or 0) / m["overN"], 1) if m.get("overN") else None,
            "got": cur.get("got"), "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        tmp = self._learned_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._learned_path())

    def load_learned(self, field):
        """Réinjecte les mesures (données numériques seulement, bornées côté JS) pour ne pas repartir de zéro."""
        try:
            data = json.load(open(self._learned_path(), encoding="utf-8"))
        except (OSError, ValueError):
            return
        cds = {k: float(v) for k, v in (data.get("cds") or {}).items()
               if re.match(r"^[a-z]{2,12}$", str(k)) and isinstance(v, (int, float))}
        try:
            tool = self.cdp.eval("window.__mine.state.tool")
            cap = self.cdp.eval("window.__mine.bagCap()")
        except Exception:
            tool = cap = None
        f = (data.get("fields") or {}).get(f"{field}|tool{tool}|bag{cap}") or {}
        mm = {k: float(v) for k, v in (f.get("m") or {}).items()
              if k in ("mineT", "mineN", "over", "overN", "perC") and isinstance(v, (int, float))}
        payload = {"cds": cds, "fm": data.get("fm") or {}, "field": field, "tool": tool, "bagCap": cap, "m": mm,
                   "spent": data.get("spent") or []}
        lot = data.get("lot") or {}
        if isinstance(lot.get("n"), int) and time.time() - float(lot.get("t") or 0) < 6 * 3600:
            payload["lot"] = lot["n"]
        up = data.get("upTo") or {}
        if up.get("n") and time.time() - up.get("t", 0) < 6 * 3600:
            payload["upTo"] = up["n"]
        try:
            r = self.cdp.eval(f"window.DVM.learnedImport({json.dumps(payload)})")
            self.log(f"dvm_learned réinjecté : {str(r)[:160]}")
        except Exception as e:
            self.log(f"dvm_learned : réinjection impossible ({e})")

    # ------------------------------------------------------------ achats
    def shop_check(self, st):
        try:
            targets = json.load(open(os.path.join(HERE, "shop_targets.json"), encoding="utf-8"))
        except (OSError, ValueError):
            return
        coins, mats = st.get("coins") or 0, st.get("mats") or {}
        now = time.time()
        for t in targets:
            if t.get("status") != "à acheter":
                continue
            cost = t.get("coins", 0)
            if coins - cost < RESERVE or cost > self.share() * coins:
                continue
            if any((mats.get(k) or 0) < n for k, n in (t.get("items") or {}).items()):
                continue
            if now - self.shop_seen.get(t["id"], 0) < 3600:
                continue
            self.shop_seen[t["id"]] = now
            self.event("SHOP_CHECK", id=t["id"], name=t.get("name"), coins=cost, items=t.get("items"),
                       where=t.get("where"), money=coins)

    def progress(self):
        """Contenu de progress.json (format COORDINATION.md) depuis les données exactes."""
        st = self.status or {}
        qs = st.get("quests") or []
        q = None
        for x in qs:
            goals, p = x.get("goals") or [], x.get("p") or []
            if goals and p:
                q = {"name": str(x.get("title") or "")[:40], "giver": str(x.get("npc") or "")[:40],
                     "done": sum(min(int(v or 0), int(g.get("n", 0))) for v, g in zip(p, goals)),
                     "goal": sum(int(g.get("n", 0)) for g in goals)}
                break
        return {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "quest": q, "skills": ["SLASH"], "last_skill": "SLASH",
                "quests_all": [{"npc": x.get("npc"), "title": x.get("title"), "p": x.get("p"),
                                "goals": [g.get("n") for g in (x.get("goals") or [])]} for x in qs]}
