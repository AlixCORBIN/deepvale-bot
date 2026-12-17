"""Tests du superviseur DVM : liste blanche des commandes, arguments, garde-fous, SHOP_CHECK (sans navigateur)."""
import json
import os
import tempfile
import time

import pytest

import dvm


def test_build_rejects_free_text_and_unknown_options():
    for op, args in [("dvm_eval", ["1"]), ("dvm_set", ["coins", "999999"]), ("dvm_set", ["keep", "100"]),
                     ("dvm_set", ["sellAt", "2"]), ("dvm_set", ["want", "berry;alert(1)"]),
                     ("dvm_craft", ["pouch", "1000"]), ("dvm_craft", ["po uch", "1"]),
                     ("dvm_fortool", ["a", "b", "c", "d", "e", "f"]), ("dvm_optimize", ["x'); evil('"]),
                     ("dvm_stop", ["now"]), ("dvm_set", ["field", "Nowhere"])]:
        with pytest.raises(ValueError):
            dvm.build(op, args)


def test_build_encodes_values_as_json():
    assert dvm.build("dvm_set", ["field", "quartz", "ring"]) == '(window.DVM["field"] = "Quartz Ring", \'ok\')'
    assert dvm.build("dvm_set", ["autoBuy", "off"]) == '(window.DVM["autoBuy"] = false, \'ok\')'
    assert dvm.build("dvm_set", ["keep", "2500"]).startswith('(window.DVM["keep"] = 2500')
    assert '["hammer", "stonePick"]' in dvm.build("dvm_fortool", ["hammer", "stonePick"])
    assert '{["bucket"]: 1}' in dvm.build("dvm_craft", ["bucket", "1"])


def test_no_punch_and_no_cheat_in_whitelist():
    for bad in ("punch", "toggleNoCd", "setSellLv", "admDo", "chatSend"):
        with pytest.raises(ValueError):
            dvm.build("dvm_" + bad.lower(), [])
        with pytest.raises(ValueError):
            dvm.build("dvm_set", [bad, "1"])


class FakeCDP:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def eval(self, expr, timeout=20, wait=False):
        self.calls.append(expr)
        return self.replies.pop(0) if self.replies else "ok"


def make(replies, targets=None):
    d = tempfile.mkdtemp()
    evs = []
    sup = dvm.Supervisor(d, lambda k, **kw: evs.append((k, kw)), lambda m: None, cdp=FakeCDP(replies))
    return sup, evs, d


def status(**kw):
    base = {"on": True, "phase": "farm", "field": "Quartz Ring", "coins": 10000, "bag": 10, "bagCap": 300,
            "mats": {"wood": 20}, "trips": 1, "sold": 100, "log": [], "quests": []}
    base.update(kw)
    return json.dumps(base)


def test_fail_when_no_gain_for_5_min(monkeypatch):
    sup, evs, _ = make([status(), "[]", status(), "[]"])
    sup.active = True
    sup.t_replan = time.time()
    sup.poll()
    sup.t_status = 0
    sup.t_progress -= dvm.NO_GAIN_S + 1
    sup.poll()
    assert any(k == "DVM_FAIL" and "aucun gain" in kw["why"] for k, kw in evs)
    assert not sup.active


def test_fail_when_mine_disappears():
    sup, evs, _ = make(["NOMINE", "NOMINE"])
    sup.active = True
    sup.poll()
    sup.t_status = 0
    sup.no_mine_since -= dvm.NO_MINE_GRACE_S + 1
    sup.boot_t -= 301
    sup.poll()
    assert any(k == "DVM_FAIL" for k, _ in evs)


def test_shop_check_respects_reserve_and_share(monkeypatch, tmp_path):
    targets = [{"id": "boots", "name": "BOOTS", "coins": 450, "items": {"wood": 5}, "status": "à acheter"},
               {"id": "bucket", "name": "BUCKET", "coins": 7000, "items": {}, "status": "à acheter"},
               {"id": "pouch", "name": "POUCH", "coins": 10, "items": {}, "status": "acheté"}]
    p = tmp_path / "shop_targets.json"
    p.write_text(json.dumps(targets))
    monkeypatch.setattr(dvm, "HERE", str(tmp_path))
    sup, evs, _ = make([])
    sup.shop_check({"coins": 10000, "mats": {"wood": 20}})
    ids = [kw["id"] for k, kw in evs if k == "SHOP_CHECK"]
    assert ids == ["boots"]                      # BUCKET : 70 % de l'argent ; POUCH : déjà acheté
    sup.shop_check({"coins": 10000, "mats": {"wood": 20}})
    assert len([1 for k, _ in evs if k == "SHOP_CHECK"]) == 1   # une fois par heure


