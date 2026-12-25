"""Objectif des 5 milliards, joué en entier avec un faux jeu : faux compteur, faux achats, aucune pièce dépensée, aucun navigateur."""
import json
import os
import time

import pytest

import dvm
import goal
import longrun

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
        for d in ("control", "status"):
            (b / d).mkdir(parents=True, exist_ok=True)
        ev, g = [], Game(**kw)
        s = dvm.Supervisor(str(b), lambda k, **k2: ev.append((k, k2)), lambda m: None, cdp=g)
        s.active, s.field, s.want = True, "Obsidian Shelf", dvm.JS_VERSION
        s.prepare = lambda: None
        out = {"kills": 0, "bilans": []}
        kill = lambda: out.__setitem__("kills", out["kills"] + 1)
        cmd = ["python3", "-c", f"import sys; open({str(b / 'faux_bilan')!r}, 'a').write(' '.join(sys.argv[1:]) + '.')"]      # faux générateur

        def mk():
            G = goal.Goal(s, str(b), s.event, lambda m: None, kill=kill, report=longrun.Report(str(b), s.event, lambda m: None, cmd=cmd))
            s.after_goal, s.marks, s.hours_left = G.done, G.marks, G.hours_left
            return G
        return b, g, s, ev, out, mk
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
        if G.s["phase"] == "bilan":
            time.sleep(0.02)                                 # le faux bilan est un vrai programme lancé à part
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
    assert not g.mining and not s.active
    r = json.loads((b / "control" / "GOAL_REACHED").read_text())
    assert r["objectif"] == 5_000_000_000 and r["reste"] < 3000 and r["fin"] == "plus rien d'achetable"
    assert (b / "faux_bilan").read_text() == "--final." and out["kills"] == 1      # un bilan, puis une page neuve
    assert s.resume["why"] == "grande dépense finie" and G.done() and not G.running()
    s.t_mine = 0
    s.mine_state(now=g.t)
    m = json.loads((b / "status" / "mine_state.json").read_text())
    assert m["cut"] is None and m["goal"] == "fini" and m["hit"] == G.s["t_reached"] and m["since"] == G.s["t_resume"]
    L = trace(b)
    assert L[0]["kind"] == "depart" and L[-1]["kind"] == "fin" and any(x["kind"] == "bloque" and x["name"] == "SCEPTRE" for x in L)
    assert sum(x.get("cout", 0) for x in L) == r["depense"] == pytest.approx(L[0]["coins"] - r["reste"], abs=2)
    texts = [json.loads(p.read_text())["text"] for p in sorted((b / "outbox").iterdir())]
    assert texts[0].startswith("OBJECTIF ATTEINT") and texts[-1].startswith("GRANDE DÉPENSE FINIE")
    kinds = [k for k, _ in ev]
    assert "DVM_START" not in kinds and kinds.index("GOAL_REACHED") < kinds.index("BILAN") < kinds.index("GOAL_RESUME")


def test_reprise_du_minage_puis_plus_jamais_de_depense(world, monkeypatch):
    b, g, s, ev, out, mk, G = reach(world, coins=60e6, shop=SHOP, table=0)
    play(G, g)
    n = len(g.calls)
    seen, ev0 = [], g.eval
    g.eval = lambda e, **k: (seen.append(e), ev0(e))[1]
    monkeypatch.setattr(dvm.time, "sleep", lambda x: None)
    monkeypatch.setattr(s, "start", lambda f: (setattr(s, "active", True), setattr(s, "resume", None), s._save()))
    assert not s.try_resume(now=g.t + 5)                     # la vieille page se ferme d'abord
    assert s.try_resume(now=g.t + 40) and s.active           # le minage repart
    G2 = mk()                                                # reboot juste après : ni dépense, ni bilan, ni arrêt
    assert G2.done() and not G2.running() and not G2.watch(now=g.t + 60) and len(g.calls) == n
    s2 = dvm.Supervisor(str(b), s.event, lambda m: None, cdp=g)
    assert s2.active                                         # l'état relu sur disque dit de miner


