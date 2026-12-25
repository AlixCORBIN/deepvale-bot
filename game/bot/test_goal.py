"""Objectif des 5 milliards, joué en entier avec un faux jeu : faux compteur, faux achats, aucune pièce dépensée, aucun navigateur."""
import json
import os

import pytest

import dvm
import goal

T = 1_800_000_000.0


class Game:
    """Faux jeu : répond aux mêmes appels que la macro (finState, finList, finGo, finEquip)."""

    def __init__(self, coins=5e9, total=4.99e9, bag=500_000, shop=(), conv=73_500_000, egg=None, table=5):
        self.coins, self.total, self.bag, self.shop = float(coins), float(total), bag, [dict(x) for x in shop]
        self.sell, self.conv, self.egg, self.table = 48, conv, egg, table
        self.live, self.phase, self.fin, self.t = True, "farm", {"busy": False, "op": None, "res": None, "n": 0}, T
        self.calls, self.broken, self.hang, self.mining, self.worn = [], set(), set(), True, 0

    def eval(self, e, timeout=20, wait=False):
        if not self.live:
            raise RuntimeError("page absente")
        if "coinsAll" in e and "JSON.stringify([" in e:
            return json.dumps([int(self.total), int(self.coins)])
        if "Math.floor(window.__mine.state.coinsAll" in e:
            return self.total
        if "DVM.phase : 'idle'" in e:
            return self.phase
        if "finState()" in e:
            return json.dumps({"live": True, "fin": self.fin, "on": self.fin["busy"], "phase": self.phase, "coins": int(self.coins), "coinsAll": int(self.total),
                               "bag": self.bag, "sellLv": self.sell, "conv": round(self.conv), "egg": 10_000, "nid": True,
                               "couve": None if self.egg is None else round(self.egg - self.t), "eclos": 10_800, "table": self.table})
        if "finList()" in e:
            return json.dumps(self.shop)
        if "finEquip()" in e:
            return json.dumps({"outil": "PIOCHE", "convoyeur": self.sell})
        if "finGo(" in e:
            return self.go(*json.loads("[" + e[e.index("finGo(") + 6:-1] + "]"))
        if "DVM.stop()" in e:
            self.mining, self.phase = False, "idle"
            return "ok"
        if "M.NET.live" in e:
            return True
        return "ok"

    def go(self, op, a=None, b=None):
        assert not self.mining, "une action de fin est partie pendant le minage"
        assert not self.fin["busy"]
        self.calls.append((op, a))
        c0, r = self.coins, {"ok": True}
        if op in self.hang:
            self.fin = {"busy": True, "op": op, "res": None, "n": 0}
            return "ok"
        if op in self.broken or a in self.broken:
            r = {"ok": False, "why": "achat refusé par le jeu"}
        elif op == "sell":
            self.coins, self.total, self.bag = self.coins + self.bag, self.total + self.bag, 0
            c0 = self.coins
        elif op == "buy":
            x = next(x for x in self.shop if x["id"] == a)
            self.coins -= x["cost"]
            self.shop.remove(x)
        elif op == "conv":
            self.coins, self.sell, self.conv = self.coins - self.conv, self.sell + 1, self.conv * 1.32
        elif op == "nest":
            self.coins, self.egg = self.coins - 10_000, self.t + 10_800
        elif op == "table":
            n = min(a, 1200)
            self.coins, self.worn = self.coins - 1000 * n, 0
            r.update(tires=n, best=["CRITICAL +5"])
            self.t += b
        elif op == "equip":
            self.worn = 1
        assert self.coins >= 0, "dépense à découvert"
        self.fin = {"busy": False, "op": op, "n": 0, "res": {**r, "cout": max(0, round(c0 - self.coins)), "coins": int(self.coins)}}
        return "ok"


