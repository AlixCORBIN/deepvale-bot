"""La course aux 15 milliards avec un faux compteur : règles d'achat, relevés du classement, arrivée, coupure de l'IA, bilan, reboots."""
import json
import os
import time

import pytest

import dvm
import goal
import longrun
import race
from test_goal import Game, T, board, play

G9 = 1_000_000_000


@pytest.fixture
def world(tmp_path):
    def build(total=5.1e9, spent=True, **kw):
        b, c = tmp_path / "bridge", tmp_path / "chat_in"
        for d in (b / "control", b / "status", c):
            d.mkdir(parents=True, exist_ok=True)
        ev, g = [], Game(total=total, coins=1e9, table=0, **kw)
        s = dvm.Supervisor(str(b), lambda k, **k2: ev.append((k, k2)), lambda m: None, cdp=g)
        s.active, s.field, s.want = True, "Obsidian Shelf", dvm.JS_VERSION
        s.prepare = lambda: None
        js, ev0 = [], g.eval
        g.eval = lambda e, **k: (js.append(e), ev0(e, **k))[1]
        if spent:
            (b / "goal_state.json").write_text(json.dumps({"target": 5 * G9, "phase": "fini", "t_reached": T - 9e4, "t_resume": T - 7e4}))
        cmd = ["python3", "-c", f"import sys; open({str(b / 'faux_bilan')!r}, 'a').write(' '.join(sys.argv[1:]) + '.')"]

        def mk():
            rep = lambda: longrun.Report(str(b), s.event, lambda m: None, cmd=cmd)
            G = goal.Goal(s, str(b), s.event, lambda m: None, kill=lambda: 0, report=rep())
            R = race.Race(G, s, str(b), s.event, lambda m: None, chat_in=str(c), report=rep())
            s.after_goal, s.racing, s.marks, s.race_lines = R.auto, R.active, R.marks, R.lines
            s.hours_left = lambda a, v: (R if G.done() else G).hours_left(a, v)
            return R
        return b, c, g, s, ev, js, mk
    return build


def end(R, t):
    for _ in range(200):
        R.tick(now=t)
        if R.s["phase"] == "fini":
            return
        t += 5
        time.sleep(0.02)
    raise AssertionError(R.s)


def texts(b):
    return [json.loads(p.read_text())["text"] for p in sorted((b / "outbox").iterdir())] if (b / "outbox").exists() else []


def test_la_course_attend_la_fin_de_la_depense(world):
    b, c, g, s, ev, js, mk = world(spent=False)
    R = mk()
    R.tick(now=T)
    assert R.s["phase"] == "attente" and not R.active() and not R.auto()
    assert R.goal.watch(now=T)
    g.mining = False
    play(R.goal, g)                                          # vraie suite des étapes : vente, dépense, bilan, reprise
    R.tick(now=g.t + 60)
    assert R.active() and not s.after_goal() and s.racing()
    assert any("noDraw = false" in e and "maxShare = 0.8" in e for e in js)
    assert ("RACE_START", {"counter": int(g.total), "target": 15 * G9}) in ev


def test_arrivee_une_seule_fois_et_reboots(world):
    b, c, g, s, ev, js, mk = world(total=14.9e9)
    R = mk()
    R.tick(now=T)
    assert R.active()
    g.total = 15.001e9
    board(b, 14.99e9, T + 20)
    R.tick(now=T + 20)
    assert R.active()                                        # le client y est, pas encore le classement
    board(b, 15.001e9, T + 40)
    R.tick(now=T + 40)
    assert R.s["phase"] == "bilan" and g.mining and s.active          # le minage ne s'arrête pas
    assert (b / "control" / "BRAIN_OFF").exists() and (c / "ia" / "OFF").exists() and (b / "control" / "COURSE_FINIE").exists()
    assert not s.racing() and s.after_goal() and "noDraw = true" in js[-1] and "lot = 0" in js[-1] and "maxShare = 0.6" in js[-1]
    R = mk()                                                 # reboot juste après l'arrivée
    end(R, T + 60)
    assert (b / "faux_bilan").read_text().split(".")[-2] == "--course"
    kinds = [k for k, _ in ev]
    assert kinds.count("RACE_HIT") == kinds.count("RACE_DONE") == 1 and "GOAL_HIT" not in kinds
    assert g.calls == [] and sum(x.startswith("15 MILLIARDS ATTEINTS") for x in texts(b)) == 1       # aucune nouvelle dépense
    os.remove(b / "control" / "BRAIN_OFF")                   # Alix rallume l'IA plus tard : rien ne la recoupe
    os.remove(c / "ia" / "OFF")
    R = mk()
    R.tick(now=T + 9000)
    assert not (b / "control" / "BRAIN_OFF").exists() and not (c / "ia" / "OFF").exists() and not s.racing() and s.after_goal()