@pytest.mark.parametrize("phase", ["arret", "vente", "depense", "fin", "bilan"])
def test_reboot_a_chaque_etape(world, phase):
    b, g, s, ev, out, mk, G = reach(world, coins=200e6, shop=SHOP, table=0)
    for _ in range(600):
        if G.s["phase"] == phase:
            break
        g.t += 2
        G.step(now=g.t)
    assert G.s["phase"] == phase
    g.fin = {"busy": False, "op": None, "res": None, "n": 0}
    G = mk()
    assert G.running() and G.s["phase"] == phase
    play(G, g)
    assert G.done() and s.resume and [a for o, a in g.calls if o == "buy"].count("tool9") == 1
    assert [k for k, _ in ev].count("GOAL_RESUME") == 1
    G = mk()
    assert not G.running() and not G.watch(now=g.t + 1e6)


def test_etat_perdu_le_repere_suffit(world):
    b, g, s, ev, out, mk, G = reach(world, coins=0, table=0)
    play(G, g)
    (b / "goal_state.json").write_text("{abc")               # fichier abîmé
    G2 = mk()
    assert G2.done() and not G2.watch(now=T + 1e6)


def test_bilan_rate_le_minage_reprend_quand_meme(world):
    b, g, s, ev, out, mk, G = reach(world, coins=0, table=0)
    G.report.cmd = ["false"]
    for _ in range(400):
        g.t += 20
        G.step(now=g.t)
        time.sleep(0.005)
        if G.s["phase"] == "fini":
            break
    assert G.done() and s.resume and ("BILAN", {"ok": False}) in ev


def test_achats_apres_objectif_72_h_et_aucun_tirage(world):
    b, g, s, ev, out, mk, G = reach(world, coins=0, table=0)
    play(G, g)
    opts = [{"id": "porte9", "kind": "porte", "name": "PORTE", "cost": 1e6, "gain_h": 0, "payback_h": None, "unlock": True},
            {"id": "lent", "kind": "tool", "name": "LENT", "cost": 1e8, "gain_h": 1e6, "payback_h": 73},
            {"id": "bon", "kind": "tool", "name": "BON", "cost": 1e8, "gain_h": 2e6, "payback_h": 71},
            {"id": "egg", "kind": "oeuf", "name": "ŒUF (couvaison 3 h)", "cost": 1e4, "gain_h": 1e4, "payback_h": 1},
            {"id": "charmDraw", "kind": "tirage", "name": "TIRAGE", "cost": 1000, "gain_h": 1e4, "payback_h": .1}]
    seen, ev0 = [], g.eval
    g.eval = lambda e, **k: json.dumps({"coins": 5e8, "coinsAll": 6e9, "base_s": 1, "options": opts}) if "spendOptions" in e else (seen.append(e), ev0(e))[1]
    got = []
    s.buy = lambda i: (got.append(i), "ok")[1]
    s.t_spend = 0
    s.spend_routine(now=T + 1e6)
    assert got == ["bon"]
    line = next(x for x in seen if "DVM.payback" in x)
    assert "noDraw = true" in line and "eggs = false" in line and f"payback = {int(72 * 3600 * .6)}" in line


def test_page_en_erreur_10_min_puis_normale(world, monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "status"))
    status = pytest.importorskip("status")
    b, g, s, ev, out, mk, G = reach(world, coins=2e9, table=0)
    p, codes = str(b / "status" / "mine_state.json"), []
    for _ in range(3000):
        g.t += 5
        if not G.done():
            G.step(now=g.t)
            if G.s["phase"] == "bilan":
                time.sleep(0.02)
        elif not g.mining and g.t - G.s["t_resume"] > 40:
            g.mining = True
        s.t_mine = 0
        if s.mine and g.mining:
            s.mine[1] = g.t                                  # ça mine
        s.mine_state(now=g.t)
        codes.append((g.t - T, status.check(now=g.t, path=p)))
        if g.t - T > 3600:
            break
    assert all(c == (503, "ERREUR : 5 milliards atteints") for t, c in codes if t < 600)
    assert all(c[0] == 200 for t, c in codes if t >= 600), [x for x in codes if x[0] >= 600 and x[1][0] != 200][:3]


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
        assert there is False or G.s["phase"] in ("fin", "bilan", "fini")
        time.sleep(0.01)
    assert (b / "control" / "GOAL_REACHED").exists() and G.done() and out["kills"] > 2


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


def test_repere_supprime_ne_relance_pas_la_depense(world):
    b, g, s, ev, out, mk, G = reach(world, coins=0, table=0)
    play(G, g)
    os.remove(b / "control" / "GOAL_REACHED")
    G2 = mk()
    assert G2.done() and not G2.running() and not G2.watch(now=T + 1e6)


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
