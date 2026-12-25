"""Objectif du classement (Alix, 25/12) : à 5 milliards au compteur TOP MINERS, une seule grande dépense, puis le minage reprend, sans IA.

Ordre : fin de la vente en cours -> arrêt du minage -> vente du sac -> grande dépense -> bilan -> reprise du minage, sans limite de durée.
L'étape en cours est gardée dans bridge/goal_state.json : un plantage du navigateur, un rechargement du bot ou un reboot reprend au même
point, et une étape finie ne se rejoue jamais. bridge/control/GOAL_REACHED n'est qu'un repère : il ne bloque rien. Il sert aussi de
seconde trace : si goal_state.json est perdu, sa présence suffit à ne pas recommencer.

Grande dépense : actions normales du jeu, une à la fois (DVM.finGo), à leur rythme. D'abord ce qui reste acquis (boutiques, du
plus utile au moins utile, puis convoyeur niveau par niveau), ensuite œufs et charms. Réserve, remboursement et plafond horaire ne
s'appliquent plus ici. Deux échecs : achat suivant. Fin : plus rien d'achetable, 6 h, avertissement ou expulsion.

Après la reprise : achats remboursés en moins de 72 h seulement, plus de tirages (dvm.py, after_goal)."""
import json
import os
import re
import time

import longrun

TARGET = 5_000_000_000
MAX_SPEND_S = 6 * 3600
STOP_WAIT_S = 120            # fin de la vente en cours et de la boucle DVM
SELL_MAX_S = 1800            # sac invendable au bout de 30 min : on dépense quand même
LB_STALE_S = 900             # classement illisible depuis 15 min : le compteur du client suffit
OP_MAX_S = {"sell": 420, "buy": 420, "conv": 150, "nest": 240, "table": 900, "equip": 90}
SESSION_S = 600              # une séance à la table ; entre deux, l'œuf prêt est ouvert et la mémoire vérifiée
EQUIP_S = 180               # gardées à la fin pour porter les meilleurs charms
LOST_S = 300                 # jeu absent depuis 5 min : navigateur relancé
MEM_MAX = 0.85
REPORT_MAX_S = 3600          # bilan toujours pas fini : le minage reprend quand même
SAMPLE_S = 300
CSV = "releve_5min.csv"
IDENT = re.compile(r"^[A-Za-z0-9_]{1,24}$")


def reached_path(bridge):
    return os.path.join(bridge, "control", "GOAL_REACHED")


def reached(bridge):
    return os.path.exists(reached_path(bridge))


def money(n):
    return f"{int(n):,}".replace(",", ".")