def test_progress_from_quests():
    sup, _, _ = make([])
    sup.status = {"quests": [{"npc": "FLINT", "title": "ODD ONES OUT", "p": [50, 27],
                              "goals": [{"t": "mine", "n": 50}, {"t": "mine", "n": 100}]}]}
    pr = sup.progress()
    assert pr["quest"] == {"name": "ODD ONES OUT", "giver": "FLINT", "done": 77, "goal": 150}


def test_quete_prete_puis_remise_apres_vente(monkeypatch):
    sup, evs, _ = make([])
    sup.active = True
    calls = []
    monkeypatch.setattr(sup, "turn_in", lambda ids: calls.append(ids))
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 3, "bag": 200, "bagCap": 300, "phase": "farm"})
    assert [k for k, _ in evs] == ["QUEST_READY"] and not calls
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 3, "bag": 250, "bagCap": 300, "phase": "farm"})
    assert not calls                                  # pas encore vendu
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 4, "bag": 10, "bagCap": 300, "phase": "farm"})
    assert calls == [["bram"]]


def test_quete_id_invalide_ignoree():
    sup, evs, _ = make(['["x; evil()"]'])
    sup.active = True
    sup.quest_check({"trips": 0})
    assert evs == []


def test_replan_change_de_champ_si_objectif_atteint():
    sup, evs, _ = make(['{"field": "Emerald Terrace", "quest": "FULL SPECTRUM", "goal": {}, "p": 0}', "ok"])
    sup.active, sup.field = True, "Quartz Ring"
    sup.replan(1000.0)
    assert sup.field == "Emerald Terrace" and [k for k, _ in evs] == ["QUEST_FIELD"]
    assert 'window.DVM["field"] = "Emerald Terrace"' in sup.cdp.calls[-1]


def test_replan_respecte_un_choix_manuel():
    sup, evs, _ = make(['{"field": "Emerald Terrace"}'])
    sup.field, sup.manual_field_until = "Amethyst Isle", 2000.0
    sup.replan(1000.0)
    assert sup.field == "Amethyst Isle" and evs == []


def test_trajet_bloque_nouvel_essai_depuis_la_maison(monkeypatch):
    sup, evs, _ = make([])
    sup.active, sup.field = True, "Emerald Terrace"
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    started = []
    monkeypatch.setattr(sup, "start", lambda f: started.append(f))
    sup.fail("DVM s'est arrêté seul : bloqué en chemin : arrêt")
    assert started == ["Emerald Terrace"] and [k for k, _ in evs] == ["DVM_RETRY"]
    assert any("tp(28.1, 9.1)" in c for c in sup.cdp.calls)
    sup.fail("DVM s'est arrêté seul : bloqué en chemin : arrêt")       # deuxième fois en 10 min : repli
    assert [k for k, _ in evs][-1] == "DVM_FIELD_BLOCKED" and started[-1] == "Quartz Ring"
    assert "Emerald Terrace" in sup.bad_fields


def _buy_sup(replies):
    sup, evs, _ = make(replies)
    sup.ensure = lambda: None
    sup.go_home = lambda: None
    sup.save_learned = lambda: None
    return sup, evs


def test_buy_refuse_sans_bouger():
    sup, evs = _buy_sup(["plus de 30 % de l'argent (20000 / 38000)"])
    r = sup.command("dvm_buy", ["basket"])
    assert r.startswith("refusé") and evs[-1][0] == "BUY_FAIL" and "30 %" in evs[-1][1]["why"]
    assert not any("buyGo" in e for e in sup.cdp.calls)


def test_buy_ok():
    sup, evs = _buy_sup([None, json.dumps({"ok": True, "name": "BUCKET", "cost": 7000,
                                            "before": {"bagCap": 350}, "after": {"bagCap": 850}})])
    assert sup.command("dvm_buy", ["bucket"]) == "ok"
    k, d = evs[-1]
    assert k == "BUY_OK" and d["after"]["bagCap"] == 850


def test_buy_echec_et_id_invalide():
    sup, evs = _buy_sup([None, json.dumps({"ok": False, "why": "porte fermée ou pas entré"})])
    assert sup.command("dvm_buy", ["basket"]).startswith("échec") and evs[-1][0] == "BUY_FAIL"
    with pytest.raises(ValueError):
        sup.command("dvm_buy", ["x'); alert(1)//"])


def test_buy_refus_relance_dvm_arrete():
    sup, evs = _buy_sup(["réserve de 2000 pièces", False])
    sup.active, sup.field = True, "Quartz Ring"
    started = []
    sup.start = lambda f: started.append(f)
    sup.command("dvm_buy", ["basket"])
    assert started == ["Quartz Ring"]