@pytest.fixture
def world(tmp_path):
    def build(**kw):
        b = tmp_path / "bridge"
        for d in ("control", "status", "chat"):
            (b / d).mkdir(parents=True, exist_ok=True)
        ev, g = [], Game(**kw)
        s = dvm.Supervisor(str(b), lambda k, **k2: ev.append((k, k2)), lambda m: None, cdp=g)
        s.active, s.field, s.want = True, "Obsidian Shelf", dvm.JS_VERSION
        s.prepare = lambda: None
        out = {"exit": None, "kills": 0}
        kill = lambda: out.__setitem__("kills", out["kills"] + 1)
        return b, g, s, ev, out, lambda: goal.Goal(s, str(b), s.event, lambda m: None, chat_dir=str(b / "chat"), kill=kill,
                                                   exit=lambda c: out.__setitem__("exit", c))
    return build


def board(b, v, t):
    p = b / "leaderboard.json"
    p.write_text(json.dumps({"me": "bot", "rank": 1, "top": [["bot", v], ["autre", 4.4e9]]}))
    os.utime(p, (t, t))


def play(G, g, n=600, dt=2):
    for _ in range(n):
        if G.s["phase"] == "fini":
            return
        g.t += dt
        G.step(now=g.t)
    raise AssertionError("jamais fini : " + json.dumps(G.s)[:400])


SHOP = [{"id": "bag9", "kind": "bag", "name": "SAC", "cost": 1e6, "gain": 5, "why": None}, {"id": "tool9", "kind": "tool", "name": "OUTIL", "cost": 2e6, "gain": 90, "why": None},
        {"id": "scepter", "kind": "tool", "name": "SCEPTRE", "cost": 15e6, "gain": 99, "why": "matières manquantes : elixir 0/3"}]


def trace(b):
    return [json.loads(x) for x in (b / "grande_depense.jsonl").read_text().splitlines()]


def test_enchainement_complet(world):
    b, g, s, ev, out, mk = world(coins=4.66e9, shop=SHOP)
    G = mk()
    board(b, 4.99e9, T)
    assert not G.watch(now=T)                                # pas encore à 5 milliards
    g.total = 5.0001e9
    assert not G.watch(now=T + 20)                           # le client y est, pas encore le classement
    board(b, 5.0001e9, T + 40)
    g.phase = "vente"
    assert G.watch(now=T + 40) and G.running()
    g.t = T + 41
    G.step(now=g.t)
    assert g.mining                                          # la vente en cours se finit
    g.phase = "voyage"
    play(G, g)
    ops = [c for c in g.calls]
    assert ops[0] == ("sell", None) and g.bag == 0
    assert ops[1:3] == [("buy", "tool9"), ("buy", "bag9")]   # le plus utile d'abord
    names = [o for o, _ in ops]
    assert names.index("conv") > 2 and names.index("table") > max(i for i, o in enumerate(names) if o == "conv") and names[-1] == "equip"
    assert g.sell > 55 and g.coins < 3000 and "scepter" not in [a for _, a in ops]
    assert not g.mining and not s.active and s.resume is None
    r = json.loads((b / "control" / "GOAL_REACHED").read_text())
    assert r["objectif"] == 5_000_000_000 and r["reste"] < 3000 and r["fin"] == "plus rien d'achetable"
    assert (b / "chat" / "GOAL_REACHED").exists() and out["exit"] == 0 and out["kills"] == 1
    assert json.loads((b / "status" / "mine_state.json").read_text())["cut"] == "goal"
    L = trace(b)
    assert L[0]["kind"] == "depart" and L[-1]["kind"] == "fin" and any(x["kind"] == "bloque" and x["name"] == "SCEPTRE" for x in L)
    assert sum(x.get("cout", 0) for x in L) == r["depense"] == pytest.approx(L[0]["coins"] - r["reste"], abs=2)
    texts = [json.loads(p.read_text())["text"] for p in sorted((b / "outbox").iterdir())]
    assert texts[0].startswith("OBJECTIF ATTEINT") and texts[-1].startswith("PAUSE DÉFINITIVE")
    assert "DVM_START" not in [k for k, _ in ev]             # aucun retour au minage


def reach(world, **kw):
    b, g, s, ev, out, mk = world(total=5.1e9, **kw)
    G = mk()
    assert G.watch(now=T)                                    # classement illisible : le compteur du client suffit
    return b, g, s, ev, out, mk, G


