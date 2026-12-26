"""La course au classement (Alix, 26/12) : 15 milliards au compteur TOP MINERS, puis retour en automatique, sans IA.

Commence seule, une fois la grande dépense des 5 milliards finie. Le bot mine tout du long, arrivée comprise : aucune nouvelle grande dépense.
Toutes les 5 min : le classement est gardé (bridge/classement.jsonl). Toutes les heures : compteur et vitesse du 1er et de nous, heure du
dépassement et heure d'arrivée (bridge/course.jsonl, événement RACE_HOUR).
À 15 milliards, une seule fois, même après un reboot (bridge/race_state.json) : IA coupée (BRAIN_OFF pour le brain, chat_in/ia/OFF pour
l'agent de chat et le proxy de sortie, control/COURSE_FINIE pour la session et sa boucle), page d'état en erreur 10 min, bilan régénéré,
règles d'achat du mode automatique (remboursé en moins de 72 h, plus de tirages)."""
import json
import os
import time
from collections import deque
from datetime import datetime

import longrun

TARGET = 15_000_000_000
HOUR_S = 3600
KEEP_S = 26 * 3600
MIN_COVER = 0.8              # relevés sur moins de 80 % de la fenêtre : vitesse « non mesurée » plutôt qu'une étiquette fausse
REPORT_MAX_S = 3600
# Tirages de charms jusqu'au 10e COINS FROM CRYSTAL (Alix, 26/12) : une fois 1ers avec 150 M d'avance, 4 h au plus, et pas s'il reste moins de 35 h
COINS_WANTED = 10
COINS_LEAD = 150_000_000
COINS_MAX_S = 4 * HOUR_S
COINS_LEFT_H = 35
COINS_LOT = 30_000           # le plus gros lot accepté par dvm_lot ; relancé s'il se vide avant la fin
COINS_JS = "JSON.stringify([window.__mine.state.charms.filter(c => c.k === 'xCoin' && !c.lv).length, window.DVM.lot | 0])"


def big(n):
    return f"{int(round(n)):,}".replace(",", ".")


def clock(t):
    return time.strftime("%d/%m à %Hh%M", time.localtime(t))