def test_reboot_entre_l_arrivee_et_la_coupure(world, monkeypatch):
    b, c, g, s, ev, js, mk = world(total=15.2e9)
    R = mk()
    R.tick(now=T)
    monkeypatch.setattr(R, "arrive", lambda now: None)       # coupure de courant juste après l'écriture de l'étape
    R.tick(now=T + 20)
    assert R.s["phase"] == "bilan" and not (c / "ia" / "OFF").exists()
    end(mk(), T + 40)
    assert (c / "ia" / "OFF").exists() and (b / "control" / "BRAIN_OFF").exists()


def test_etat_perdu_le_repere_suffit(world):
    b, c, g, s, ev, js, mk = world(total=16e9)
    (b / "control" / "COURSE_FINIE").write_text("{}")
    (b / "race_state.json").write_text("{abc")
    R = mk()
    R.tick(now=T)
    assert R.s["phase"] == "fini" and not R.active() and not (b / "control" / "BRAIN_OFF").exists()


def test_bilan_rate_la_course_se_termine_quand_meme(world):
    b, c, g, s, ev, js, mk = world(total=15.2e9)
    R = mk()
    R.report.cmd = ["false"]
    for i in range(400):
        R.tick(now=T + 20 * i)
        time.sleep(0.005)
        if R.s["phase"] == "fini":
            break
    assert R.s["phase"] == "fini" and (c / "ia" / "OFF").exists()


def test_page_en_erreur_10_min_a_l_arrivee(world, monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "status"))
    status = pytest.importorskip("status")
    b, c, g, s, ev, js, mk = world(total=15.2e9)
    R, p = mk(), str(b / "status" / "mine_state.json")
    codes = []
    for i in range(300):
        t = T + 20 * i
        R.tick(now=t)
        s.t_mine, s.mine = 0, [1, t]
        s.mine_state(now=t)
        codes.append((t - R.s.get("t_reached", t + 1), status.check(now=t, path=p)))
    assert codes[0][1][0] == 200
    assert {x for d, x in codes if 0 <= d < 600} == {(503, "ERREUR : 15 milliards atteints")}
    assert all(x[0] == 200 for d, x in codes if d >= 600) and any(d >= 600 for d, _ in codes)


def feed(R, hours, us, him, mine0=5e9, him0=5.7e9, t0=T):
    for i in range(int(hours * 12) + 1):
        h = i / 12
        R.record({"me": "bot", "coins_all": mine0 + us * h, "rank": 2, "top": [["autre", him0 + him * h], ["bot", mine0 + us * h], ["loin", 1e9]]}, now=t0 + h * 3600)
    return t0 + hours * 3600


def test_vitesses_depassement_et_arrivee(world):
    b, c, g, s, ev, js, mk = world(total=5.6e9)
    R = mk()
    t = feed(R, 6, 100e6, 60e6)
    d = R.forecast(t)
    assert d["other"] == "autre" and d["us_1h"] == pytest.approx(100e6, rel=.01) and d["him_6h"] == pytest.approx(60e6, rel=.01)
    assert d["gap"] == pytest.approx(460e6, rel=.01) and (d["cross"] - t) / 3600 == pytest.approx(11.5, rel=.02)
    assert (d["arrive"] - t) / 3600 == pytest.approx(94, rel=.02)
    R2 = mk()                                                # reboot : l'historique est relu
    assert R2.forecast(t)["us_6h"] == d["us_6h"]