def test_deux_echecs_puis_achat_suivant(world):
    b, g, *_, G = reach(world, coins=3e6, shop=SHOP)
    g.broken = {"tool9"}
    play(G, g)
    assert [a for o, a in g.calls if o == "buy"] == ["tool9", "tool9", "bag9"]
    assert G.s["skip"] == ["tool9"] and (b / "control" / "GOAL_REACHED").exists()


def test_six_heures_au_plus_et_equipement_porte(world):
    b, g, *_, G = reach(world, coins=60e6, conv=73.5e6)      # convoyeur trop cher : 60.000 tirages, plus de 6 h
    play(G, g)
    r = json.loads((b / "control" / "GOAL_REACHED").read_text())
    assert g.worn == 1 and r["reste"] > 0
    assert G.s["t_end"] - G.s["t_spend"] <= goal.MAX_SPEND_S + 60


def test_action_bloquee_ou_jeu_perdu_finit_quand_meme(world):
    b, g, s, ev, out, mk, G = reach(world, coins=1e9)
    g.hang = {"conv"}
    for _ in range(12):
        g.t += 5
        G.step(now=g.t)
    g.live = False                                           # navigateur mort, jamais revenu
    for _ in range(300):
        if G.s["phase"] == "fini":
            break
        g.t += 100
        there = G.step(now=g.t)
        assert there is False or G.s["phase"] in ("fin", "fini")
    assert (b / "control" / "GOAL_REACHED").exists() and out["exit"] == 0 and out["kills"] > 2


def test_coupure_admin_arrete_la_depense(world):
    b, g, s, ev, out, mk, G = reach(world, coins=1e9)
    for _ in range(6):
        g.t += 5
        G.step(now=g.t)
    n = len(g.calls)
    G.step(cut="expulsion", now=g.t + 1)
    G.step(cut="expulsion", now=g.t + 2)
    assert len(g.calls) == n and "coupure" in json.loads((b / "control" / "GOAL_REACHED").read_text())["fin"]


def test_reprise_au_meme_point_apres_redemarrage(world):
    b, g, s, ev, out, mk, G = reach(world, coins=1e9)
    for _ in range(8):
        g.t += 5
        G.step(now=g.t)
    assert G.s["phase"] == "depense"
    t0 = G.s["t_spend"]
    g.fin = {"busy": False, "op": None, "res": None, "n": 0}
    G2 = mk()                                                # le bot a redémarré : même étape, même heure limite
    assert G2.running() and G2.s["t_spend"] == t0
    play(G2, g)
    assert [o for o, _ in g.calls].count("sell") == 1


def test_fichier_retire_par_alix(world):
    b, g, s, ev, out, mk, G = reach(world, coins=0, table=0)
    play(G, g)
    os.remove(b / "control" / "GOAL_REACHED")
    G2 = mk()
    assert not (b / "chat" / "GOAL_REACHED").exists() and not G2.running() and not G2.watch(now=T + 1e6)   # ne se redéclenche pas


def test_achats_avant_objectif_rembourses_a_temps(world):
    b, g, s, ev, out, mk = world(total=4e9)
    G = mk()
    assert G.hours_left(4e9, 100e6) == pytest.approx(10)
    assert G.hours_left(None, 1) is None
    egg = {"kind": "oeuf", "name": "ŒUF (couvaison 3 h)", "payback_h": 5}
    assert s.spend_special(dict(egg), {}, False, 10).startswith("autorisé") and s.spend_special(dict(egg), {}, False, 4).startswith("pas rentable")


def test_releve_5_min(world):
    b, g, s, ev, out, mk = world(total=3e9)
    G = mk()
    board(b, 3e9, T)
    G.sample(now=T)
    G.sample(now=T + 60)
    g.total += 8e6
    G.sample(now=T + 300)
    L = (b / goal.CSV).read_text().splitlines()
    assert L[0].startswith("heure,compteur") and len(L) == 3 and L[2].split(",")[4] == "96000000"