class Race:
    def __init__(self, goal, dvm, bridge, event, log, *, target=None, chat_in=None, report=None):
        self.goal, self.dvm, self.bridge, self.event, self.log = goal, dvm, bridge, event, log
        self.chat_in = chat_in or os.environ.get("CHAT_IN_DIR", "/chat_in")
        self.report = report or longrun.Report(bridge, event, log)
        self.path = os.path.join(bridge, "race_state.json")
        self.hist_path = os.path.join(bridge, "classement.jsonl")
        try:
            self.s = json.load(open(self.path, encoding="utf-8"))
        except (OSError, ValueError):
            self.s = {}
        self.s.setdefault("target", target or TARGET)
        self.s.setdefault("phase", "attente")
        self.t_watch = 0
        self.hist = deque()                  # (heure, notre compteur, {joueur: compteur}) sur 26 h
        self.load_hist()
        if self.s["phase"] in ("attente", "course") and os.path.exists(self.marker()):       # état perdu, repère présent : la course est finie
            self.s.update(phase="fini", cut=True)
            self.save()

    # ------------------------------------------------------------ état
    def marker(self):
        return os.path.join(self.bridge, "control", "COURSE_FINIE")

    def save(self):
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.s, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(self.path + ".tmp", self.path)

    def active(self):
        return self.s["phase"] == "course"

    def auto(self):
        """Règles du mode automatique (72 h, aucun tirage) : la grande dépense est faite et la course n'est pas en cours."""
        return self.goal.done() and not self.active()

    def marks(self):
        """Pour la page d'état : ceux des 5 milliards, puis l'arrivée aux 15 milliards."""
        m = dict(self.goal.marks())
        if self.s.get("t_reached"):
            m.update(hit=self.s["t_reached"], billions=round(self.s["target"] / 1e9))
        return m

    # ------------------------------------------------------------ classement
    def load_hist(self):
        try:
            with open(self.hist_path, encoding="utf-8") as f:
                rows = f.readlines()[-400:]
        except OSError:
            return
        for x in rows:
            try:
                d = json.loads(x)
                self.hist.append((float(d["t"]), float(d["mine"]), {str(n): float(v) for n, v in d["top"]}))
            except (ValueError, KeyError, TypeError):
                pass

    def record(self, board, now=None):
        """Appelé à chaque lecture du classement (toutes les 5 min) : une ligne par relevé, course ou pas."""
        now = now or time.time()
        try:
            top = [[str(n), float(v)] for n, v in (board.get("top") or [])[:6] if n != board.get("me")]
            mine = float(board["coins_all"])
        except (KeyError, TypeError, ValueError):
            return
        self.hist.append((now, mine, dict(top)))
        while self.hist and now - self.hist[0][0] > KEEP_S:
            self.hist.popleft()
        try:
            with open(self.hist_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(now), "mine": int(mine), "rank": board.get("rank"), "top": [[n, int(v)] for n, v in top]}, ensure_ascii=False) + "\n")
            longrun.trim(self.hist_path, 2_000_000, 3000)
        except OSError as e:
            self.log(f"course, classement : {e}")

    def speed(self, who=None, window=HOUR_S, now=None):
        """Pièces par heure sur la fenêtre (None : nous). None s'il manque des relevés."""
        now = now or time.time()
        P = [(t, m if who is None else top.get(who)) for t, m, top in self.hist if now - t <= window + 450]
        P = [(t, v) for t, v in P if v is not None]
        if len(P) < 2 or P[-1][0] - P[0][0] < window * MIN_COVER:
            return None
        return (P[-1][1] - P[0][1]) / (P[-1][0] - P[0][0]) * 3600

    def forecast(self, now=None):
        """Où on en est : le meilleur autre joueur, l'écart (positif : il est devant), les vitesses, l'heure du croisement et de l'arrivée."""
        now = now or time.time()
        if not self.hist:
            return None
        _, mine, top = self.hist[-1]
        if not top:
            return None
        name, val = max(top.items(), key=lambda x: x[1])
        us1, us6 = self.speed(None, HOUR_S, now), self.speed(None, 6 * HOUR_S, now)
        him1, him6 = self.speed(name, HOUR_S, now), self.speed(name, 6 * HOUR_S, now)
        d = {"t": round(now), "ts": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"), "mine": int(mine), "other": name, "other_v": int(val),
             "gap": int(val - mine), "us_1h": us1, "us_6h": us6, "him_1h": him1, "him_6h": him6, "cross": None, "arrive": None}
        us, him = us6 if us6 is not None else us1, him6 if him6 is not None else him1
        if us and us > 0:
            d["arrive"] = round(now + max(0, self.s["target"] - mine) / us * 3600)
            if him is not None and (us - him) * d["gap"] > 0:          # l'écart se ferme : nous derrière et plus rapides, ou devant et plus lents
                d["cross"] = round(now + d["gap"] / (us - him) * 3600)
        return {k: round(v) if isinstance(v, float) else v for k, v in d.items()}

    def hourly(self, now):
        if now - float(self.s.get("t_hour") or 0) < HOUR_S:
            return
        d = self.forecast(now)
        if not d:
            return
        self.s["t_hour"] = now
        ahead = d["gap"] <= 0
        if self.s.get("ahead") is not None and self.s["ahead"] != ahead:
            self.event("RACE_LEAD", ahead=ahead, gap=d["gap"])
            self.dvm.notify((f"1re PLACE : {big(d['mine'])} au compteur, {big(-d['gap'])} d'avance sur {d['other']}." if ahead else
                             f"1re place perdue : {d['other']} est devant de {big(d['gap'])}."))
        self.s["ahead"] = ahead
        self.save()
        try:
            with open(os.path.join(self.bridge, "course.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        except OSError as e:
            self.log(f"course, relevé : {e}")
        self.event("RACE_HOUR", **{k: d[k] for k in ("mine", "gap", "us_1h", "us_6h", "him_1h", "him_6h", "cross", "arrive")})

    def lines(self, now=None):
        """Lignes du compte rendu de 20 h."""
        d = self.forecast(now) if self.active() else None
        if not d:
            return []
        m = lambda v: "non mesuré" if v is None else f"{v / 1e6:.1f} M/h".replace(".", ",")
        side = "de retard sur" if d["gap"] > 0 else "d'avance sur"
        gap = f"{big(abs(d['gap']))} {side} {d['other']}"
        when = ("dépassement prévu le " + clock(d["cross"]) if d["gap"] > 0 else "il nous rattraperait le " + clock(d["cross"])) if d["cross"] else \
               ("pas de dépassement à ces vitesses" if d["gap"] > 0 else "l'écart grandit")
        return [f"Course : {gap} ; {when}", self.coins_line(),
                f"Vitesses sur 1 h et 6 h : nous {m(d['us_1h'])} et {m(d['us_6h'])}, lui {m(d['him_1h'])} et {m(d['him_6h'])}",
                "Arrivée à 15 milliards : " + (clock(d["arrive"]) if d["arrive"] else "non calculable")]

    def hours_left(self, total, per_h):
        """Heures avant les 15 milliards : au-delà, un achat n'est pas remboursé à temps."""
        v = self.speed(None, 6 * HOUR_S) or self.speed(None, HOUR_S) or per_h
        if not self.active() or not total or not v or v <= 0:
            return None
        return max(0.0, (self.s["target"] - total) / v)

    # ------------------------------------------------------------ 10e COINS FROM CRYSTAL
    def coins_ready(self, now):
        """Les trois conditions d'Alix pour lancer les tirages. Un relevé manquant ou trop vieux vaut non."""
        d = self.forecast(now)
        if not d or now - self.hist[-1][0] > 900 or self.goal.board().get("rank") != 1 or -d["gap"] < COINS_LEAD:
            return None
        v = d["us_6h"] or d["us_1h"]
        if not v or v <= 0 or (self.s["target"] - d["mine"]) / v < COINS_LEFT_H:
            return None
        return -d["gap"]

    def coins_tick(self, now):
        st = self.s.setdefault("coins", {"phase": "attente"})
        ph = st["phase"]
        if ph == "fini" and now - st["t1"] > 600:
            return
        if ph == "tirage" and now - st["t0"] >= COINS_MAX_S:             # la limite de temps passe avant tout, page lisible ou non
            return self.coins_to("arret", now, why="4 h écoulées")
        if self.dvm.admin_stopped() or not self.dvm.active:
            return
        lead = self.coins_ready(now) if ph == "attente" else None
        if ph == "attente" and lead is None:
            return
        try:
            n, lot = json.loads(self.goal.js(COINS_JS))
        except (ValueError, TypeError, OSError, RuntimeError):
            return                           # page illisible : nouvel essai au prochain tour
        if ph in ("arret", "fini"):
            if lot:                          # un rechargement peut remettre le lot gardé sur disque
                self.dvm.command("dvm_lot", ["0"])
            elif ph == "arret":
                self.coins_to("fini", now, n=n)
                self.dvm.notify(f"Tirages finis ({st['why']}) : {n} COINS FROM CRYSTAL, {round((now - st['t0']) / 60)} min. Le minage normal reprend.")
            return
        if n >= COINS_WANTED:
            self.dvm.command("dvm_set", ["optPlein", "1"])
            st.setdefault("t0", now)
            return self.coins_to("arret", now, why=f"{n}e obtenu")
        if ph == "attente":
            if self.dvm.command("dvm_lot", [str(COINS_LOT)]) == "refusé":
                return
            self.coins_to("tirage", now, t0=now, n0=n, lead=lead)
            self.dvm.notify(f"1ers avec {big(lead)} d'avance : tirages de charms lancés pour le 10e COINS FROM CRYSTAL (+6 %), 4 h au plus. "
                            "Le compteur avance peu pendant ce temps.")
        elif not lot:
            self.dvm.command("dvm_lot", [str(COINS_LOT)])

    def coins_to(self, phase, now, **kw):
        self.s["coins"].update(phase=phase, t1=now, **kw)
        self.save()
        self.event("COINS_DRAW", phase=phase, **kw)

    def coins_line(self):
        st = self.s.get("coins") or {}
        return "10e COINS FROM CRYSTAL : " + {"tirage": "tirages en cours", "arret": "tirages finis", "fini": st.get("why") or "fini"}.get(
            st.get("phase"), "tirages après la 1re place, avec 150 M d'avance")

    # ------------------------------------------------------------ déroulé
    def counter(self):
        try:
            return float(self.goal.js("window.__mine && window.__mine.state ? Math.floor(window.__mine.state.coinsAll || 0) : 0") or 0)
        except Exception:
            return 0.0

    def tick(self, now=None):
        """À chaque tour du bot, minage ou non. Rien ici n'arrête le minage."""
        now = now or time.time()
        ph = self.s["phase"]
        if ph == "fini" or now - self.t_watch < 15 and ph != "bilan":
            return
        self.t_watch = now
        if ph == "attente":
            if self.goal.done():
                c = self.counter()
                if c > 0:
                    self.s.update(phase="course", t0=now, c0=int(c))
                    self.save()
                    self.event("RACE_START", counter=int(c), target=self.s["target"])
                    self.dvm.apply_rules()
            return
        if ph == "course":
            self.hourly(now)
            try:
                self.coins_tick(now)
            except Exception as e:           # jamais au prix de l'arrivée
                self.log(f"course, tirages : {type(e).__name__} {str(e)[:120]}")
            total = self.counter()
            if total < self.s["target"]:
                return
            rk = self.goal.ranked(now)
            if rk is not None and rk < self.s["target"]:
                return                       # le classement se relit toutes les 5 min
            self.s.update(phase="bilan", t_reached=now, counter=int(total), t_phase=now, rank=self.goal.board().get("rank"), cut=False)
            self.save()
            self.event("RACE_HIT", counter=int(total), target=self.s["target"])
        if not self.s.get("cut"):
            self.arrive(now)
        if self.goal.report.p is None and (self.report.run(now, ("--course",)) is not None or now - self.s["t_phase"] > REPORT_MAX_S):
            self.s.update(phase="fini", t_done=now)
            self.save()
            self.event("RACE_DONE")

    def arrive(self, now):
        """IA coupée, règles automatiques. Écrit une seule fois : Alix peut tout rallumer ensuite sans que ce code recoupe."""
        text = f"Course finie le {clock(now)} : IA coupée (Alix, 26/12). Pour la rallumer : supprimer ce fichier.\n"
        for p in (os.path.join(self.bridge, "control", "BRAIN_OFF"), os.path.join(self.chat_in, "ia", "OFF")):
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
            except OSError as e:
                self.log(f"course, coupure de l'IA : {e}")
                return                       # nouvel essai au prochain tour
        try:
            with open(self.marker(), "w", encoding="utf-8") as f:
                json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "compteur": self.s["counter"], "rang": self.s.get("rank"),
                           "note": "Repère : la course est finie. La session interactive arrête sa boucle ; le bot continue seul."}, f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.log(f"course, repère : {e}")
            return
        self.dvm.apply_rules()
        self.s["cut"] = True
        self.save()
        self.dvm.notify(f"15 MILLIARDS ATTEINTS : {big(self.s['counter'])} au compteur TOP MINERS, rang {self.s.get('rank') or '?'}. L'IA est coupée "
                        "(brain, agent de chat, accès à l'API). Le bot continue de miner seul, achats remboursés en moins de 72 h, sans tirages. Le bilan se régénère.")
