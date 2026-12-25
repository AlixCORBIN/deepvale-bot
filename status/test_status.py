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


def test_objectif_atteint_meme_bot_arrete(tmp_path):
    assert run(tmp_path, ts=T - 90000, cut="goal") == (503, "ERREUR : Objectif 5 milliards atteint")


def test_grande_depense_pas_d_alerte(tmp_path):
    assert run(tmp_path, mined=T - 9000, goal="depense") == (200, "OK : objectif atteint, grande dépense en cours")
    assert run(tmp_path, ts=T - 900, goal="depense")[0] == 503      # mais un bot muet alerte toujours
    assert run(tmp_path, mined=T - 9000, goal="veille")[0] == 503