def test_pas_de_vitesse_sans_assez_de_releves(world):
    b, c, g, s, ev, js, mk = world()
    R = mk()
    t = feed(R, 0.5, 100e6, 60e6)
    assert R.speed(None, 3600, t) is None and R.forecast(t)["cross"] is None
    t = feed(R, 1.5, 100e6, 120e6, t0=T + 1800)
    d = R.forecast(t)
    assert d["us_6h"] is None and d["cross"] is None         # il va plus vite : pas de dépassement annoncé


def test_releve_chaque_heure_et_annonce_de_la_premiere_place(world):
    b, c, g, s, ev, js, mk = world()
    R = mk()
    R.tick(now=T)
    t = feed(R, 1.2, 100e6, 0, mine0=5.5e9)
    R.tick(now=t)
    R.tick(now=t + 60)
    t2 = feed(R, 1.2, 100e6, 0, mine0=5.77e9, t0=t + 300)
    R.tick(now=t2)
    L = (b / "course.jsonl").read_text().splitlines()
    assert len(L) == 2 and [k for k, _ in ev].count("RACE_HOUR") == 2
    assert [x for x in texts(b) if x.startswith("1re PLACE")] and ("RACE_LEAD", {"ahead": True, "gap": json.loads(L[1])["gap"]}) in ev
    assert any("d'avance sur autre" in x for x in R.lines(t2)) and any(x.startswith("Arrivée à 15 milliards : ") for x in R.lines(t2))


def opts():
    return [{"id": "porte9", "kind": "porte", "name": "PORTE", "cost": 1e6, "gain_h": 0, "payback_h": None, "unlock": True},
            {"id": "lent", "kind": "tool", "name": "LENT", "cost": 1e8, "gain_h": 1e6, "payback_h": 73},
            {"id": "bon", "kind": "tool", "name": "BON", "cost": 1e8, "gain_h": 2e6, "payback_h": 60},
            {"id": "egg", "kind": "oeuf", "name": "ŒUF (couvaison 3 h)", "cost": 1e4, "gain_h": 1e4, "payback_h": 5}]


@pytest.mark.parametrize("total,got,pay", [(6e9, ["bon"], 72), (12e9, [], 30)])
def test_achats_de_la_course(world, total, got, pay):
    """72 h au plus, et remboursé avant l'arrivée : à 100 M/h, il reste 90 h à 6 milliards et 30 h à 12."""
    b, c, g, s, ev, js, mk = world(total=total)
    R = mk()
    R.tick(now=T)
    ev0 = g.eval
    g.eval = lambda e, **k: json.dumps({"coins": 5e8, "coinsAll": total, "base_s": 1, "options": opts()}) if "spendOptions" in e else ev0(e, **k)
    (b / "depenses_last.json").write_text(json.dumps({"t": T - 4000, "ts": "x", "coinsAll": total - 1e8, "real_h_since_last": 100e6}))
    bought = []
    s.buy = lambda i: (bought.append(i), "ok")[1]
    s.t_spend = 0
    s.spend_routine(now=T + 1)
    assert bought == got
    line = next(x for x in reversed(js) if "DVM.payback" in x)
    assert "noDraw = false" in line and "eggs = true" in line and f"payback = {int(pay * 3600 * .6)}" in line


def test_tirages_permis_pendant_la_course_seulement(world):
    b, c, g, s, ev, js, mk = world(total=6e9)
    R = mk()
    assert s.command("dvm_lot", ["10"]) == "refusé"           # mode automatique
    R.tick(now=T)
    s.command("dvm_lot", ["10"])
    assert not any(k == "DVM_CMD" and "refusé" in str(d.get("result")) for k, d in ev[1:])


# ------------------------------------------------------------ tirages jusqu'au 10e COINS FROM CRYSTAL (Alix, 26/12)
def draws(world, mine, lead, rank=1, us=140e6, coins=9):
    """Course en cours avec 1 h 15 de relevés ; le faux jeu tient la réserve de COINS et le lot commandé."""
    b, c, g, s, ev, js, mk = world(total=mine)
    R, page = mk(), {"n": coins, "lot": 0, "cmd": []}
    ev0 = g.eval

    def ev1(e, **k):
        if "xCoin" in e:
            if page.get("down"):
                raise RuntimeError("page illisible")
            return json.dumps([page["n"], page["lot"]])
        if "window.DVM.lot = " in e and "noDraw" not in e:
            page["lot"] = int(e.split("window.DVM.lot = ")[1].split(",")[0])
            page["cmd"].append(page["lot"])
        if 'window.DVM["optPlein"]' in e:
            page["cmd"].append("optPlein " + e.split("= ")[1].split(",")[0])
        return ev0(e, **k)
    g.eval = ev1
    R.tick(now=T)
    t = feed(R, 1.25, us, 0, mine0=mine - us * 1.25, him0=mine - lead)
    (b / "leaderboard.json").write_text(json.dumps({"me": "bot", "rank": rank, "top": [["bot", mine], ["autre", mine - lead]]}))
    os.utime(b / "leaderboard.json", (t, t))
    return b, s, ev, R, page, t, mk


