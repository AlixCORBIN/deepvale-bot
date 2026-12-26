import json

import status

T = 1_000_000.0


def run(tmp_path, **kw):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"ts": T - 5, "mined": T - 30, "n": 1, "cut": None} | kw))
    return status.check(T, str(p))


def test_ok_si_ca_mine(tmp_path):
    assert run(tmp_path) == (200, "OK : ça mine, dernier cristal il y a 30 s")
    assert run(tmp_path, mined=T - 890)[0] == 200


def test_erreur_apres_15_min_sans_miner(tmp_path):
    code, text = run(tmp_path, mined=T - 960)
    assert code == 503 and "16 min" in text


def test_erreur_des_la_coupure(tmp_path):
    assert run(tmp_path, cut="admin")[0] == 503 and "admin" in run(tmp_path, cut="admin")[1]
    assert run(tmp_path, cut="stop")[0] == 503


def test_erreur_si_le_bot_est_muet_ou_illisible(tmp_path):
    assert run(tmp_path, ts=T - 200)[0] == 503
    assert status.check(T, str(tmp_path / "absent"))[0] == 503
    (tmp_path / "s.json").write_text("{")
    assert status.check(T, str(tmp_path / "s.json"))[0] == 503


def test_5_milliards_erreur_10_min_puis_normale(tmp_path):
    a = dict(goal="depense", mined=T - 9000)
    assert run(tmp_path, hit=T, **a) == run(tmp_path, hit=T - 599, **a) == (503, "ERREUR : 5 milliards atteints")
    assert run(tmp_path, ts=T - 400, hit=T - 300, **a)[1] == "ERREUR : 5 milliards atteints"      # même si le bot redémarre à ce moment
    assert run(tmp_path, hit=T - 600, **a) == (200, "OK : objectif atteint, grande dépense en cours")
    assert run(tmp_path, hit=T - 600, goal="bilan", mined=T - 9000)[0] == 200


def test_grande_depense_bot_muet_alerte_toujours(tmp_path):
    assert run(tmp_path, ts=T - 900, goal="depense")[0] == 503
    assert run(tmp_path, mined=T - 9000, goal="veille")[0] == 503


def test_reprise_apres_la_depense(tmp_path):
    a = dict(goal="fini", hit=T - 25000, mined=T - 22000)
    assert run(tmp_path, since=T - 300, **a) == (200, "OK : le minage reprend après la grande dépense, depuis 5 min")
    assert run(tmp_path, since=T - 901, **a)[0] == 503       # rien miné 15 min après la reprise : alerte normale
    assert run(tmp_path, goal="fini", hit=T - 25000, since=T - 9000) == (200, "OK : ça mine, dernier cristal il y a 30 s")


def test_cinq_relances_ratees_reste_en_erreur(tmp_path):
    assert run(tmp_path, cut="relances") == (503, "ERREUR : 5 relances de suite ont échoué, le bot n'essaie plus")


def test_15_milliards_erreur_10_min_puis_normale_en_minant(tmp_path):
    a = dict(goal="fini", billions=15, since=T - 400000)
    assert run(tmp_path, hit=T - 1, **a) == run(tmp_path, hit=T - 599, **a) == (503, "ERREUR : 15 milliards atteints")
    assert run(tmp_path, hit=T - 601, **a)[0] == 200
    assert run(tmp_path, hit=T - 601, billions=None, goal="fini", since=T - 400000)[0] == 200