class Goal:
    def __init__(self, dvm, bridge, event, log, *, target=None, kill=None, mem=None, report=None):
        self.dvm, self.bridge, self.event, self.log = dvm, bridge, event, log
        self.kill, self.mem = kill or (lambda: 0), mem or (lambda: 0.0)
        self.report = report or longrun.Report(bridge, event, log)
        self.path = os.path.join(bridge, "goal_state.json")
        try:
            self.s = json.load(open(self.path, encoding="utf-8"))
        except (OSError, ValueError):
            self.s = {}
        self.s.setdefault("target", target or TARGET)
        self.s.setdefault("phase", "veille")
        self.t_watch = self.t_sample = self.t_kill = self.t_lost = 0
        self.op = None                       # {"op", "arg", "t", "n", "key", "name"}
        self.last = None                     # dernier (heure, compteur) du relevé
        if self.s["phase"] == "veille" and reached(bridge):      # état perdu, repère présent : la dépense est déjà faite
            self.s["phase"] = "fini"
            self.save()

    # ------------------------------------------------------------ outils
    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.s, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())             # un reboot juste après ne doit pas faire recommencer la dépense
        os.replace(tmp, self.path)

    def running(self):
        """Objectif atteint, grande dépense ou bilan en cours : ni minage, ni reprise automatique, ni routine."""
        return self.s["phase"] in ("arret", "vente", "depense", "fin", "bilan")

    def done(self):
        """Grande dépense faite : le minage a repris, avec les règles d'après l'objectif."""
        return self.s["phase"] == "fini"

    def marks(self):
        """Pour la page d'état : heure de l'arrivée (erreur de 10 min) et heure de la reprise (rien n'a été miné pendant la dépense)."""
        return {"goal": self.s["phase"], "hit": self.s.get("t_reached"), "since": self.s.get("t_resume")}

    def daily(self, now=None):
        """Bilan du jour, sauf pendant les étapes finales, qui font le leur."""
        if not self.running():
            self.report.daily(now)

    def board(self):
        try:
            return json.load(open(os.path.join(self.bridge, "leaderboard.json"), encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def ranked(self, now):
        """Notre valeur au classement TOP MINERS, ou None si elle est absente ou trop vieille."""
        d = self.board()
        try:
            if now - os.path.getmtime(os.path.join(self.bridge, "leaderboard.json")) > LB_STALE_S:
                return None
            return next((float(v) for n, v in d.get("top") or [] if n == d.get("me")), None)
        except (OSError, TypeError, ValueError):
            return None

    def js(self, expr, **kw):
        return self.dvm.cdp.eval(expr, **kw)

    def state(self):
        """État lu dans la page ; None si le jeu n'est pas là (navigateur relancé, menus)."""
        try:
            d = json.loads(self.js("window.DVM && window.DVM.finState ? window.DVM.finState() : 'null'") or "null")
        except Exception:
            return None
        return d if isinstance(d, dict) and d.get("live") else None

    def trace(self, **kw):
        """Une ligne par achat ou étape de la grande dépense : la section du bilan vient d'ici."""
        with open(os.path.join(self.bridge, "grande_depense.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **kw}, ensure_ascii=False) + "\n")

    def equipment(self):
        try:
            return json.loads(self.js("JSON.stringify(window.DVM.finEquip())"))
        except Exception:
            return None

    # ------------------------------------------------------------ avant l'objectif
    def hours_left(self, total, per_h):
        """Heures avant l'objectif, au gain mesuré : au-delà, un achat n'est plus remboursé à temps (Alix, 25/12). None : pas d'objectif en cours."""
        if self.s["phase"] != "veille" or not total or not per_h or per_h <= 0:
            return None
        return max(0.0, (self.s["target"] - total) / per_h)

    def sample(self, now=None):
        """Relevé toutes les 5 min pour le bilan : compteur, argent, rang, gain/h, champ. Continue pendant la dépense."""
        now = now or time.time()
        if now - self.t_sample < SAMPLE_S:
            return
        self.t_sample = now
        try:
            c = json.loads(self.js("(() => { const S = window.__mine && window.__mine.state; return S ? JSON.stringify([Math.floor(S.coinsAll || 0), Math.floor(S.coins)]) : 'null'; })()") or "null")
        except Exception:
            c = None
        if not (isinstance(c, list) and len(c) == 2):
            return
        st, p = self.dvm.status or {}, os.path.join(self.bridge, CSV)
        gain = round((c[0] - self.last[1]) / (now - self.last[0]) * 3600) if self.last and now > self.last[0] else ""
        self.last = (now, c[0])
        new = not os.path.exists(p)
        with open(p, "a", encoding="utf-8") as f:
            if new:
                f.write("heure,compteur,argent,rang,gain_h,champ,etape\n")
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now))},{c[0]},{c[1]},{self.board().get('rank') or ''},{gain},"
                    f"{(st.get('field') or '') if self.dvm.active else ''},{self.s['phase']}\n")

    def watch(self, now=None):
        """Toutes les 15 s : le compteur du client ET le classement du serveur ont atteint l'objectif."""
        now = now or time.time()
        if self.s["phase"] != "veille" or now - self.t_watch < 15:
            return False
        self.t_watch = now
        try:
            total = float(self.js("window.__mine && window.__mine.state ? Math.floor(window.__mine.state.coinsAll || 0) : 0") or 0)
        except Exception:
            return False
        if total < self.s["target"]:
            return False
        rk = self.ranked(now)
        if rk is not None and rk < self.s["target"]:
            return False                     # le classement se relit toutes les 5 min : on mine encore un peu
        self.s.update(phase="arret", t_reached=now, counter=int(total), t_phase=now, rank=self.board().get("rank"))
        self.save()
        self.event("GOAL_HIT", counter=int(total), target=self.s["target"])
        self.dvm.notify(f"OBJECTIF ATTEINT : {money(total)} au compteur TOP MINERS. Ensuite, tout seul : vente du sac, dépense de tout "
                        "l'argent (6 h au plus), bilan, puis reprise du minage.")
        return True

    # ------------------------------------------------------------ après l'objectif
    def to(self, phase, now):
        self.s.update(phase=phase, t_phase=now)
        self.op = None
        self.save()
        self.event("GOAL_PHASE", phase=phase)

    def step(self, cut=None, paused=False, now=None):
        """Un pas des étapes finales. cut : avertissement ou expulsion (coupe aussi la dépense). Renvoie False si le jeu n'est pas là."""
        now = now or time.time()
        ph = self.s["phase"]
        self.dvm.resume = None               # pas de reprise du minage avant la fin de la dépense et du bilan
        if ph == "fin":
            self.finish(now)
            return True
        if ph == "bilan":
            if self.report.run(now, ("--final",)) is not None or now - self.s["t_phase"] > REPORT_MAX_S:
                self.back_to_work(now)
            return True
        if cut:
            if self.dvm.active:
                self.dvm.stop(reason="objectif")
            self.s["why"] = f"coupure : {cut}"
            self.to("fin", now)
            return True
        if ph == "arret":
            return self.do_stop(now)
        if ph == "depense" and now - self.s["t_spend"] >= MAX_SPEND_S:
            self.js_stop()
            self.s["why"] = "6 h écoulées"
            self.to("fin", now)
            return True
        if ph == "vente" and now - self.s["t_phase"] > SELL_MAX_S:
            self.trace(kind="etape", name="VENTE DU SAC", ok=False, why="sac non vendu en 30 min")
            self.start_spend(now, None)
            return True
        if paused:
            return True
        st = self.state()
        if not st:
            if self.live():
                try:
                    self.dvm.prepare()       # page neuve : la macro revient avec ses réglages, sans rien lancer
                except Exception as e:
                    self.log(f"objectif : macro non remise ({str(e)[:80]})")
                return True
            self.op = None                   # le résultat de l'action en cours est perdu avec la page
            self.t_lost = self.t_lost or now
            if now - self.t_lost > LOST_S:
                self.t_lost = now
                self.kill()
            return False
        self.t_lost = 0
        if self.op:
            self.poll_op(st, now)
        elif st["fin"]["busy"] or st["on"]:
            if now - self.s.get("t_idle", now) > 900:
                self.kill()
                self.s["t_idle"] = now
            self.s.setdefault("t_idle", now)
        else:
            self.s.pop("t_idle", None)
            if ph == "vente":
                if st["bag"] > 0:
                    self.run_op("sell", "vente", "VENTE DU SAC", now)
                else:
                    self.start_spend(now, st)
            else:
                self.spend(st, now)
        return True

    def live(self):
        try:
            return self.js("(() => { const M = window.__mine; return !!(M && M.state && M.NET && M.NET.live); })()") is True
        except Exception:
            return False

    def js_stop(self):
        try:
            self.js("(window.DVM && window.DVM.stop(), 'ok')")
        except Exception:
            pass

    def do_stop(self, now):
        try:
            ph = self.js("window.DVM ? window.DVM.phase : 'idle'")
        except Exception:
            ph = "idle"
        late = now - self.s["t_phase"] > STOP_WAIT_S
        if ph == "vente" and self.dvm.active and not late:
            return True                      # la vente en cours se finit
        if self.dvm.active:
            self.dvm.stop(reason="objectif atteint")
            return True
        if ph not in ("idle", None, "") and not late:
            return True
        if ph not in ("idle", None, ""):     # la boucle ne rend pas la main : page neuve, sans macro
            self.kill()
        self.to("vente", now)
        return True

    def start_spend(self, now, st):
        eq = self.equipment()
        self.s.update(t_spend=now, coins0=(st or {}).get("coins"), before=eq, fails={}, skip=[], spent=0)
        self.trace(kind="depart", coins=(st or {}).get("coins"), counter=(st or {}).get("coinsAll"), equipement=eq)
        self.to("depense", now)

    def run_op(self, op, key, name, now, *args):
        r = self.js(f"window.DVM.finGo({', '.join(json.dumps(a) for a in (op, *args))})")
        if r != "ok":
            self.log(f"objectif : {op} refusé ({r})")
            if r == "inconnu":
                self.failed(key, name, "action inconnue de la macro")
            return
        self.op = {"op": op, "key": key, "name": name, "t": now}

    def failed(self, key, name, why):
        f = self.s.setdefault("fails", {})
        f[key] = f.get(key, 0) + 1
        if f[key] >= 2 and key not in self.s.setdefault("skip", []):
            self.s["skip"].append(key)
        self.trace(kind="echec", name=name, why=str(why)[:160], essai=f[key])
        self.save()

    def poll_op(self, st, now):
        o, fin = self.op, st["fin"]
        if fin["busy"]:
            if now - o["t"] > OP_MAX_S[o["op"]]:
                self.op = None
                self.failed(o["key"], o["name"], "trop long")
                self.js_stop()
            return
        self.op, r = None, fin.get("res") or {}
        if fin.get("op") != o["op"]:         # page rechargée pendant l'action
            return
        paid = int(r.get("cout") or 0)
        self.s["spent"] = self.s.get("spent", 0) + paid
        if o["op"] == "equip":
            self.s["equipped"] = True
        elif o["op"] == "sell":
            if not r.get("ok"):
                self.log(f"objectif : sac pas vide ({r})")
            return
        elif r.get("ok"):
            self.s["equipped"] = False
            self.s.get("fails", {}).pop(o["key"], None)
            self.trace(kind={"buy": "achat", "conv": "achat", "table": "charms", "nest": "oeuf"}[o["op"]], name=o["name"], cout=paid, coins=r.get("coins"),
                       **{k: r[k] for k in ("tires", "best", "eclos") if r.get(k)})
        else:
            self.failed(o["key"], o["name"], r.get("why") or "sans effet")
        self.save()

    def shop(self):
        try:
            return [x for x in json.loads(self.js("window.DVM.finList()", timeout=60)) if IDENT.match(str(x.get("id") or ""))]
        except Exception as e:
            self.log(f"objectif : boutiques illisibles ({str(e)[:80]})")
            return []

    def spend(self, st, now):
        """Le prochain achat. Ordre : boutiques, convoyeur, œuf, charms ; sinon les meilleurs charms sont portés et c'est fini."""
        coins, skip = st["coins"], self.s.setdefault("skip", [])
        if self.mem() > MEM_MAX and now - self.t_kill > 3600:
            self.t_kill = now
            self.log("objectif : mémoire haute, navigateur relancé entre deux achats")
            self.kill()
            return
        left = MAX_SPEND_S - (now - self.s["t_spend"])
        L = [] if self.s.get("shops_done") else self.shop()
        if L and not self.s.get("blocked"):        # une fois : ce qui existe encore et pourquoi ce n'est pas acheté
            self.s["blocked"] = [{"name": x["name"], "cost": x["cost"], "why": str(x["why"])[:160]} for x in L if x.get("why")]
            for b in self.s["blocked"]:
                self.trace(kind="bloque", **b)
            self.save()
        can = sorted((x for x in L if not x.get("why") and x["kind"] in ("tool", "bag", "gear", "porte") and x["id"] not in skip and x["cost"] <= coins),
                     key=lambda x: -(x.get("gain") or 0))
        if left <= EQUIP_S:
            coins = 0                        # plus le temps d'acheter : on porte les meilleurs charms et on finit
        elif can:
            return self.run_op("buy", can[0]["id"], can[0]["name"], now, can[0]["id"])
        elif L:
            self.s["shops_done"] = True      # l'argent ne remonte plus : inutile de recalculer
        if "conv" not in skip and st["conv"] <= coins:
            return self.run_op("conv", "conv", f"CONVOYEUR {st['sellLv'] + 1}", now)
        egg = left > EQUIP_S and st["couve"] is not None and st["couve"] <= 0 or st["couve"] is None and coins >= st["egg"] and st["eclos"] < left
        if st["nid"] and "nest" not in skip and egg:
            return self.run_op("nest", "nest", "ŒUF DU NID", now)
        if st["table"] and "table" not in skip and coins >= 1000 * [1, 1, 1, 2, 3][min(5, st["table"]) - 1]:
            return self.run_op("table", "table", "TIRAGES DE CHARMS", now, min(30000, coins // 1000), int(min(SESSION_S, max(60, left - EQUIP_S))))
        if not self.s.get("equipped") and "equip" not in skip:
            return self.run_op("equip", "equip", "MEILLEUR ÉQUIPEMENT", now)
        self.s["why"] = "plus rien d'achetable"
        self.to("fin", now)

    def finish(self, now):
        """Fin de la dépense, dans tous les cas : jeu sauvegardé, repère GOAL_REACHED posé, puis le bilan."""
        s, st = self.s, self.state() or {}
        eq = self.equipment()
        try:
            self.js("(window.__mine && window.__mine.save && window.__mine.save(), 'ok')")
        except Exception:
            pass
        s.update(coins1=st.get("coins"), after=eq, t_end=now)
        self.trace(kind="fin", why=s.get("why"), coins=st.get("coins"), counter=st.get("coinsAll"), depense=s.get("spent", 0), equipement=eq)
        info = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "objectif": s["target"], "compteur": st.get("coinsAll") or s.get("counter"),
                "depense": s.get("spent", 0), "reste": st.get("coins"), "fin": s.get("why"), "note": "Simple repère : il ne bloque rien, le bot continue de miner."}
        self.to("bilan", now)                # d'abord l'étape : quoi qu'il arrive ensuite, la dépense ne recommence pas
        try:
            os.makedirs(os.path.dirname(reached_path(self.bridge)), exist_ok=True)
            with open(reached_path(self.bridge), "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.log(f"objectif, repère : {e}")
        self.event("GOAL_REACHED", **{k: info[k] for k in ("compteur", "depense", "reste", "fin")})
        self.dvm.notify(f"GRANDE DÉPENSE FINIE : {money(info['depense'])} pièces dépensées, {money(info['reste'] or 0)} restent ({info['fin']}). "
                        "Le bilan se génère, puis le minage reprend.")

    def back_to_work(self, now):
        """Reprise du minage sur une page neuve : six heures de tirages laissent la mémoire pleine. Une coupure admin reste une coupure."""
        self.dvm.ask_resume("grande dépense finie", now)      # gardé sur disque avant l'étape : un reboot entre les deux repart au minage
        self.dvm.t_resume_try = now          # premier essai dans 30 s : la vieille page a le temps de se fermer
        self.s.update(phase="fini", t_phase=now, t_resume=now)
        self.op = None
        self.save()
        self.event("GOAL_RESUME")
        self.kill()