@pytest.mark.parametrize("mine,lead,rank,go", [
    (6.0e9, 151e6, 1, True), (6.0e9, 149e6, 1, False), (6.0e9, -10e6, 2, False), (6.0e9, 151e6, 2, False),
    (10.0e9, 151e6, 1, True), (10.2e9, 151e6, 1, False)])       # 140 M/h : il reste 35,7 h à 10 milliards, 34,3 h à 10,2
def test_tirages_lances_aux_conditions_d_alix(world, mine, lead, rank, go):
    b, s, ev, R, page, t, mk = draws(world, mine, lead, rank)
    R.tick(now=t)
    R.tick(now=t + 20)
    assert page["cmd"] == ([30000] if go else []) and R.s["coins"]["phase"] == ("tirage" if go else "attente")
    if go:                                                       # classement trop vieux : pas de départ sur un chiffre périmé
        R2 = draws(world, mine, lead, rank)[3]
        assert R2.coins_ready(t + 1000) is None


def test_dixieme_obtenu_lot_arrete_et_porte(world):
    b, s, ev, R, page, t, mk = draws(world, 6e9, 200e6)
    R.tick(now=t)
    page["n"], page["lot"] = 10, 21000
    R = mk()                                                     # reboot pendant les tirages
    for i in range(1, 5):
        R.tick(now=t + 3600 + 20 * i)
    assert page["cmd"] == [30000, "optPlein 1", 0] and page["lot"] == 0 and R.s["coins"]["phase"] == "fini"
    assert s.settings["optPlein"] == ["1"] and s.active           # gardé d'un démarrage à l'autre, et le minage n'est jamais coupé
    assert "10e obtenu" in texts(b)[-1]
    page["n"] = 9
    for i in range(5):
        mk().tick(now=t + 9000 + 20 * i)
    assert page["cmd"] == [30000, "optPlein 1", 0]                # une seule fois


def test_quatre_heures_au_plus_puis_minage_normal(world):
    b, s, ev, R, page, t, mk = draws(world, 6e9, 200e6)
    R.tick(now=t)
    page["lot"] = 0                                              # lot vidé avant l'heure : relancé
    R.tick(now=t + 3 * 3600)
    assert page["cmd"] == [30000, 30000]
    page["down"] = True                                          # page illisible à l'échéance : l'arrêt est décidé, la commande part dès qu'elle répond
    R.tick(now=t + 4 * 3600 + 1)
    assert R.s["coins"]["phase"] == "arret" and page["lot"] == 30000
    R.tick(now=t + 4 * 3600 + 20)
    page["down"] = False
    for i in range(2, 5):
        R.tick(now=t + 4 * 3600 + 20 * i)
    assert page["cmd"] == [30000, 30000, 0] and R.s["coins"]["phase"] == "fini" and "4 h écoulées" in texts(b)[-1]
    page["lot"] = 500                                            # un rechargement remet le lot gardé : retiré aussitôt
    R.tick(now=t + 4 * 3600 + 120)
    assert page["lot"] == 0
    feed(R, 1.2, 140e6, 0, mine0=6e9, him0=5e9, t0=t + 5 * 3600)
    mk().tick(now=t + 6.2 * 3600)
    assert page["cmd"].count(30000) == 2                          # jamais relancés


def test_pas_de_tirages_pendant_une_coupure_admin(world):
    b, s, ev, R, page, t, mk = draws(world, 6e9, 200e6)
    s.admin_stop("essai")
    R.tick(now=t)
    assert page["cmd"] == [] and R.s["coins"]["phase"] == "attente"
